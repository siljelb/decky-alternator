# Core package types.
#
# Translated to Python, and modified, from loadsmith-core (https://github.com/Kesomannen/loadsmith),
# used under the Apache-2.0 licence. See NOTICE.
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import total_ordering
from pathlib import Path

VERSION = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
ID = re.compile(r"^[A-Za-z0-9_]+(?:-[A-Za-z0-9_.]+)+$")


def package_id(value: str) -> str:
    """Validates an `Owner-Name` package id (the Thunderstore `full_name` without version)."""
    text = str(value or "").strip()
    if not ID.match(text) or len(text) > 256:
        raise ValueError(f"Invalid package id: {text or '(empty)'}")
    return text


def same_id(left: str, right: str) -> bool:
    return left.lower() == right.lower()


@total_ordering
@dataclass(frozen=True)
class Version:
    major: int
    minor: int = 0
    patch: int = 0
    pre: tuple[str, ...] = ()

    @classmethod
    def parse(cls, value: object) -> Version:
        if isinstance(value, Version):
            return value
        match = VERSION.match(str(value or "").strip())
        if not match:
            raise ValueError(f"Invalid version: {value}")
        major, minor, patch, pre = match.groups()
        return cls(int(major), int(minor or 0), int(patch or 0), tuple(pre.split(".")) if pre else ())

    @property
    def prerelease(self) -> bool:
        return bool(self.pre)

    def core(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def _key(self):
        # SemVer precedence: a version without prerelease is greater than one with.
        pre = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in self.pre)
        return (self.core(), 1 if not self.pre else 0, pre)

    def __lt__(self, other: Version) -> bool:
        return self._key() < other._key()

    def __str__(self) -> str:
        text = f"{self.major}.{self.minor}.{self.patch}"
        return f"{text}-{'.'.join(self.pre)}" if self.pre else text


COMPARATOR = re.compile(r"^(\^|~|=|>=|<=|>|<)?\s*(\S+)$")


@dataclass(frozen=True)
class Comparator:
    op: str
    version: Version
    parts: int

    def matches(self, version: Version) -> bool:
        target = self.version
        if self.op == "=":
            if self.parts == 3 or target.pre:
                return version == target
            return version.core()[: self.parts] == target.core()[: self.parts]
        if self.op == ">":
            return version > target
        if self.op == ">=":
            return version >= target
        if self.op == "<":
            return version < target
        if self.op == "<=":
            return version <= target
        if self.op == "~":
            upper = Version(target.major, target.minor + 1) if self.parts > 1 else Version(target.major + 1)
            return target <= version < upper
        # Caret, Cargo semantics: the left-most non-zero part may not change.
        if target.major > 0 or self.parts == 1:
            upper = Version(target.major + 1)
        elif target.minor > 0 or self.parts == 2:
            upper = Version(0, target.minor + 1)
        else:
            upper = Version(0, 0, target.patch + 1)
        return target <= version < upper


@dataclass(frozen=True)
class VersionReq:
    """A Cargo-style version requirement such as `*`, `^1.2`, `=1.0.0` or `>=1, <2`."""

    comparators: tuple[Comparator, ...] = ()
    text: str = "*"

    @classmethod
    def parse(cls, value: object) -> VersionReq:
        if isinstance(value, VersionReq):
            return value
        text = str(value if value is not None else "*").strip() or "*"
        if text == "*":
            return STAR
        comparators = []
        for part in text.split(","):
            match = COMPARATOR.match(part.strip())
            if not match:
                raise ValueError(f"Invalid version requirement: {text}")
            op, raw = match.groups()
            if raw in ("*", "x", "X"):
                continue
            pieces = raw.lstrip("v").split("-", 1)[0].split(".")
            parts = len([piece for piece in pieces if piece not in ("*", "x", "X")])
            if parts != len(pieces) and parts == 0:
                continue
            core = ".".join(pieces[:parts])
            suffix = raw[len(raw.split("-", 1)[0]):] if "-" in raw else ""
            comparators.append(Comparator(op or "^", Version.parse(core + suffix), parts))
        return cls(tuple(comparators), text)

    @classmethod
    def exact(cls, version: Version) -> VersionReq:
        return cls((Comparator("=", version, 3),), f"={version}")

    def matches(self, version: Version, allow_prerelease: bool = False) -> bool:
        if version.pre and not allow_prerelease:
            # Like SemVer: prereleases only match when a comparator names the same core version.
            if not any(item.version.pre and item.version.core() == version.core() for item in self.comparators):
                return False
        return all(item.matches(version) for item in self.comparators)

    def __str__(self) -> str:
        return self.text


STAR = VersionReq((), "*")


@dataclass(frozen=True)
class PackageRef:
    id: str
    version: Version

    @classmethod
    def parse(cls, value: str) -> PackageRef:
        """Parses `Owner-Name@1.2.3` (loadsmith) or `Owner-Name-1.2.3` (Thunderstore)."""
        text = str(value or "").strip()
        if "@" in text:
            ident, version = text.rsplit("@", 1)
        else:
            ident, _, version = text.rpartition("-")
        return cls(package_id(ident), Version.parse(version))

    def __str__(self) -> str:
        return f"{self.id}@{self.version}"

    @property
    def dependency_string(self) -> str:
        return f"{self.id}-{self.version}"


@dataclass
class InstalledFile:
    path: str
    link: bool = False
    # Installed by a mutable rule (configs). Kept on uninstall and never renamed when disabling.
    mutable: bool = False

    def to_json(self) -> dict:
        value = {"path": self.path, "link": self.link}
        if self.mutable:
            value["mutable"] = True
        return value

    @classmethod
    def from_json(cls, value: dict) -> InstalledFile:
        return cls(str(value["path"]), bool(value.get("link", False)), bool(value.get("mutable", False)))


@dataclass(frozen=True)
class Checksum:
    algorithm: str
    value: str

    @classmethod
    def parse(cls, value: str | None) -> Checksum | None:
        if not value:
            return None
        algorithm, _, digest = str(value).partition(":")
        if algorithm != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"Unsupported checksum: {value}")
        return cls(algorithm, digest)

    @classmethod
    def of_file(cls, path: Path) -> Checksum:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
        return cls("sha256", digest.hexdigest())

    def __str__(self) -> str:
        return f"{self.algorithm}:{self.value}"


@dataclass
class Dependency:
    id: str
    version_req: VersionReq = STAR
    source: str = "thunderstore"
    # Allow other registries when the package is missing from `source` (cross-store dependencies).
    fallback: bool = False
