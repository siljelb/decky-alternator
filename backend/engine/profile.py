# Profiles: manifest → lockfile → installed state, and the sync between them.
#
# Translated to Python, and modified, from tempest src/profile/mod.rs and src/profile/sync.rs
# (https://github.com/Kesomannen/tempest), used under the Apache-2.0 licence. See NOTICE.
# Hexium, enable/disable, kept configs and cancellation are Alternator additions.
from __future__ import annotations

import re
import shutil
import tempfile
import threading
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from . import net
from .core import InstalledFile, same_id
from .install import walk_files
from .loaders import LaunchContext
from .manifest import LOCK_FILE, MANIFEST_FILE, Lockfile, LockedPackage, Manifest, resolve
from .registry import THUNDERSTORE, RegistrySet
from .schema import Schema
from .state import STATE_FILE, Diff, ProfileState
from .steam import set_dll_override
from .store import PackageStore, StoreEntry

DOWNLOAD_CONCURRENCY = 4
RETRIES = 3
NAME = re.compile(r"^[^/\\\x00-\x1f.][^/\\\x00-\x1f]{0,63}$")


def profile_name(value: str) -> str:
    text = str(value or "").strip()
    if not NAME.match(text) or text in (".", ".."):
        raise ValueError("Use a profile name of up to 64 characters without slashes or a leading dot.")
    return text


def store_entry(locked: LockedPackage) -> StoreEntry:
    return StoreEntry(locked.source, locked.package, locked.checksum)


class Stop:
    """Set when the job is cancelled or a sibling download failed."""

    def __init__(self, cancel: threading.Event | None):
        self.cancel = cancel or threading.Event()
        self.failed = threading.Event()

    def is_set(self) -> bool:
        return self.cancel.is_set() or self.failed.is_set()

    def wait(self, seconds: float) -> bool:
        deadline = seconds
        while deadline > 0 and not self.is_set():
            self.cancel.wait(min(deadline, 0.25))
            deadline -= 0.25
        return self.is_set()


class Progress:
    """Collects sync progress for the job layer. Thread-safe; `snapshot()` is what RPC returns."""

    def __init__(self, on_change=None):
        self.lock = threading.Lock()
        self.step = ""
        self.done = 0
        self.total = 0
        self.current = ""
        self.bytes = {}
        self.on_change = on_change

    def set(self, step: str, total: int = 0):
        with self.lock:
            self.step, self.done, self.total, self.current = step, 0, total, ""
        self.changed()

    def advance(self, current: str = ""):
        with self.lock:
            self.done += 1
            self.current = current
        self.changed()

    def downloaded(self, ident: str, size: int):
        with self.lock:
            self.bytes[ident] = size

    def changed(self):
        if self.on_change:
            self.on_change(self.snapshot())

    def snapshot(self) -> dict:
        with self.lock:
            return dict(step=self.step, done=self.done, total=self.total, current=self.current,
                        bytes=sum(self.bytes.values()))


@dataclass
class Profile:
    path: Path
    manifest: Manifest
    lockfile: Lockfile = field(default_factory=Lockfile)
    state: ProfileState | None = None

    def __post_init__(self):
        if self.state is None:
            self.state = ProfileState(self.path)

    @property
    def name(self) -> str:
        return self.path.name

    @classmethod
    def load(cls, path: Path) -> Profile:
        return cls(path, Manifest.load(path), Lockfile.load(path), ProfileState.load(path))

    def save(self) -> None:
        self.manifest.save(self.path)
        self.lockfile.save(self.path)
        self.state.save()


class Engine:
    """Shared context for all profiles: data root, package store, schema and registries.

    `registries(slug, sources, force)` returns a RegistrySet and `schema(force)` a Schema, so
    the caller decides how indexes are cached."""

    def __init__(self, root: Path, registries, schema, download=net.download):
        self.root = Path(root)
        self.store = PackageStore(self.root / "store")
        self.registries = registries
        self.schema = schema
        self.download = download
        self.locks: dict[Path, threading.Lock] = {}
        self.locks_guard = threading.Lock()

    # Profile directories

    def game_dir(self, slug: str) -> Path:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug or ""):
            raise ValueError("Invalid game.")
        return self.root / "games" / slug / "profiles"

    def profile_dir(self, slug: str, name: str) -> Path:
        return self.game_dir(slug) / profile_name(name)

    def profiles(self, slug: str) -> list[str]:
        folder = self.game_dir(slug)
        if not folder.is_dir():
            return []
        return sorted((p.name for p in folder.iterdir() if (p / MANIFEST_FILE).is_file()), key=str.casefold)

    def lock(self, path: Path) -> threading.Lock:
        with self.locks_guard:
            return self.locks.setdefault(path.resolve(), threading.Lock())

    def open(self, slug: str, name: str) -> Profile:
        path = self.profile_dir(slug, name)
        if not (path / MANIFEST_FILE).is_file():
            raise ValueError(f"Profile {name} does not exist.")
        profile = Profile.load(path)
        if profile.manifest.game != slug:
            raise ValueError(f"Profile {name} belongs to {profile.manifest.game}.")
        return profile

    def create(self, slug: str, name: str, default_source: str = THUNDERSTORE) -> Profile:
        path = self.profile_dir(slug, name)
        if path.exists():
            raise ValueError(f"Profile {name} already exists.")
        path.mkdir(parents=True)
        profile = Profile(path, Manifest(slug, default_source))
        profile.save()
        return profile

    def rename(self, slug: str, name: str, new_name: str) -> None:
        source, target = self.profile_dir(slug, name), self.profile_dir(slug, new_name)
        if not (source / MANIFEST_FILE).is_file():
            raise ValueError(f"Profile {name} does not exist.")
        if target.exists() and not same_id(name, new_name):
            raise ValueError(f"Profile {new_name} already exists.")
        source.rename(target)

    def clone(self, slug: str, name: str, new_name: str) -> None:
        """Copies a profile. Linked files are re-linked from the store, so a clone costs little space."""
        source, target = self.open(slug, name).path, self.profile_dir(slug, new_name)
        if target.exists():
            raise ValueError(f"Profile {new_name} already exists.")
        staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
        try:
            linked = {file.path for item in ProfileState.load(source).packages.values() for file in item.files if file.link}
            for file, relative in walk_files(source):
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                if relative in linked:
                    try:
                        destination.hardlink_to(file)
                        continue
                    except OSError:
                        pass
                shutil.copy2(file, destination)
            staging.rename(target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    def delete(self, slug: str, name: str) -> None:
        path = self.open(slug, name).path
        trash = path.with_name(f".{path.name}.deleting")
        path.rename(trash)
        shutil.rmtree(trash, ignore_errors=True)

    def clean(self) -> list[str]:
        """Removes store entries that no profile uses (tempest `clean`)."""
        used = set()
        for state_file in self.root.glob(f"games/*/profiles/*/{STATE_FILE}"):
            state = ProfileState.load(state_file.parent.parent)
            used.update(StoreEntry(item.source, item.package, item.checksum) for item in state.packages.values())
        for lock_file in self.root.glob(f"games/*/profiles/*/{LOCK_FILE}"):
            used.update(store_entry(item) for item in Lockfile.load(lock_file.parent).packages)
        removed = []
        self.store.clean_staging()
        for entry in self.store.unused(used):
            self.store.remove(entry)
            removed.append(f"{entry.package}")
        return removed

    # Resolution

    def resolve(self, profile: Profile, manifest: Manifest | None = None, update=False, force=False) -> Lockfile:
        manifest = manifest or profile.manifest
        sources = {manifest.default_source, *(spec.source for spec in manifest.mods.values() if spec.source)}
        registries: RegistrySet = self.registries(manifest.game, sources, force)
        return resolve(manifest.dependencies(), registries, profile.lockfile, update)

    def preview(self, profile: Profile, manifest: Manifest, update=False) -> Diff:
        return profile.lockfile.diff(self.resolve(profile, manifest, update))

    def check_for_updates(self, profile: Profile, force=False) -> list[dict]:
        """Packages that `upgrade` would change. Writes nothing."""
        diff = profile.lockfile.diff(self.resolve(profile, update=True, force=force))
        changes = [dict(id=new.package.id, current=str(old.package.version), latest=str(new.package.version),
                        source=new.source, transitive=new.transitive) for old, new in diff.changed]
        changes += [dict(id=new.package.id, current=None, latest=str(new.package.version), source=new.source,
                         transitive=new.transitive) for new in diff.added]
        return changes

    def apply(self, profile: Profile, manifest: Manifest, appid: int | None = None, update=False,
              purge=(), progress: Progress | None = None, cancel: threading.Event | None = None) -> Diff:
        """Resolves `manifest`, then commits it and the new lockfile and syncs the profile.

        Nothing is written when resolution fails, so an impossible request leaves the profile as it was."""
        locked = self.resolve(profile, manifest, update)
        diff = profile.lockfile.diff(locked)
        profile.manifest, profile.lockfile = manifest, locked
        manifest.save(profile.path)
        locked.save(profile.path)
        self.sync(profile, appid, purge, progress, cancel)
        return diff

    # Launch

    def launch_args(self, slug: str, appid: int, game_folder: Path, proton: bool, profile: Profile | None,
                    user_reg: Path | None = None) -> list[str]:
        """Copies the loader into the game folder and returns the arguments for `steam -applaunch`.

        With `profile=None` the game runs vanilla: any loader left in the game folder is told to stay off."""
        loader = self.schema(False).loader(slug, appid)
        if profile is None:
            if not loader.installed_in(game_folder):
                return []
            return loader.launch_args(LaunchContext(game_folder, game_folder, proton), vanilla=True)
        self.sync(profile, appid)
        ctx = LaunchContext(profile.path, game_folder, proton)
        args = loader.launch_args(ctx)
        loader.prepare_launch(ctx)
        if proton:
            if user_reg is None or not user_reg.is_file():
                raise ValueError("Start the game once without mods so Proton can set up its prefix, then try again.")
            set_dll_override(user_reg, loader.proxy_dll.removesuffix(".dll"))
        return args

    # Sync

    def sync(self, profile: Profile, appid: int | None = None, purge=(), progress: Progress | None = None,
             cancel: threading.Event | None = None) -> bool:
        """Makes the installed state match the lockfile and the manifest's disabled list.

        State is saved after every package, so an interrupted sync resumes cleanly."""
        progress = progress or Progress()
        state = profile.state
        diff = state.diff_lockfile(profile.lockfile.by_id())
        purge = {item.lower() for item in purge}
        carried: dict[str, list[InstalledFile]] = {}
        upgraded = {old.package.id.lower() for old, _ in diff.changed}

        removing = diff.to_remove()
        progress.set("remove", len(removing))
        for installed in removing:
            key = installed.package.id.lower()
            keep = key in upgraded or key not in purge
            carried[key] = state.uninstall(installed.package.id, keep_configs=keep)
            state.save()
            progress.advance(installed.package.id)

        adding = sorted(diff.to_add(), key=lambda item: (item.size, str(item.package)), reverse=True)
        if adding:
            self.fetch(adding, progress, cancel)
            schema: Schema = self.schema(False)
            loader = schema.loader(profile.manifest.game, appid)
            progress.set("install", len(adding))
            for locked in adding:
                if cancel is not None and cancel.is_set():
                    raise net.Cancelled()
                rules = loader.loader_rules if schema.is_mod_loader(locked.package.id) else loader.package_rules
                state.install(locked.package, locked.source, rules, self.store.path_of(store_entry(locked)),
                              locked.checksum, enabled=profile.manifest.enabled(locked.package.id),
                              carried=carried.get(locked.package.id.lower()))
                state.save()
                progress.advance(locked.package.id)

        toggled = False
        for installed in state.packages.values():
            toggled |= state.set_enabled(installed.package.id, profile.manifest.enabled(installed.package.id))
        if toggled:
            state.save()
        return bool(removing or adding or toggled)

    def fetch(self, packages: list[LockedPackage], progress: Progress, cancel: threading.Event | None) -> None:
        missing = [item for item in packages if not self.store.contains(store_entry(item))]
        progress.set("download", len(missing))
        if not missing:
            return
        downloads = self.store.base / ".downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        # A failed download stops the others without marking the caller's job as cancelled.
        stop = Stop(cancel)

        def one(locked: LockedPackage):
            ident = locked.package.id
            for attempt in range(RETRIES + 1):
                handle, name = tempfile.mkstemp(prefix=f"{ident}.", suffix=".zip", dir=downloads)
                archive = Path(name)
                try:
                    with open(handle, "wb"):
                        pass
                    self.download(locked.url, archive, lambda size: progress.downloaded(ident, size), stop)
                    self.store.add_archive(store_entry(locked), archive)
                    progress.advance(ident)
                    return
                except net.Cancelled:
                    raise
                except Exception as error:
                    progress.downloaded(ident, 0)
                    if attempt == RETRIES or isinstance(error, ValueError):
                        raise RuntimeError(f"Could not download {locked.package}: {error}") from error
                    if stop.wait(min(2 ** attempt, 30)):
                        raise net.Cancelled() from error
                finally:
                    archive.unlink(missing_ok=True)

        with ThreadPoolExecutor(DOWNLOAD_CONCURRENCY, thread_name_prefix="alternator-download") as pool:
            futures = [pool.submit(one, item) for item in missing]
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            failed = next((future for future in done if future.exception()), None)
            if failed:
                stop.failed.set()
                wait(futures)
                raise failed.exception()

