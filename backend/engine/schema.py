# Thunderstore ecosystem schema: per-game loader and install rules, and the list of loader packages.
#
# Translated to Python, and modified, from tempest src/schema.rs and loadsmith-thunderstore src/schema.rs
# (https://github.com/Kesomannen/tempest, https://github.com/Kesomannen/loadsmith),
# used under the Apache-2.0 licence. See NOTICE.
from __future__ import annotations

import gzip
import json
import time
from pathlib import Path

from .core import same_id
from .install import RouteRule, Ruleset
from .loaders import BepInEx, bepinex_default_rules

SCHEMA_URL = "https://thunderstore.io/api/experimental/schema/dev/latest/"
SCHEMA_LIMIT = 32 << 20
MAX_AGE = 24 * 3600
BEPINEX_LOADERS = ("bepinex", "bepisloader")
# Used when the schema is unavailable and for Hexium-only games, which are BepInEx games.
FALLBACK_LOADERS = [
    {"packageId": "denikson-BepInExPack_Valheim", "rootFolder": "BepInExPack_Valheim", "loader": "bepinex"},
    {"packageId": "bbepis-BepInExPack", "rootFolder": "BepInExPack", "loader": "bepinex"},
]
KEEP = ("packageLoader", "installRules", "relativeFileExclusions", "distributions", "exeNames",
        "dataFolderName", "steamFolderName", "gameInstanceType")


def compact(data: dict) -> dict:
    """Keep only what the engine uses, so the cache is small and quick to load."""
    games = {}
    for slug, game in (data.get("games") or {}).items():
        configs = [{**{key: config.get(key) for key in KEEP}, "displayName": (config.get("meta") or {}).get("displayName")}
                   for config in game.get("r2modman") or []]
        if configs:
            games[slug] = configs
    return {"games": games, "modloaderPackages": data.get("modloaderPackages") or []}


def rule_to_routes(rule: dict, prefix: str = "") -> list[RouteRule]:
    method = rule.get("trackingMethod", "subdir")
    if method == "package-zip":
        raise ValueError("This game installs mods as whole archives, which Alternator does not support yet.")
    route = rule["route"]
    name = route.rsplit("/", 1)[-1]
    target = f"{prefix}/{route}" if prefix else route
    routes = [RouteRule(
        target, name=name,
        extensions=tuple(ext.removeprefix(".") for ext in rule.get("defaultFileExtensions") or ()),
        subdir=method in ("subdir", "subdir-no-flatten"),
        flatten=method in ("subdir", "none"),
        mutable=method in ("state", "none"),
    )]
    child = f"{prefix}/{name}" if prefix else name
    for sub in rule.get("subRoutes") or []:
        routes.extend(rule_to_routes(sub, child))
    return routes


def convert_ruleset(config: dict) -> Ruleset:
    rules = config.get("installRules") or []
    default = next((i for i, rule in enumerate(rules) if rule.get("isDefaultLocation")), None)
    converted = [route for rule in rules for route in rule_to_routes(rule)]
    if default is not None:
        # Sub-routes are flattened in, so the default index must count them.
        default = sum(len(rule_to_routes(rule)) for rule in rules[:default])
    return Ruleset(converted, default=default, exclude=tuple(config.get("relativeFileExclusions") or ()))


class Schema:
    def __init__(self, data: dict | None = None):
        data = data or {}
        self.games: dict[str, list[dict]] = data.get("games") or {}
        self.loaders: list[dict] = data.get("modloaderPackages") or FALLBACK_LOADERS

    @classmethod
    def load(cls, cache: Path, fetch, force: bool = False) -> "Schema":
        """Refresh daily. A failed refresh uses the cache, then built-in BepInEx defaults."""
        path = cache / "schema.v2.json.gz"
        cached = None
        try:
            cached = json.loads(gzip.decompress(path.read_bytes()))
            if not force and time.time() - path.stat().st_mtime < MAX_AGE:
                return cls(cached)
        except (OSError, ValueError, EOFError):
            pass
        try:
            data = compact(json.loads(fetch(SCHEMA_URL, SCHEMA_LIMIT)))
            if not data["games"]:
                raise ValueError("Empty schema")
        except Exception:
            return cls(cached)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(gzip.compress(json.dumps(data).encode(), compresslevel=6))
        temporary.replace(path)
        return cls(data)

    def config(self, slug: str, appid: int | None = None) -> dict | None:
        configs = self.games.get(slug) or []
        for config in configs:
            for dist in config.get("distributions") or []:
                if dist.get("platform") == "steam" and str(dist.get("identifier")) == str(appid):
                    return config
        return configs[0] if configs else None

    def loader(self, slug: str, appid: int | None = None) -> BepInEx:
        config = self.config(slug, appid)
        if config is None:
            return BepInEx(bepinex_default_rules())
        kind = config.get("packageLoader")
        if kind not in BEPINEX_LOADERS:
            raise ValueError(f"Alternator only supports BepInEx games so far. This game uses {kind or 'no loader'}.")
        return BepInEx(convert_ruleset(config))

    def exe_names(self, slug: str, appid: int | None = None) -> list[str]:
        config = self.config(slug, appid)
        return list((config or {}).get("exeNames") or [])

    def steam_games(self):
        """(slug, appid, display name) for every BepInEx game with a Steam distribution."""
        for slug, configs in self.games.items():
            for config in configs:
                if config.get("packageLoader") not in BEPINEX_LOADERS or config.get("gameInstanceType") == "server":
                    continue
                for dist in config.get("distributions") or []:
                    identifier = str(dist.get("identifier") or "")
                    if dist.get("platform") == "steam" and identifier.isdigit():
                        yield slug, int(identifier), config.get("displayName") or slug

    def loader_package(self, package_id: str) -> dict | None:
        return next((entry for entry in self.loaders if same_id(entry.get("packageId", ""), package_id)), None)

    def is_mod_loader(self, package_id: str) -> bool:
        return self.loader_package(package_id) is not None
