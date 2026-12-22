# Data-driven install rules and file operations.
#
# Translated to Python, and modified, from loadsmith-install (https://github.com/Kesomannen/loadsmith),
# used under the Apache-2.0 licence. See NOTICE. Zip extraction is hardened
# beyond the original: unsafe paths, links and oversized archives are rejected.
from __future__ import annotations

import errno
import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import InstalledFile, PackageRef

OVERWRITE = "overwrite"
SKIP = "skip"
ERROR = "error"

MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20000


def components(path: str) -> list[str]:
    return [part for part in str(path).replace("\\", "/").split("/") if part not in ("", ".")]


def join(*parts: str) -> str:
    return "/".join(part for chunk in parts for part in components(chunk))


def glob_regex(pattern: str) -> re.Pattern:
    """Translates a globset-style pattern. As in globset's defaults, `*` also matches `/`."""
    out, index, depth = [], 0, 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            while index + 1 < len(pattern) and pattern[index + 1] == "*":
                index += 1
            out.append(".*")
        elif char == "?":
            out.append(".")
        elif char == "{":
            depth += 1
            out.append("(?:")
        elif char == "}" and depth:
            depth -= 1
            out.append(")")
        elif char == "," and depth:
            out.append("|")
        elif char == "[":
            end = pattern.find("]", index + 1)
            if end < 0:
                out.append(re.escape(char))
            else:
                body = pattern[index + 1:end]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append(f"[{body}]")
                index = end
        else:
            out.append(re.escape(char))
        index += 1
    return re.compile("^" + "".join(out) + "$", re.DOTALL)


@dataclass
class GlobRule:
    pattern: str
    target: str
    strip_levels: int = 0
    subdir: bool = False
    links: bool = False
    _regex: re.Pattern | None = field(default=None, repr=False, compare=False)

    def regex(self) -> re.Pattern:
        if self._regex is None:
            self._regex = glob_regex(self.pattern)
        return self._regex

    def matches_path(self, path: str) -> bool:
        return bool(self.regex().match(join(path)))

    def matches_extension(self, path: str) -> bool:
        return False

    def matches(self, path: str) -> bool:
        return self.matches_path(path)

    def map_file(self, path: str, package: PackageRef) -> str | None:
        rest = components(path)[self.strip_levels:]
        if not rest:
            return None
        return join(self.target, package.id if self.subdir else "", *rest)

    @property
    def use_links(self) -> bool:
        return self.links

    @property
    def conflict(self) -> str:
        return OVERWRITE


@dataclass
class RouteRule:
    """Maps a file by searching its path for the route `name`.

    `prelude/name/remainder/file` becomes `target[/Owner-Name][/prelude]/remainder/file`. The prelude
    is dropped when `flatten` is set and the package folder is added when `subdir` is set.
    """

    target: str
    name: str | None = None
    extensions: tuple[str, ...] = ()
    subdir: bool = True
    flatten: bool = True
    mutable: bool = False

    def __post_init__(self):
        if self.name is None:
            parts = components(self.target)
            self.name = parts[-1] if parts else ""

    def matches_extension(self, path: str) -> bool:
        parts = components(path)
        if not parts or "." not in parts[-1]:
            return False
        return parts[-1].split(".", 1)[1] in self.extensions

    def split(self, path: str) -> tuple[list[str], list[str]] | None:
        parts = components(path)
        wanted = (self.name or "").lower()
        for index, part in enumerate(parts):
            if part.lower() == wanted:
                return parts[:index], parts[index + 1:]
        return None

    def matches_path(self, path: str) -> bool:
        return self.split(path) is not None

    def matches(self, path: str) -> bool:
        return self.matches_extension(path) or self.matches_path(path)

    def map_file(self, path: str, package: PackageRef) -> str | None:
        split = self.split(path)
        if split is None:
            parts = components(path)
            split = (parts[:-1], parts[-1:])
        prefix, suffix = split
        return join(self.target, package.id if self.subdir else "", *([] if self.flatten else prefix), *suffix)

    @property
    def use_links(self) -> bool:
        return not self.mutable

    @property
    def conflict(self) -> str:
        return SKIP


Rule = GlobRule | RouteRule


@dataclass
class Ruleset:
    rules: list[Rule]
    default: int | None = None
    exclude: tuple[str, ...] = ()

    def __post_init__(self):
        if self.default is not None and not 0 <= self.default < len(self.rules):
            raise ValueError("Default rule index is out of range.")
        self._exclude = [glob_regex(pattern) for pattern in self.exclude]

    def excluded(self, path: str) -> bool:
        clean = join(path)
        return any(pattern.match(clean) for pattern in self._exclude)

    def find(self, path: str) -> Rule | None:
        for rule in self.rules:
            if rule.matches_path(path):
                return rule
        for rule in self.rules:
            if rule.matches_extension(path):
                return rule
        return self.rules[self.default] if self.default is not None else None

    def map(self, path: str, package: PackageRef) -> tuple[str, Rule] | None:
        if self.excluded(path):
            return None
        rule = self.find(path)
        mapped = rule.map_file(path, package) if rule else None
        return (mapped, rule) if mapped else None

    def map_file(self, path: str, package: PackageRef) -> str | None:
        result = self.map(path, package)
        return result[0] if result else None


def inside(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    base = root.resolve()
    if target != base and base not in target.parents:
        raise ValueError(f"Refusing to write outside the profile: {relative}")
    return target


def walk_files(root: Path):
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(files):
            path = Path(directory) / name
            if not path.is_symlink():
                yield path, path.relative_to(root).as_posix()


def install(
    package: PackageRef,
    ruleset: Ruleset,
    source: Path,
    profile: Path,
    no_links: bool = False,
) -> tuple[list[InstalledFile], list[str]]:
    """Installs the extracted package at `source` into `profile`. Returns installed and overwritten paths."""
    installed: list[InstalledFile] = []
    overwritten: list[str] = []
    for file, relative in walk_files(source):
        result = ruleset.map(relative, package)
        if not result:
            continue
        mapped, rule = result
        target = inside(profile, mapped)
        if target.exists() or target.is_symlink():
            if rule.conflict == SKIP:
                # Adopt existing configs so they stay tracked after an interrupted upgrade.
                if getattr(rule, "mutable", False) and target.is_file():
                    installed.append(InstalledFile(mapped, False, True))
                continue
            if rule.conflict == ERROR:
                raise ValueError(f"File already exists: {mapped}")
            overwritten.append(mapped)
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        linked = place(file, target, rule.use_links and not no_links)
        installed.append(InstalledFile(mapped, linked, getattr(rule, "mutable", False)))
    return installed, overwritten


def place(source: Path, target: Path, link: bool) -> bool:
    if link:
        try:
            os.link(source, target)
            return True
        except OSError as error:
            # Cross-device or filesystems without hard links (exFAT SD cards): copy instead.
            if error.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK, errno.ENOTSUP, errno.EOPNOTSUPP):
                raise
    shutil.copy2(source, target)
    return False


def remove_empty_parents(path: Path, root: Path) -> None:
    root = root.resolve()
    current = path.parent
    while current != root and root in current.parents:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def uninstall(files: list[InstalledFile], profile: Path, keep=lambda file: False) -> list[InstalledFile]:
    """Removes installed files. Returns the files that were kept by `keep`."""
    kept = []
    for file in files:
        if keep(file):
            kept.append(file)
            continue
        target = inside(profile, file.path)
        for candidate in (target, target.with_name(target.name + ".old")):
            if candidate.is_file() or candidate.is_symlink():
                candidate.unlink()
                remove_empty_parents(candidate, profile)
    return kept


def safe_member(name: str) -> str | None:
    text = name.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise ValueError(f"Archive contains an absolute path: {name}")
    parts = components(text)
    if ".." in parts:
        raise ValueError(f"Archive contains an unsafe path: {name}")
    return "/".join(parts) or None


def extract(archive: Path, target: Path) -> list[str]:
    """Extracts a zip safely. Returns the relative paths of the extracted files."""
    files = []
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len(members) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("Archive has too many files.")
        if sum(member.file_size for member in members) > MAX_ARCHIVE_BYTES:
            raise ValueError("Archive is too large once extracted.")
        for member in members:
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError(f"Archive contains a symbolic link: {member.filename}")
            relative = safe_member(member.filename)
            if not relative or member.is_dir() or member.filename.endswith(("/", "\\")):
                continue
            destination = inside(target, relative)
            if destination.exists():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with bundle.open(member) as stream, destination.open("wb") as out:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    written += len(chunk)
                    if written > member.file_size or written > MAX_ARCHIVE_BYTES:
                        raise ValueError("Archive entry is larger than declared.")
                    out.write(chunk)
            if member.create_system == 3 and mode & 0o777:
                destination.chmod((mode & 0o777) | 0o600)
            files.append(relative)
    return files

