# Mod loaders: install rules for packages and the loader itself, and launch preparation.
#
# Translated to Python, and modified, from loadsmith-loader lib.rs, context.rs, doorstop.rs and loaders/bep_in_ex.rs
# (https://github.com/Kesomannen/loadsmith), used under the Apache-2.0 licence. See NOTICE.
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .core import Checksum
from .install import GlobRule, RouteRule, Ruleset, glob_regex, walk_files

DOORSTOP_FALLBACK = 3
PRELOADERS = ("BepInEx.Unity.Mono.Preloader.dll", "BepInEx.Unity.IL2CPP.dll", "BepInEx.Preloader.dll", "BepInEx.IL2CPP.dll")
# Our own files at the profile root must never be copied into the game folder.
PRIVATE = ("alternator.json", "alternator.lock", ".alternator/")


@dataclass
class LaunchContext:
    profile: Path
    game: Path
    proton: bool = False

    def proton_path(self, path: Path | str) -> str:
        return f"Z:{path}" if self.proton else str(path)

    def copy_to_game(self, patterns: list[str], top_level: bool = False) -> list[str]:
        """Copies matching profile files (and, with `top_level`, every loose root file) into the
        game folder, skipping identical files."""
        regexes = [glob_regex(pattern) for pattern in patterns]
        copied = []
        for file, relative in walk_files(self.profile):
            if relative.startswith(PRIVATE):
                continue
            if not (top_level and "/" not in relative) and not any(regex.match(relative) for regex in regexes):
                continue
            target = self.game / relative
            if target.is_file() and Checksum.of_file(target) == Checksum.of_file(file):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{target.name}.alternator")
            shutil.copy2(file, temporary)
            if relative.endswith(".sh"):
                # Zips made on Windows lose the executable bit of native launch scripts.
                temporary.chmod(temporary.stat().st_mode | 0o755)
            os.replace(temporary, target)
            copied.append(relative)
        return copied


def doorstop_flags(profile: Path) -> tuple[str, str]:
    """Doorstop 3 and 4 renamed their flags. `.doorstop_version` ships with the loader package."""
    path = profile / ".doorstop_version"
    if path.is_file():
        text = path.read_text(errors="replace").strip()
        major = text.split(".", 1)[0]
        if not major.isdigit():
            raise ValueError(f"Invalid .doorstop_version: {text}")
        version = int(major)
    else:
        version = DOORSTOP_FALLBACK
    if version == 3:
        return "--doorstop-enable", "--doorstop-target"
    if version == 4:
        return "--doorstop-enabled", "--doorstop-target-assembly"
    raise ValueError(f"Unsupported Doorstop version {version}.")


def preloader(profile: Path) -> Path:
    core = profile / "BepInEx" / "core"
    if not core.is_dir():
        raise ValueError("BepInEx is not installed in this profile. Add the BepInEx pack first.")
    names = {entry.name for entry in core.iterdir()}
    for name in PRELOADERS:
        if name in names:
            return core / name
    raise ValueError("The BepInEx preloader is missing. Reinstall the BepInEx pack.")


def bepinex_default_rules() -> Ruleset:
    return Ruleset([
        RouteRule("BepInEx/config", subdir=False, mutable=True),
        RouteRule("BepInEx/patchers"),
        RouteRule("BepInEx/core"),
        RouteRule("BepInEx/monomod", extensions=("mm.dll",)),
        RouteRule("BepInEx/plugins", extensions=("dll",)),
    ], default=4)


@dataclass
class BepInEx:
    package_rules: Ruleset = field(default_factory=bepinex_default_rules)
    id: str = "bepinex"
    config_dirs: tuple[str, ...] = ("BepInEx/config",)
    log_file: str = "BepInEx/LogOutput.log"
    proxy_dll: str = "winhttp.dll"

    @property
    def loader_rules(self) -> Ruleset:
        return Ruleset([
            GlobRule("*/*.{ini,cfg}", ".", strip_levels=1),
            GlobRule("*/*", ".", strip_levels=1, links=True),
        ])

    def prepare_launch(self, ctx: LaunchContext) -> list[str]:
        return ctx.copy_to_game(["doorstop_libs/*", "dotnet/*", "corlibs/*"], top_level=True)

    def installed_in(self, folder: Path) -> bool:
        return (folder / self.proxy_dll).is_file() or (folder / "doorstop_config.ini").is_file() \
            or (folder / "start_game_bepinex.sh").is_file()

    def launch_args(self, ctx: LaunchContext, vanilla: bool = False) -> list[str]:
        enable, target = doorstop_flags(ctx.profile)
        if vanilla:
            return [enable, "false"]
        return [enable, "true", target, ctx.proton_path(preloader(ctx.profile))]

    def package_dir(self, package) -> str | None:
        rules = self.package_rules
        if rules.default is None:
            return None
        return rules.rules[rules.default].map_file("", package)
