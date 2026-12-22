# r2modman profile archives (.r2z), Thunderstore profile codes and Gale profile folders.
#
# Archive layout and config filters ported from loadsmith-thunderstore src/r2z and tempest
# src/command/{import,export}.rs (https://github.com/Kesomannen/loadsmith,
# https://github.com/Kesomannen/tempest), used under the Apache-2.0 licence. See NOTICE.
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import PackageRef, Version, package_id
from .install import glob_regex, inside, safe_member, walk_files

MANIFEST = "export.r2x"
CODE_URL = "https://thunderstore.io/api/experimental/legacyprofile/get/{}/"
CREATE_URL = "https://thunderstore.io/api/experimental/legacyprofile/create/"
CODE_PREFIX = "#r2modman"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
MAX_ARCHIVE = 64 << 20
MAX_CONFIG_FILE = 8 << 20
EXPORT_INCLUDE = [glob_regex(p) for p in ("BepInEx/config/*", "*.{cfg,txt,json,yml,yaml,ini}")]
EXPORT_EXCLUDE = [glob_regex(p) for p in ("{dotnet,_state,MelonLoader}/*", "GDWeave/{GDWeave.log,core/*,mods/*}",
                                           "mods.yml", "alternator.json", "alternator.lock", ".alternator/*")]
PLUGIN_MANIFEST = re.compile(r"^BepInEx/plugins/[^/]+/manifest\.json$")
IMPORT_EXCLUDE = [glob_regex(p) for p in (
    MANIFEST, "mods.yml", "alternator.json", "alternator.lock", ".alternator/*",
    "*.{dll,exe,scr,com,pif,bat,cmd,ps1,vbs,vbe,js,jse,wsf,wsh,hta,msi,msix,sys,drv,cpl,ocx,lnk,reg,inf,so,sh}")]


@dataclass
class ImportedMod:
    package: PackageRef
    enabled: bool = True


@dataclass
class ImportedProfile:
    name: str
    community: str | None
    mods: list[ImportedMod] = field(default_factory=list)


# A small YAML subset reader: block mappings and sequences with plain or quoted scalars, which is
# what r2modman and Gale write. JSON (valid YAML) is accepted too.

def scalar(text: str):
    text = text.strip()
    if not text or text == "~" or text == "null":
        return None
    if text[0] in "\"'":
        if text[0] == '"':
            return json.loads(text)
        return text[1:-1].replace("''", "'")
    if text[0] in "[{":
        return flow(text)
    lowered = text.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def split_flow(text: str) -> list[str]:
    parts, depth, quoted, start = [], 0, None, 0
    for index, char in enumerate(text):
        if quoted:
            quoted = None if char == quoted else quoted
        elif char in "\"'":
            quoted = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def flow(text: str):
    """Flow collections such as `{major: 1, minor: 0}`; JSON is the quoted special case."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    inner = text[1:-1]
    if text[0] == "[" and text.endswith("]"):
        return [scalar(item) for item in split_flow(inner)]
    if text[0] == "{" and text.endswith("}"):
        return dict((key, scalar(value or "")) for key, value in (split_key(item) for item in split_flow(inner)))
    raise ValueError(f"Unsupported YAML value: {text}")


def strip_comment(line: str) -> str:
    quoted = None
    for index, char in enumerate(line):
        if quoted:
            if char == quoted:
                quoted = None
        elif char in "\"'":
            quoted = char
        elif char == "#" and (index == 0 or line[index - 1] in " \t"):
            return line[:index]
    return line


def yaml_load(text: str):
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        return json.loads(stripped)
    lines = []
    for raw in text.splitlines():
        line = strip_comment(raw).rstrip()
        if line.strip() and not line.strip().startswith(("---", "...")):
            lines.append((len(line) - len(line.lstrip(" ")), line.strip()))
    value, index = parse_block(lines, 0, lines[0][0] if lines else 0)
    return value


def split_key(text: str):
    match = re.match(r'^("(?:[^"\\]|\\.)*"|\'[^\']*\'|[^:]+?)\s*:(?:\s+(.*)|$)', text)
    if not match:
        raise ValueError(f"Unsupported YAML line: {text}")
    return scalar(match[1]) if match[1][0] in "\"'" else match[1].strip(), match[2]


def parse_block(lines, index, indent):
    if index >= len(lines):
        return None, index
    if lines[index][1].startswith("- ") or lines[index][1] == "-":
        items = []
        while index < len(lines) and lines[index][0] == indent and (lines[index][1].startswith("- ") or lines[index][1] == "-"):
            rest = lines[index][1][1:].strip()
            if not rest:
                value, index = parse_block(lines, index + 1, lines[index + 1][0]) if index + 1 < len(lines) and lines[index + 1][0] > indent else (None, index + 1)
            elif re.match(r'^("[^"]*"|\'[^\']*\'|[^"\'\[{][^:]*?)\s*:(\s|$)', rest):
                # An inline mapping starting on the dash line continues at the dash's content column.
                child = indent + 2 + (len(lines[index][1][1:]) - len(lines[index][1][1:].lstrip(" ")) - 1)
                lines[index] = (child, rest)
                value, index = parse_block(lines, index, child)
            else:
                value, index = scalar(rest), index + 1
            items.append(value)
        return items, index
    mapping = {}
    while index < len(lines) and lines[index][0] == indent and not lines[index][1].startswith("- "):
        key, rest = split_key(lines[index][1])
        index += 1
        if rest is not None and rest.strip():
            mapping[key] = scalar(rest)
        elif index < len(lines) and (lines[index][0] > indent or (lines[index][0] == indent and lines[index][1].startswith("- "))):
            mapping[key], index = parse_block(lines, index, lines[index][0])
        else:
            mapping[key] = None
    return mapping, index


def version_of(value) -> Version:
    if isinstance(value, dict):
        return Version(int(value.get("major", 0)), int(value.get("minor", 0)), int(value.get("patch", 0)))
    return Version.parse(str(value))


def read_manifest(archive: zipfile.ZipFile) -> ImportedProfile:
    try:
        raw = archive.read(MANIFEST)
    except KeyError:
        raise ValueError("This is not a profile export: export.r2x is missing.") from None
    data = yaml_load(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("The profile export is damaged.")
    mods = []
    for item in data.get("mods") or []:
        try:
            ident = package_id(item["name"])
            version = version_of(item.get("version") or "0.0.0")
        except (KeyError, TypeError, ValueError):
            continue
        mods.append(ImportedMod(PackageRef(ident, version), item.get("enabled", True) is not False))
    name = str(data.get("profileName") or "Imported").strip() or "Imported"
    community = data.get("community")
    return ImportedProfile(name, str(community) if community else None, mods)


def open_archive(data: bytes) -> zipfile.ZipFile:
    if len(data) > MAX_ARCHIVE:
        raise ValueError("The profile export is too large.")
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("The profile export is not a valid archive.") from None


def import_configs(archive: zipfile.ZipFile, profile: Path) -> list[str]:
    """Copies config files from an export, skipping executables and identical files."""
    written = []
    for info in archive.infolist():
        if info.is_dir() or info.file_size > MAX_CONFIG_FILE:
            continue
        try:
            relative = safe_member(info.filename)
        except ValueError:
            continue
        if not relative:
            continue
        if relative.split("/", 1)[0] == "config":
            relative = f"BepInEx/{relative}"
        if any(regex.match(relative) for regex in IMPORT_EXCLUDE):
            continue
        target = inside(profile, relative)
        if write_file(target, archive.read(info)):
            written.append(relative)
    return written


def write_file(target: Path, data: bytes) -> bool:
    """Writes a fresh file (never through a hard link into the store); False if it was identical."""
    if target.is_file():
        if hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(data).digest():
            return False
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return True


def yaml_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def export_manifest(name: str, community: str, mods: list[ImportedMod]) -> str:
    lines = [f"profileName: {yaml_string(name)}", f"community: {yaml_string(community)}", "mods:"]
    for mod in mods:
        version = mod.package.version
        lines += [f"  - name: {yaml_string(mod.package.id)}", "    version:", f"      major: {version.major}",
                  f"      minor: {version.minor}", f"      patch: {version.patch}",
                  f"    enabled: {'true' if mod.enabled else 'false'}"]
    if not mods:
        lines[-1] = "mods: []"
    return "\n".join(lines) + "\n"


def export_r2z(profile: Path, name: str, community: str, mods: list[ImportedMod]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, export_manifest(name, community, mods))
        for file, relative in walk_files(profile):
            if PLUGIN_MANIFEST.match(relative) or any(regex.match(relative) for regex in EXPORT_EXCLUDE):
                continue
            if any(regex.match(relative) for regex in EXPORT_INCLUDE):
                archive.write(file, relative)
    return buffer.getvalue()


def fetch_code(code: str, fetch) -> bytes:
    code = code.strip()
    if not UUID.match(code):
        raise ValueError("Enter a profile code in the form 0123abcd-…, as shown by r2modman or Gale.")
    text = fetch(CODE_URL.format(code.lower()), MAX_ARCHIVE * 2).decode("ascii", errors="replace").strip()
    if not text.startswith(CODE_PREFIX):
        raise ValueError("Thunderstore returned an unexpected response for this code.")
    try:
        return base64.b64decode(text[len(CODE_PREFIX):].strip(), validate=False)
    except ValueError:
        raise ValueError("The profile code's data is damaged.") from None


def upload_code(data: bytes, post) -> str:
    body = (CODE_PREFIX + "\n" + base64.b64encode(data).decode()).encode()
    response = json.loads(post(CREATE_URL, body, "application/octet-stream"))
    key = str(response.get("key") or "")
    if not UUID.match(key):
        raise ValueError("Thunderstore did not return a profile code.")
    return key


def gale_mods(folder: Path) -> list[ImportedMod]:
    """Mods in a Gale (or r2modman) profile folder, from each plugin folder's manifest.json.

    Folders are named Owner-Name, and files ending in .old mark a disabled mod."""
    mods = {}
    plugins = folder / "BepInEx" / "plugins"
    if not plugins.is_dir():
        return []
    for manifest in sorted(plugins.glob("*/manifest.json")):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
            ident = package_id(manifest.parent.name)
            version = Version.parse(str(data.get("version_number")))
        except (OSError, ValueError, AttributeError):
            continue
        files = [path for path in manifest.parent.rglob("*") if path.is_file() and path.name != "manifest.json"]
        enabled = not files or not all(path.name.endswith(".old") for path in files)
        mods[ident.lower()] = ImportedMod(PackageRef(ident, version), enabled)
    return list(mods.values())


def copy_configs(source: Path, profile: Path) -> list[str]:
    """Copies a Gale profile's config folder."""
    copied = []
    config = source / "BepInEx" / "config"
    for file, relative in walk_files(config) if config.is_dir() else ():
        if file.stat().st_size > MAX_CONFIG_FILE:
            continue
        if write_file(inside(profile, f"BepInEx/config/{relative}"), file.read_bytes()):
            copied.append(f"BepInEx/config/{relative}")
    return copied
