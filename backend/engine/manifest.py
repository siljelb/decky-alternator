# Manifest (user intent), lockfile (exact versions) and resolution.
#
# Translated to Python, and modified, from tempest manifest.rs (https://github.com/Kesomannen/tempest) and
# loadsmith-manifest lockfile.rs/resolve.rs (https://github.com/Kesomannen/loadsmith),
# used under the Apache-2.0 licence. See NOTICE.
#
# Differences from upstream:
# - Dependencies may fall back to another store (Hexium mods depend on Thunderstore's BepInExPack).
# - Competing requirements on one package are combined and the package re-resolved, instead of
#   keeping whichever requirement was seen first.
# - A top-level `disabled` list marks installed packages as disabled (tempest has no enable/disable).
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path

from .core import STAR, Checksum, Dependency, PackageRef, VersionReq, package_id, same_id
from .registry import DISPLAY, THUNDERSTORE, RegistrySet, source_id
from .state import Diff
from .util import read_json, write_json

MANIFEST_FILE = "alternator.json"
LOCK_FILE = "alternator.lock"


@dataclass
class ModSpec:
    version: VersionReq = STAR
    source: str | None = None

    def to_json(self):
        if self.source is None:
            return str(self.version)
        return {"version": str(self.version), "source": self.source}

    @classmethod
    def from_json(cls, value) -> ModSpec:
        if isinstance(value, dict):
            return cls(VersionReq.parse(value.get("version", "*")), source_id(value.get("source")))
        return cls(VersionReq.parse(value))


@dataclass
class Manifest:
    game: str
    default_source: str = THUNDERSTORE
    mods: dict[str, ModSpec] = field(default_factory=dict)
    disabled: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        value = {"profile": {"game": self.game, "defaultSource": self.default_source},
                 "mods": {key: spec.to_json() for key, spec in self.mods.items()}}
        if self.disabled:
            value["disabled"] = sorted(self.disabled, key=str.lower)
        return value

    @classmethod
    def from_json(cls, value: dict) -> Manifest:
        profile = value.get("profile") or {}
        if not profile.get("game"):
            raise ValueError("The profile manifest has no game.")
        return cls(str(profile["game"]), source_id(profile.get("defaultSource")) or THUNDERSTORE,
                   {package_id(key): ModSpec.from_json(spec) for key, spec in (value.get("mods") or {}).items()},
                   [package_id(item) for item in value.get("disabled") or []])

    @classmethod
    def load(cls, profile: Path) -> Manifest:
        data = read_json(Path(profile) / MANIFEST_FILE)
        if data is None:
            raise ValueError("This profile has no alternator.json.")
        return cls.from_json(data)

    def save(self, profile: Path) -> None:
        write_json(Path(profile) / MANIFEST_FILE, self.to_json())

    def key(self, ident: str) -> str | None:
        return next((key for key in self.mods if same_id(key, ident)), None)

    def add(self, ident: str, spec: ModSpec) -> None:
        existing = self.key(ident)
        if existing and existing != ident:
            del self.mods[existing]
        self.mods[ident] = spec

    def remove(self, ident: str) -> bool:
        existing = self.key(ident)
        if existing:
            del self.mods[existing]
        self.set_enabled(ident, True)
        return existing is not None

    def enabled(self, ident: str) -> bool:
        return not any(same_id(item, ident) for item in self.disabled)

    def set_enabled(self, ident: str, enabled: bool) -> None:
        self.disabled = [item for item in self.disabled if not same_id(item, ident)]
        if not enabled:
            self.disabled.append(ident)

    def dependencies(self) -> list[Dependency]:
        return [Dependency(key, spec.version, spec.source or self.default_source, fallback=spec.source is None)
                for key, spec in self.mods.items()]


def dep_json(dep: Dependency) -> dict:
    value = {"id": dep.id, "version": str(dep.version_req), "source": dep.source}
    if dep.fallback:
        value["fallback"] = True
    return value


def dep_from_json(value: dict) -> Dependency:
    return Dependency(package_id(value["id"]), VersionReq.parse(value.get("version", "*")),
                      source_id(value.get("source")) or THUNDERSTORE, fallback=bool(value.get("fallback")))


@dataclass
class LockedPackage:
    package: PackageRef
    source: str
    url: str
    size: int = 0
    transitive: bool = False
    checksum: Checksum | None = None
    deps: list[Dependency] = field(default_factory=list)

    def to_json(self) -> dict:
        value = {"package": str(self.package), "source": self.source, "url": self.url}
        if self.size:
            value["size"] = self.size
        if self.transitive:
            value["transitive"] = True
        if self.checksum:
            value["checksum"] = str(self.checksum)
        if self.deps:
            value["deps"] = [dep_json(dep) for dep in self.deps]
        return value

    @classmethod
    def from_json(cls, value: dict) -> LockedPackage:
        return cls(PackageRef.parse(value["package"]), source_id(value["source"]), str(value["url"]),
                   int(value.get("size") or 0), bool(value.get("transitive")), Checksum.parse(value.get("checksum")),
                   [dep_from_json(item) for item in value.get("deps") or []])


@dataclass
class Lockfile:
    packages: list[LockedPackage] = field(default_factory=list)

    def by_id(self) -> dict[str, LockedPackage]:
        return {item.package.id: item for item in self.packages}

    def get(self, ident: str) -> LockedPackage | None:
        return next((item for item in self.packages if same_id(item.package.id, ident)), None)

    def diff(self, new: Lockfile) -> Diff:
        return Diff.compute(self.by_id(), new.by_id())

    def to_json(self) -> dict:
        return {"packages": [item.to_json() for item in self.packages]}

    @classmethod
    def load(cls, profile: Path) -> Lockfile:
        data = read_json(Path(profile) / LOCK_FILE, {}) or {}
        return cls([LockedPackage.from_json(item) for item in data.get("packages") or []])

    def save(self, profile: Path) -> None:
        write_json(Path(profile) / LOCK_FILE, self.to_json())

    def dependants(self, ident: str) -> list[str]:
        return [item.package.id for item in self.packages if any(same_id(dep.id, ident) for dep in item.deps)]


def combine(reqs: list[VersionReq]) -> VersionReq:
    comparators = tuple(item for req in reqs for item in req.comparators)
    return VersionReq(comparators, ", ".join(str(req) for req in reqs if req.comparators) or "*")


def from_registry(registries: RegistrySet, dep: Dependency, transitive: bool) -> LockedPackage:
    registry = registries.locate(dep) if dep.fallback else registries.get(dep.source)
    if registry is None or not registry.has(dep.id):
        where = " or ".join(DISPLAY.get(item.name, item.name) for item in registries.candidates(dep))
        raise ValueError(f"{dep.id} was not found on {where or DISPLAY.get(dep.source, dep.source)}.")
    version = registry.best(dep.id, dep.version_req)
    if version is None:
        raise ValueError(f"No version of {dep.id} matches {dep.version_req}.")
    ref = PackageRef(registry.canonical(dep.id), version)
    resolved = registry.resolve(ref)
    return LockedPackage(ref, registry.name, resolved.url, resolved.size, transitive, None, resolved.deps)


def reusable(existing: Lockfile | None, registries: RegistrySet, dep: Dependency) -> LockedPackage | None:
    locked = existing.get(dep.id) if existing else None
    if not locked or not dep.version_req.matches(locked.package.version, allow_prerelease=True):
        return None
    if locked.source != dep.source:
        if not dep.fallback:
            return None
        preferred = registries.locate(dep)
        if preferred is None or preferred.name != locked.source:
            return None
    return replace(locked, deps=list(locked.deps))


def resolve(deps: list[Dependency], registries: RegistrySet, existing: Lockfile | None = None,
            update: bool | set[str] = False) -> Lockfile:
    """Breadth-first resolution: the newest version matching every requirement seen for a package.

    `update=False` reuses locked versions that still satisfy the requirements, `True` ignores the
    lockfile, and a set of ids ignores it only for those packages."""
    def keep_lock(ident: str) -> bool:
        if isinstance(update, bool):
            return not update
        return not any(same_id(ident, item) for item in update)

    roots = {dep.id.lower() for dep in deps}
    resolved: dict[str, LockedPackage] = {}
    reqs: dict[str, list[VersionReq]] = {}
    queue = deque(deps)
    while queue:
        dep = queue.popleft()
        key = dep.id.lower()
        wanted = reqs.setdefault(key, [])
        if dep.version_req.comparators and str(dep.version_req) not in {str(item) for item in wanted}:
            wanted.append(dep.version_req)
        current = resolved.get(key)
        if current:
            if all(req.matches(current.package.version, allow_prerelease=True) for req in wanted):
                continue
            narrowed = Dependency(current.package.id, combine(wanted), current.source)
            try:
                locked = from_registry(registries, narrowed, current.transitive)
            except ValueError as error:
                raise ValueError(f"Mods need incompatible versions of {current.package.id} ({combine(wanted)}).") from error
        else:
            candidate = replace(dep, version_req=combine(wanted)) if wanted else dep
            locked = (reusable(existing, registries, candidate) if keep_lock(dep.id) else None) \
                or from_registry(registries, candidate, key not in roots)
        locked.transitive = key not in roots
        resolved[key] = locked
        queue.extend(locked.deps)

    reachable, pending = set(), [dep.id.lower() for dep in deps]
    while pending:
        key = pending.pop()
        if key in reachable or key not in resolved:
            continue
        reachable.add(key)
        pending.extend(dep.id.lower() for dep in resolved[key].deps)
    return Lockfile([item for key, item in resolved.items() if key in reachable])
