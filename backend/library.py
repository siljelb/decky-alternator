"""Alternator's library: Steam games, profiles, preferences and the mod engine behind the RPC surface."""
import base64
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from catalogue import Catalogue, STORES
from engine import net, r2z
from engine.core import STAR, PackageRef, package_id, VersionReq
from engine.jobs import Jobs
from engine.manifest import LockedPackage, Lockfile, Manifest, ModSpec
from engine.profile import Engine, profile_name
from engine.registry import DISPLAY, HEXIUM, THUNDERSTORE, Registry, RegistrySet, source_id
from engine.schema import Schema
from engine.util import write_json
from engine.steam import applaunch, find_game, libraries, running_executables, steam_root, uses_proton
import gale
from updater import Updater

VALHEIM = {"slug": "valheim", "name": "Valheim", "appid": 892970, "stores": list(STORES)}
SCHEMA_MEMO = 3600
# Written after a successful import, so the source stays hidden until the profile is deleted.
ORIGIN_FILE = ".alternator/origin.json"


def read_json(path, default):
    """Missing files and interrupted writes should not prevent local discovery."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def running(name):
    """Yield the current user's matching Linux tasks, tolerating process turnover."""
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid == os.getuid() and (entry / "comm").read_text().strip().lower() == name:
                yield entry
        except OSError:
            continue


def session_env(home):
    """Run `steam` with the same display, bus and XDG directories as the Steam client."""
    keys = {"XDG_RUNTIME_DIR", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
            "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "DBUS_SESSION_BUS_ADDRESS",
            "LANG", "LC_ALL", "XDG_CURRENT_DESKTOP"}
    env = {k: v for k, v in os.environ.items() if k in keys}
    for proc in running("steam"):
        try:
            for item in (proc / "environ").read_bytes().split(b"\0"):
                key, _, val = os.fsdecode(item).partition("=")
                if key in keys:
                    env[key] = val
            break
        except OSError:
            continue
    env["HOME"] = str(home)
    env["PATH"] = f"{home}/.local/bin:/usr/local/bin:/usr/bin:/bin"
    runtime = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    return env


class Library:
    """Discovers games, keeps preferences and runs profile changes as background jobs."""

    def __init__(self, home, settings, runtime):
        self.home = Path(home)
        self.env = session_env(self.home)
        self.steam = steam_root(self.home)
        data_home = Path(self.env.get("XDG_DATA_HOME") or self.home / ".local/share")
        self.data = data_home / "alternator"
        self.settings = Path(settings) / "alternator.json"
        self.prefs = read_json(self.settings, {})
        self.gale_base = data_home / "com.kesomannen.gale"
        self.gale = gale.GaleData(self.gale_base, self.prefs.get("root"))
        self.cache = Path(runtime) / "catalogue"
        self.catalogue = Catalogue(self.cache)
        self.engine = Engine(self.data, self.registries, self.schema)
        self.jobs = Jobs()
        self.updater = Updater(self, path=Path(runtime) / "updates.json")
        self.memo_lock = threading.Lock()
        self.schema_memo = (0.0, None)
        self.registry_memo = {}

    # Indexes

    def schema(self, force=False):
        """The ecosystem schema, refreshed at most hourly in memory and daily on disk."""
        with self.memo_lock:
            stamp, schema = self.schema_memo
            if force or schema is None or time.time() - stamp > SCHEMA_MEMO:
                schema = Schema.load(self.cache, net.fetch, force)
                # Hexium-only games are absent from the schema. Gale's list names their loader packages.
                known = {entry.get("packageId", "").lower() for entry in schema.loaders}
                schema.loaders = [*schema.loaders, *({"packageId": game["loaderPackage"]} for game in self.gale.games()
                                                     if game["loaderPackage"] and game["loaderPackage"].lower() not in known)]
                self.schema_memo = (time.time(), schema)
            return schema

    def registries(self, slug, sources, force=False):
        """Every store the game has, so dependencies can fall back across stores.
        A store the manifest needs must be reachable; others are skipped when offline."""
        game = self.definition(slug)
        registries = []
        for display in game["stores"]:
            name = source_id(display)
            try:
                rows = self.catalogue.rows(slug, display, force)
            except ValueError:
                if name in sources:
                    raise
                continue
            with self.memo_lock:
                memo = self.registry_memo.get((slug, name))
                if memo is None or memo[0] is not rows:
                    memo = (rows, Registry.from_rows(name, rows))
                    self.registry_memo[(slug, name)] = memo
            registries.append(memo[1])
        return RegistrySet(registries)

    # Games

    def definitions(self):
        """Valheim, Gale's game list (for Hexium) and every BepInEx game in the ecosystem schema."""
        found = {}
        for game in [VALHEIM, *self.gale.games()]:
            found.setdefault(game["slug"], game)
        schema = self.schema()
        for slug, appid, name in schema.steam_games():
            if slug not in found:
                found[slug] = dict(slug=slug, name=name, appid=appid, stores=[STORES[0]])
            elif STORES[0] not in found[slug]["stores"]:
                found[slug]["stores"] = [STORES[0], *found[slug]["stores"]]
        return found

    def definition(self, slug):
        game = self.definitions().get(slug)
        if game is None:
            raise ValueError("Refresh the game list and try again.")
        return game

    def installed_appids(self):
        found = {}
        for steamapps in libraries(self.steam):
            for manifest in steamapps.glob("appmanifest_*.acf"):
                appid = manifest.stem.removeprefix("appmanifest_")
                if appid.isdigit():
                    found.setdefault(int(appid), steamapps)
        return found

    def games(self):
        installed = self.installed_appids()
        schema = self.schema()
        games = {}
        for slug, game in self.definitions().items():
            profiles = self.engine.profiles(slug)
            appid = game["appid"]
            if not (appid in installed or profiles or slug == "valheim"):
                continue
            steam_game = find_game(self.steam, appid) if appid in installed else None
            proton = bool(steam_game and uses_proton(self.steam, steam_game, schema.exe_names(slug, appid)))
            games[slug] = dict(slug=slug, appid=appid, name=game["name"], installed=steam_game is not None,
                               profiles=profiles, stores=game["stores"], proton=proton,
                               nativeLoader=bool(steam_game) and not proton,
                               galeProfiles=self.pending_gale(slug, profiles))
        return games

    def game(self, slug):
        """Reject arbitrary slugs from the frontend before constructing local paths."""
        game = self.games().get(slug)
        if game is None:
            raise ValueError("Refresh the game list and try again.")
        return game

    def status(self):
        return dict(data=str(self.data), home=str(self.home), prefs=self.prefs,
                    games=list(self.games().values()), jobs=self.jobs.list(), **self.updater.snapshot())

    def artwork(self, slug):
        """Read the hashed or legacy Steam artwork layout with a bounded RPC payload."""
        appid = self.definition(slug)["appid"]
        base = self.steam / "appcache/librarycache"
        for file in [*(base / str(appid)).glob("*/library_hero.jpg"), base / f"{appid}_library_hero.jpg"]:
            if file.is_file() and file.stat().st_size <= 1500000:
                return "data:image/jpeg;base64," + base64.b64encode(file.read_bytes()).decode()
        return ""

    # Preferences

    def save(self, prefs):
        """Atomically replace Alternator preferences on the same filesystem."""
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.settings.parent, delete=False) as fp:
            json.dump(prefs, fp)
        os.replace(fp.name, self.settings)
        self.prefs = prefs

    def configure(self, action, slug, value):
        """Edit Alternator bookmarks, selection, recent games or the Steam settings backup."""
        prefs = dict(self.prefs)
        if action == "root":
            if value and not (Path(value).is_absolute() and Path(value).is_dir()):
                raise ValueError("Select the Gale data folder containing game directories.")
            prefs["root"] = value
            self.gale = gale.GaleData(self.gale_base, value)
        elif action == "backup":
            prefs["backup"] = value
        elif action in ("autoUpdate", "autoUpgrade", "steamMenu", "selfUpdate"):
            prefs[action] = bool(value)
        else:
            game = self.game(slug)
            if action == "game":
                prefs["game"] = slug
            elif action == "select":
                if value and value not in game["profiles"]:
                    raise ValueError("Profile missing. Refresh the list.")
                prefs["selected"] = {**prefs.get("selected", {}), slug: value}
                prefs["game"] = slug
            elif action == "profileFavourite":
                # A stale name may be removed, but only known profiles may be added.
                by_game = dict(prefs.get("profileFavourites", {}))
                names = list(by_game.get(slug, []))
                if value in names:
                    names.remove(value)
                elif value in game["profiles"]:
                    names.append(value)
                else:
                    raise ValueError("Profile missing. Refresh the list.")
                by_game[slug] = names
                prefs["profileFavourites"] = by_game
            elif action == "favourite":
                fav = set(prefs.get("favourites", []))
                prefs["favourites"] = sorted(fav ^ {slug})
            elif action == "recent":
                prefs["game"] = slug
                prefs["recent"] = [slug] + [s for s in prefs.get("recent", []) if s != slug][:9]
            else:
                raise ValueError("Unknown preference.")
        self.save(prefs)

    def rename_preferences(self, slug, old, new):
        """Keep selection and shortcuts pointing at a renamed profile, or drop them on delete."""
        prefs = json.loads(json.dumps(self.prefs))
        selected = prefs.get("selected", {})
        if selected.get(slug) == old:
            selected[slug] = new or ""
        favourites = prefs.get("profileFavourites", {})
        if old in favourites.get(slug, []):
            favourites[slug] = [new if n == old else n for n in favourites[slug] if new or n != old]
        self.save(prefs)

    # Profiles

    def idle(self, slug, name):
        job = self.jobs.busy(slug, name)
        if job:
            raise ValueError(f"{name} is busy: {job.label}.")

    def create_profile(self, slug, name):
        game = self.game(slug)
        default = THUNDERSTORE if STORES[0] in game["stores"] else HEXIUM
        self.engine.create(slug, name, default)
        self.configure("select", slug, name.strip())

    def rename_profile(self, slug, name, new_name):
        self.idle(slug, name)
        self.engine.rename(slug, name, new_name)
        self.rename_preferences(slug, name, new_name.strip())

    def clone_profile(self, slug, name, new_name):
        self.idle(slug, name)
        self.engine.clone(slug, name, new_name)

    def delete_profile(self, slug, name):
        self.idle(slug, name)
        self.engine.delete(slug, name)
        self.rename_preferences(slug, name, None)

    def mods(self, slug, name):
        profile = self.engine.open(slug, name)
        dependants = {}
        for locked in profile.lockfile.packages:
            for dep in locked.deps:
                dependants.setdefault(dep.id.lower(), []).append(locked.package.id)
        result = []
        for locked in profile.lockfile.packages:
            ident = locked.package.id
            key = profile.manifest.key(ident)
            installed = profile.state.get(ident)
            result.append(dict(
                id=ident, owner=ident.split("-", 1)[0], name=ident.split("-", 1)[1],
                version=str(locked.package.version), source=DISPLAY.get(locked.source, locked.source),
                explicit=key is not None, requested=str(profile.manifest.mods[key].version) if key else "",
                enabled=profile.manifest.enabled(ident), installed=bool(installed),
                dependants=sorted(dependants.get(ident.lower(), []), key=str.lower)))
        result.sort(key=lambda mod: (not mod["explicit"], mod["name"].lower()))
        return result

    def change(self, kind, slug, name, label, edit, update=False, purge=()):
        """Runs `edit(manifest)` and resolve + sync as a job. Validation errors are raised here."""
        appid = self.game(slug)["appid"]
        edit(Manifest.from_json(self.engine.open(slug, name).manifest.to_json()))

        def work(progress, cancel):
            profile = self.engine.open(slug, name)
            manifest = Manifest.from_json(profile.manifest.to_json())
            edit(manifest)
            try:
                diff = self.engine.apply(profile, manifest, appid, update, purge, progress, cancel)
            finally:
                # Before the job reports done, so the UI never polls a stale count.
                self.updater.recount(slug, name)
            return dict(added=len(diff.added), removed=len(diff.removed), changed=len(diff.changed))

        return self.jobs.start(kind, slug, name, label, work)

    def add(self, slug, name, ident, source=None, version=None):
        ident = package_id(ident)
        spec = ModSpec(VersionReq.parse(version or "*"), source_id(source) if source else None)
        return self.change("add", slug, name, f"Installing {ident}", lambda manifest: manifest.add(ident, spec))

    def remove(self, slug, name, ident, remove_configs=False):
        ident = package_id(ident)

        def edit(manifest):
            if not manifest.remove(ident):
                raise ValueError(f"{ident} was installed as a dependency. Remove the mods that need it instead.")
        return self.change("remove", slug, name, f"Removing {ident}", edit,
                           purge={ident} if remove_configs else ())

    def toggle(self, slug, name, ident, enabled):
        """Enabling or disabling only renames files, so it works offline."""
        ident = package_id(ident)
        appid = self.game(slug)["appid"]
        self.engine.open(slug, name)

        def work(progress, cancel):
            profile = self.engine.open(slug, name)
            profile.manifest.set_enabled(ident, bool(enabled))
            profile.manifest.save(profile.path)
            self.engine.sync(profile, appid, progress=progress, cancel=cancel)
        verb = "Enabling" if enabled else "Disabling"
        return self.jobs.start("toggle", slug, name, f"{verb} {ident}", work)

    def upgrade(self, slug, name, ids=None):
        update = {package_id(item) for item in ids} if ids else True
        label = "Updating all mods" if update is True else f"Updating {', '.join(sorted(update))}"
        return self.change("upgrade", slug, name, label, lambda manifest: None, update=update)

    def sync(self, slug, name):
        appid = self.game(slug)["appid"]
        self.engine.open(slug, name)

        def work(progress, cancel):
            self.engine.sync(self.engine.open(slug, name), appid, progress=progress, cancel=cancel)
        return self.jobs.start("sync", slug, name, "Repairing profile", work)

    def check_updates(self, slug, name, force=False):
        return self.engine.check_for_updates(self.engine.open(slug, name), force)

    def preview(self, slug, name, ident, source=None, version=None):
        """What installing `ident` would change, for the confirmation sheet."""
        ident = package_id(ident)
        profile = self.engine.open(slug, name)
        manifest = Manifest.from_json(profile.manifest.to_json())
        manifest.add(ident, ModSpec(VersionReq.parse(version or "*"), source_id(source) if source else None))
        diff = self.engine.preview(profile, manifest)

        def item(locked):
            return dict(id=locked.package.id, version=str(locked.package.version),
                        source=DISPLAY.get(locked.source, locked.source), transitive=locked.transitive)
        return dict(added=[item(locked) for locked in diff.added],
                    removed=[item(locked) for locked in diff.removed],
                    changed=[dict(item(new), current=str(old.package.version)) for old, new in diff.changed])

    def clean(self):
        return len(self.engine.clean())

    # Import and export

    def unique_name(self, slug, name):
        base = profile_name(name)
        taken = {item.lower() for item in self.engine.profiles(slug)}
        candidate, number = base, 2
        while candidate.lower() in taken:
            candidate = f"{base[:58]} ({number})"
            number += 1
        return candidate

    def pending_gale(self, slug, profiles):
        """Gale profiles that no existing Alternator profile was successfully imported from."""
        imported = set()
        for name in profiles:
            origin = read_json(self.engine.profile_dir(slug, name) / ORIGIN_FILE, {}) or {}
            if isinstance(origin, dict) and origin.get("gale"):
                imported.add(origin["gale"])
        return [name for name in self.gale.profiles(slug)
                if str(self.gale.root / slug / "profiles" / name) not in imported]

    def import_mods(self, slug, name, imported, configs, origin=None):
        """Creates a profile pinned to the imported versions; `configs(path)` copies config files.

        The versions are seeded as a lockfile, so resolution keeps them while `upgrade` still can
        move them. Mods that no other imported mod depends on become the profile's explicit mods."""
        game = self.game(slug)
        default = THUNDERSTORE if STORES[0] in game["stores"] else HEXIUM
        registries = self.registries(slug, {default})
        order = [registries.get(n) for n in dict.fromkeys([default, *registries.order])]
        seeded, missing = [], []
        for mod in imported:
            # Prefer the store that still has the exact version, so mods from Hexium stay on Hexium.
            registry = next((r for r in order if r and mod.package.version in r.versions(mod.package.id)), None) \
                or next((r for r in order if r and r.has(mod.package.id)), None)
            if registry is None:
                missing.append(str(mod.package))
                continue
            ident = registry.canonical(mod.package.id)
            try:
                resolved = registry.resolve(PackageRef(ident, mod.package.version))
                locked = LockedPackage(PackageRef(ident, mod.package.version), registry.name, resolved.url,
                                       resolved.size, False, None, resolved.deps)
            except ValueError:
                # The exact version was removed from the store; resolution picks the newest one.
                locked = LockedPackage(PackageRef(ident, mod.package.version), registry.name, "", 0)
            seeded.append((locked, mod.enabled))
        needed = {dep.id.lower() for locked, _ in seeded for dep in locked.deps}
        manifest = Manifest(slug, default)
        for locked, enabled in seeded:
            if locked.package.id.lower() not in needed:
                manifest.add(locked.package.id, ModSpec(STAR, None if locked.source == default else locked.source))
            if not enabled:
                manifest.set_enabled(locked.package.id, False)
        if not manifest.mods and imported:
            raise ValueError("None of the profile's mods were found in this game's stores.")

        name = self.unique_name(slug, name)
        profile = self.engine.create(slug, name, default)
        configs(profile.path)
        profile.lockfile = Lockfile([locked for locked, _ in seeded if locked.url])
        appid = game["appid"]

        def work(progress, cancel):
            current = self.engine.open(slug, name)
            current.lockfile = profile.lockfile
            self.engine.apply(current, manifest, appid, progress=progress, cancel=cancel)
            if origin:
                write_json(current.path / ORIGIN_FILE, origin)
            self.updater.recount(slug, name)
            return dict(profile=name, mods=len(manifest.mods), missing=missing)
        self.configure("select", slug, name)
        return self.jobs.start("import", slug, name, f"Importing {name}", work)

    def read_export(self, slug, source):
        """Reads an .r2z file path or fetches a Thunderstore profile code."""
        source = str(source or "").strip()
        if r2z.UUID.match(source):
            data = r2z.fetch_code(source, net.fetch)
        else:
            path = Path(source).expanduser()
            if not path.is_file():
                raise ValueError("Enter a profile code or the path of an .r2z file.")
            if path.stat().st_size > r2z.MAX_ARCHIVE:
                raise ValueError("The profile export is too large.")
            data = path.read_bytes()
        archive = r2z.open_archive(data)
        imported = r2z.read_manifest(archive)
        if imported.community and imported.community.lower() != slug.lower():
            known = self.definitions().get(imported.community, {}).get("name", imported.community)
            raise ValueError(f"This profile is for {known}, not {self.game(slug)['name']}.")
        return archive, imported

    def import_profile(self, slug, source, name=None):
        archive, imported = self.read_export(slug, source)
        return self.import_mods(slug, name or imported.name, imported.mods,
                                lambda path: r2z.import_configs(archive, path))

    def import_gale(self, slug, gale_name, name=None):
        folder = self.gale.profile(slug, gale_name)
        return self.import_mods(slug, name or gale_name, r2z.gale_mods(folder),
                                lambda path: r2z.copy_configs(folder, path), dict(gale=str(folder)))

    def export_data(self, slug, name):
        profile = self.engine.open(slug, name)
        mods = [r2z.ImportedMod(locked.package, profile.manifest.enabled(locked.package.id))
                for locked in profile.lockfile.packages if locked.source == THUNDERSTORE]
        skipped = [locked.package.id for locked in profile.lockfile.packages if locked.source != THUNDERSTORE]
        return r2z.export_r2z(profile.path, profile.name, slug, mods), skipped

    def export_profile(self, slug, name, folder=None):
        """Writes `<profile>.r2z`, for r2modman, Gale or another Alternator. Hexium mods are left out."""
        data, skipped = self.export_data(slug, name)
        target = Path(folder).expanduser() if folder else next(
            (p for p in (self.home / "Downloads", self.home) if p.is_dir()), self.home)
        path = target / f"{re.sub(r'[^A-Za-z0-9 ._()-]', '_', name)}.r2z"
        with tempfile.NamedTemporaryFile("wb", dir=target, delete=False) as fp:
            fp.write(data)
        os.replace(fp.name, path)
        return dict(path=str(path), skipped=skipped)

    def share_profile(self, slug, name):
        """Uploads the export to Thunderstore and returns a code r2modman and Gale can import."""
        data, skipped = self.export_data(slug, name)
        return dict(code=r2z.upload_code(data, net.post), skipped=skipped)

    # Launch

    def launch(self, slug, name):
        """Prepares the game folder and asks Steam to start the game. `name=None` launches vanilla."""
        game = self.game(slug)
        if not game["installed"]:
            raise ValueError("Install the game in Steam first.")
        appid = game["appid"]
        steam_game = find_game(self.steam, appid)
        exe_names = self.schema().exe_names(slug, appid)
        if exe_names and running_executables(exe_names):
            raise ValueError(f"{game['name']} is already running.")
        profile = None
        if name is not None:
            self.idle(slug, name)
            profile = self.engine.open(slug, name)
        args = self.engine.launch_args(slug, appid, steam_game.folder, game["proton"], profile,
                                       steam_game.prefix / "user.reg")
        applaunch(appid, args, self.env, self.home)
        self.configure("recent", slug, "")
        return "Launching vanilla." if profile is None else f"Launching {name}."
