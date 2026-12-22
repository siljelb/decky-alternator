# Content-addressed package store shared by every profile.
#
# Translated to Python, and modified, from loadsmith-manifest store.rs (https://github.com/Kesomannen/loadsmith),
# used under the Apache-2.0 licence. See NOTICE. Unlike loadsmith, entries are
# namespaced by source because Thunderstore and Hexium can publish the same
# Owner-Name@version with different contents, and entries appear atomically.
from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .core import Checksum, PackageRef, Version, package_id
from .install import extract

SOURCE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@dataclass(frozen=True)
class StoreEntry:
    source: str
    package: PackageRef
    checksum: Checksum | None = None

    def relative(self) -> Path:
        if not SOURCE.match(self.source):
            raise ValueError(f"Invalid package source: {self.source}")
        version = str(self.package.version)
        if self.checksum:
            version += f"+{self.checksum.algorithm}_{self.checksum.value}"
        return Path(self.source, self.package.id[:2].lower(), self.package.id, version)

    @classmethod
    def from_relative(cls, path: Path) -> StoreEntry:
        parts = path.parts
        if len(parts) != 4:
            raise ValueError(f"Invalid store path: {path}")
        source, prefix, ident, version = parts
        version, _, checksum = version.partition("+")
        entry = cls(source, PackageRef(package_id(ident), Version.parse(version)),
                    Checksum.parse(checksum.replace("_", ":", 1)) if checksum else None)
        if entry.relative() != path or prefix != ident[:2].lower():
            raise ValueError(f"Invalid store path: {path}")
        return entry


class PackageStore:
    def __init__(self, base: Path):
        self.base = Path(base)
        self.base.mkdir(parents=True, exist_ok=True)

    def path_of(self, entry: StoreEntry) -> Path:
        return self.base / entry.relative()

    def contains(self, entry: StoreEntry) -> bool:
        return self.path_of(entry).is_dir()

    def add_archive(self, entry: StoreEntry, archive: Path) -> Path:
        """Extracts into a temporary sibling, then renames it into place."""
        target = self.path_of(entry)
        if target.is_dir():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
        try:
            extract(archive, staging)
            os.replace(staging, target)
        except OSError:
            shutil.rmtree(staging, ignore_errors=True)
            if not target.is_dir():
                raise
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return target

    def remove(self, entry: StoreEntry) -> None:
        path = self.path_of(entry)
        shutil.rmtree(path, ignore_errors=True)
        parent = path.parent
        while parent != self.base and self.base in parent.parents:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    def entries(self):
        for path in sorted(self.base.glob("*/*/*/*")):
            if path.is_dir() and not path.name.startswith("."):
                try:
                    yield StoreEntry.from_relative(path.relative_to(self.base))
                except ValueError:
                    continue

    def unused(self, used: set[StoreEntry]):
        """Entries no profile state references. Unlike loadsmith, this does not rely on link counts,
        which miss copied files on filesystems without hard links."""
        return [entry for entry in self.entries() if entry not in used]

    def clean_staging(self) -> None:
        for path in self.base.glob("*/*/*/.*"):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
