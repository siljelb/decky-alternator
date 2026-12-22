"""Read-only access to Gale's data folder: its game list and profiles, for discovery and import.

Alternator never writes to Gale's folder or reads its database."""
import json
import re
from pathlib import Path

SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*")


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


class GaleData:
    def __init__(self, base, root=None):
        self.base = Path(base)
        self.root = Path(root) if root else self.base

    def games(self):
        """BepInEx games from Gale's cached game list: slug, name, Steam app id, stores, loader package."""
        found = []
        for game in read_json(self.base / "games.json", {}).get("games", []):
            if not isinstance(game, dict) or game.get("server"):
                continue
            slug = game.get("slug", "")
            appid = (game.get("platforms", {}).get("steam") or {}).get("id")
            loader = game.get("modLoader") or {}
            if not (isinstance(slug, str) and SLUG.fullmatch(slug) and isinstance(appid, int)
                    and loader.get("name") == "BepInEx"):
                continue
            stores = [s for s in ("Thunderstore", "Hexium") if s in (game.get("backends") or ["Thunderstore"])]
            found.append(dict(slug=slug, name=str(game.get("name") or slug), appid=appid, stores=stores,
                              loaderPackage=loader.get("packageName") or None))
        return found

    def profiles(self, slug):
        folder = self.root / slug / "profiles"
        try:
            return sorted((p.name for p in folder.iterdir() if p.is_dir()), key=str.casefold)
        except OSError:
            return []

    def profile(self, slug, name):
        if name not in self.profiles(slug):
            raise ValueError("Gale profile not found. Refresh the list.")
        return self.root / slug / "profiles" / name
