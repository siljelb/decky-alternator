# Package registries backed by Thunderstore-compatible listing indexes.
#
# Modelled on loadsmith-registry and loadsmith-thunderstore registry.rs
# (https://github.com/Kesomannen/loadsmith), used under the Apache-2.0 licence. See NOTICE.
# Hexium serves the same listing format, so one implementation covers both stores.
from __future__ import annotations

from dataclasses import dataclass

from .core import Dependency, PackageRef, Version, VersionReq

THUNDERSTORE = "thunderstore"
HEXIUM = "hexium"
DISPLAY = {THUNDERSTORE: "Thunderstore", HEXIUM: "Hexium"}


def source_id(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in DISPLAY:
        raise ValueError(f"Unknown source: {value}")
    return text


@dataclass
class Release:
    version: Version
    dependencies: list[str]
    size: int
    url: str


@dataclass
class Resolved:
    url: str
    size: int
    deps: list[Dependency]


def parse_dependency(text: str, source: str) -> Dependency | None:
    """`Owner-Name-1.2.3` becomes `>=1.2.3`, so the newest compatible version is chosen
    while an older locked version gets re-resolved. loadsmith uses `*` here."""
    try:
        ref = PackageRef.parse(text)
    except ValueError:
        return None
    return Dependency(ref.id, VersionReq.parse(f">={ref.version}"), source, fallback=True)


class Registry:
    def __init__(self, name: str, packages: dict[str, tuple[str, dict[Version, Release]]], meta=None):
        self.name = name
        self.packages = packages
        self.meta = meta or {}

    @classmethod
    def from_rows(cls, name: str, rows: list[dict]) -> Registry:
        packages, meta = {}, {}
        for row in rows:
            ident = f"{row['owner']}-{row['name']}"
            releases = {}
            for item in row.get("releases", []):
                try:
                    version = Version.parse(item["version"])
                except ValueError:
                    continue
                url = item.get("url") or (
                    f"https://thunderstore.io/package/download/{row['owner']}/{row['name']}/{item['version']}/"
                    if name == THUNDERSTORE else "")
                if url:
                    releases[version] = Release(version, list(item.get("dependencies") or []), int(item.get("size") or 0), url)
            if releases:
                packages[ident.lower()] = (ident, releases)
                meta[ident.lower()] = {"deprecated": bool(row.get("deprecated")), "icon": row.get("icon", ""),
                                       "description": row.get("description", ""), "categories": row.get("categories", [])}
        return cls(name, packages, meta)

    def has(self, ident: str) -> bool:
        return ident.lower() in self.packages

    def canonical(self, ident: str) -> str | None:
        found = self.packages.get(ident.lower())
        return found[0] if found else None

    def versions(self, ident: str) -> list[Version]:
        found = self.packages.get(ident.lower())
        return sorted(found[1]) if found else []

    def best(self, ident: str, req: VersionReq) -> Version | None:
        versions = self.versions(ident)
        stable = [version for version in versions if req.matches(version)]
        if stable:
            return stable[-1]
        # Some Hexium mods only publish prereleases.
        loose = [version for version in versions if req.matches(version, allow_prerelease=True)]
        return loose[-1] if loose else None

    def resolve(self, ref: PackageRef) -> Resolved:
        found = self.packages.get(ref.id.lower())
        release = found[1].get(ref.version) if found else None
        if not release:
            raise ValueError(f"{ref} is not available on {DISPLAY.get(self.name, self.name)}.")
        deps = [dep for dep in (parse_dependency(text, self.name) for text in release.dependencies) if dep]
        return Resolved(release.url, release.size, deps)


class RegistrySet:
    def __init__(self, registries: list[Registry]):
        self.order = [registry.name for registry in registries]
        self.by_name = {registry.name: registry for registry in registries}

    def get(self, name: str) -> Registry | None:
        return self.by_name.get(name)

    def candidates(self, dep: Dependency) -> list[Registry]:
        """The dependency's own source first, then (for fallback deps) the others in configured order."""
        names = [dep.source]
        if dep.fallback:
            names += [name for name in self.order if name != dep.source]
        return [self.by_name[name] for name in names if name in self.by_name]

    def locate(self, dep: Dependency) -> Registry | None:
        return next((registry for registry in self.candidates(dep) if registry.has(dep.id)), None)

