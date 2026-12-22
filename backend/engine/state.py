# What is installed in a profile, down to individual files.
#
# Translated to Python, and modified, from loadsmith-manifest state.rs and diff.rs (https://github.com/Kesomannen/loadsmith),
# used under the Apache-2.0 licence. See NOTICE. Enable/disable, source tracking and
# keeping configs on uninstall are Alternator additions.
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .core import Checksum, InstalledFile, PackageRef
from .install import Ruleset, inside, install, remove_empty_parents, uninstall
from .util import now, read_json, write_json

STATE_FILE = ".alternator/state.json"
DISABLED_SUFFIX = ".old"


@dataclass
class InstalledPackage:
    package: PackageRef
    source: str
    files: list[InstalledFile]
    checksum: Checksum | None = None
    date: str = field(default_factory=now)
    enabled: bool = True

    def to_json(self) -> dict:
        value = {"package": str(self.package), "source": self.source, "date": self.date,
                 "files": [file.to_json() for file in self.files]}
        if self.checksum:
            value["checksum"] = str(self.checksum)
        if not self.enabled:
            value["enabled"] = False
        return value

    @classmethod
    def from_json(cls, value: dict) -> InstalledPackage:
        return cls(PackageRef.parse(value["package"]), str(value.get("source") or "thunderstore"),
                   [InstalledFile.from_json(item) for item in value.get("files", [])],
                   Checksum.parse(value.get("checksum")), str(value.get("date") or now()),
                   value.get("enabled", True) is not False)


@dataclass
class Diff:
    """Package-level differences. Items are (old, new) for changed and the package for added/removed."""

    added: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    changed: list = field(default_factory=list)

    @classmethod
    def compute(cls, old: dict, new: dict) -> Diff:
        diff = cls()
        old_keys = {key.lower(): key for key in old}
        new_keys = {key.lower(): key for key in new}
        for key in sorted(set(old_keys) | set(new_keys)):
            before = old.get(old_keys[key]) if key in old_keys else None
            after = new.get(new_keys[key]) if key in new_keys else None
            if before is None:
                diff.added.append(after)
            elif after is None:
                diff.removed.append(before)
            elif (before.package.version != after.package.version or before.checksum != after.checksum
                  or before.source != after.source):
                diff.changed.append((before, after))
        return diff

    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed)

    def to_add(self) -> list:
        return [*self.added, *(new for _, new in self.changed)]

    def to_remove(self) -> list:
        return [*self.removed, *(old for old, _ in self.changed)]


def disabled_path(path: Path) -> Path:
    return path.with_name(path.name + DISABLED_SUFFIX)


class ProfileState:
    def __init__(self, profile: Path, packages: dict[str, InstalledPackage] | None = None):
        self.profile = Path(profile)
        self.packages: dict[str, InstalledPackage] = packages or {}

    @classmethod
    def load(cls, profile: Path) -> ProfileState:
        data = read_json(Path(profile) / STATE_FILE, {}) or {}
        packages = {key: InstalledPackage.from_json(value) for key, value in (data.get("packages") or {}).items()}
        return cls(profile, packages)

    def save(self) -> None:
        write_json(self.profile / STATE_FILE, {"packages": {key: self.packages[key].to_json() for key in sorted(self.packages)}})

    def get(self, ident: str) -> InstalledPackage | None:
        found = self.packages.get(ident)
        if found:
            return found
        return next((item for key, item in self.packages.items() if key.lower() == ident.lower()), None)

    def diff_lockfile(self, locked: dict) -> Diff:
        return Diff.compute(self.packages, locked)

    def install(self, package: PackageRef, source: str, ruleset: Ruleset, files_from: Path,
                checksum: Checksum | None = None, enabled: bool = True, no_links: bool = False,
                carried: list[InstalledFile] | None = None) -> InstalledPackage:
        if self.get(package.id):
            raise ValueError(f"{package.id} is already installed.")
        files, overwritten = install(package, ruleset, files_from, self.profile, no_links)
        overwritten_set = {path.lower() for path in overwritten}
        for other in self.packages.values():
            other.files = [file for file in other.files if file.path.lower() not in overwritten_set]
        paths = {file.path.lower() for file in files}
        files.extend(file for file in carried or [] if file.path.lower() not in paths and (self.profile / file.path).exists())
        installed = InstalledPackage(package, source, files, checksum)
        self.packages[package.id] = installed
        if not enabled:
            self.set_enabled(package.id, False)
        return installed

    def uninstall(self, ident: str, keep_configs: bool = True) -> list[InstalledFile]:
        """Removes a package's files. Returns the config files that were left in place."""
        installed = self.get(ident)
        if not installed:
            raise ValueError(f"{ident} is not installed.")
        kept = uninstall(installed.files, self.profile, keep=lambda file: keep_configs and file.mutable)
        del self.packages[installed.package.id]
        return kept

    def set_enabled(self, ident: str, enabled: bool) -> bool:
        """Renames a package's non-config files to or from `*.old`, as r2modman and Gale do."""
        installed = self.get(ident)
        if not installed:
            raise ValueError(f"{ident} is not installed.")
        if installed.enabled == enabled:
            return False
        for file in installed.files:
            if file.mutable:
                continue
            active = inside(self.profile, file.path)
            parked = disabled_path(active)
            source, target = (parked, active) if enabled else (active, parked)
            if source.exists() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                source.rename(target)
                remove_empty_parents(source, self.profile)
        installed.enabled = enabled
        return True

    def owner(self, path: str) -> str | None:
        lowered = path.lower()
        for key, installed in self.packages.items():
            if any(file.path.lower() == lowered for file in installed.files):
                return key
        return None
