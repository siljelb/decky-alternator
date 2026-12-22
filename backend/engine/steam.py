# Steam platform: locate games, detect Proton, enable the BepInEx proxy DLL in the Wine prefix,
# and launch through the running Steam client.
#
# Modelled on loadsmith-platform steam.rs (https://github.com/Kesomannen/loadsmith), used under the
# Apache-2.0 licence. See NOTICE. Proton handling follows Wine's registry format and Doorstop's
# documentation.
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

DLL_OVERRIDES = "[Software\\\\Wine\\\\DllOverrides]"


def steam_root(home: Path) -> Path:
    for candidate in (home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root"):
        if candidate.is_dir():
            return candidate
    return home / ".local/share/Steam"


def libraries(steam: Path) -> list[Path]:
    steamapps = steam / "steamapps"
    found = [steamapps]
    try:
        text = (steamapps / "libraryfolders.vdf").read_text(errors="replace")
    except OSError:
        return found
    for path in re.findall(r'"path"\s+"([^"]+)"', text):
        library = Path(path.replace("\\\\", "\\")) / "steamapps"
        if library.is_absolute() and library not in found:
            found.append(library)
    return found


@dataclass
class SteamGame:
    appid: int
    steamapps: Path
    folder: Path

    @property
    def prefix(self) -> Path:
        return self.steamapps / "compatdata" / str(self.appid) / "pfx"


def find_game(steam: Path, appid: int) -> SteamGame | None:
    for steamapps in libraries(steam):
        manifest = steamapps / f"appmanifest_{appid}.acf"
        try:
            text = manifest.read_text(errors="replace")
        except OSError:
            continue
        match = re.search(r'"installdir"\s+"([^"/\\]+)"', text)
        if match and match[1] not in (".", ".."):
            return SteamGame(appid, steamapps, steamapps / "common" / match[1])
    return None


def vdf_block(text: str, key: str) -> str | None:
    """The body of `"key" { ... }`, matching nested braces outside quoted strings."""
    match = re.search(rf'"{re.escape(key)}"\s*\{{', text, re.I)
    if not match:
        return None
    depth, quoted, start = 1, False, match.end()
    for index in range(start, len(text)):
        char = text[index]
        if char == '"' and text[index - 1] != "\\":
            quoted = not quoted
        elif not quoted and char == "{":
            depth += 1
        elif not quoted and char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index]
    return None


def compat_tool(steam: Path, appid: int) -> str | None:
    """The tool chosen for this game in Steam's settings, if any."""
    try:
        text = (steam / "config/config.vdf").read_text(errors="replace")
    except OSError:
        return None
    mapping = vdf_block(text, "CompatToolMapping")
    entry = vdf_block(mapping, str(appid)) if mapping else None
    name = re.search(r'"name"\s+"([^"]*)"', entry) if entry else None
    return name[1] if name and name[1] else None


def uses_proton(steam: Path, game: SteamGame, exe_names: list[str] = ()) -> bool:
    """Steam only downloads one platform's depot, so the executables show which build is installed."""
    tool = compat_tool(steam, game.appid)
    if tool:
        return "linux" not in tool.lower() and "native" not in tool.lower()
    names = {name.lower() for name in exe_names}
    try:
        present = {entry.name.lower() for entry in game.folder.iterdir()}
    except OSError:
        present = set()
    windows = {name for name in names if name.endswith(".exe")}
    if names and present & names:
        return bool(present & windows) and not (present & (names - windows))
    if any(name.endswith(".exe") for name in present):
        return True
    return game.prefix.is_dir()


def set_dll_override(user_reg: Path, dll: str, value: str = "native,builtin") -> bool:
    """Adds `"dll"="native,builtin"` to Wine's DllOverrides. Returns False if it was already set.

    Only call while the game is not running: Wine rewrites user.reg on exit."""
    text = user_reg.read_text(encoding="utf-8", errors="surrogateescape")
    line = f'"{dll}"="{value}"'
    lines = text.split("\n")
    start = next((i for i, item in enumerate(lines) if item.startswith(DLL_OVERRIDES)), None)
    if start is None:
        stamp = int(time.time())
        text = text.rstrip("\n") + f"\n\n{DLL_OVERRIDES} {stamp}\n#time={stamp:x}\n{line}\n"
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
        key = f'"{dll}"='.lower()
        existing = next((i for i in range(start + 1, end) if lines[i].lower().startswith(key)), None)
        if existing is not None:
            if lines[existing] == line:
                return False
            lines[existing] = line
        else:
            insert = end
            while insert > start + 1 and not lines[insert - 1].strip():
                insert -= 1
            lines.insert(insert, line)
        text = "\n".join(lines)
    temporary = user_reg.with_name(user_reg.name + ".alternator")
    temporary.write_text(text, encoding="utf-8", errors="surrogateescape")
    shutil.copymode(user_reg, temporary)
    os.replace(temporary, user_reg)
    return True


def running_executables(names: list[str]) -> bool:
    """True if one of `names` (e.g. the schema's exeNames) is running for this user."""
    wanted = {name.lower() for name in names}
    wanted |= {name[:15] for name in wanted}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            comm = (entry / "comm").read_text().strip().lower()
            cmdline = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        exe = os.fsdecode(cmdline[0]).replace("\\", "/").rsplit("/", 1)[-1].lower() if cmdline and cmdline[0] else ""
        if comm in wanted or exe in wanted:
            return True
    return False


def applaunch(appid: int, args: list[str], env: dict, home: Path) -> None:
    """Asks the running Steam client to start the game with extra arguments."""
    steam = shutil.which("steam", path=env.get("PATH")) or "/usr/bin/steam"
    subprocess.Popen([steam, "-applaunch", str(appid), *args], env=env, cwd=home, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
