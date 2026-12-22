"""Store indexes for Discover search and the engine registries."""
import base64
import gzip
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import threading
import time
import zlib
from http.client import HTTPException
from urllib.error import HTTPError

from engine.net import fetch, trusted  # noqa: F401 - trusted is part of this module's API

NAME = re.compile(r"[A-Za-z0-9_]+")
VERSION = re.compile(r"\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?")
STORES = ("Thunderstore", "Hexium")

# A broken gzip stream or dropped connection must only affect its own source.
STORE_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError, EOFError, zlib.error)
log = logging.getLogger("alternator")


def listing(url):
    """Decode both plain and gzipped index or chunk lists, bounding decompressed size."""
    raw = fetch(url, 16 << 20)
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
            raw = f.read((64 << 20) + 1)
    if len(raw) > 64 << 20:
        raise ValueError("Store index too large.")
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("Invalid store listing.")
    return data


def download_template(owner, name, version, source):
    """Thunderstore download URLs follow a fixed pattern, so the cache only stores other URLs."""
    if source == STORES[0]:
        return f"https://thunderstore.io/package/download/{owner}/{name}/{version}/"
    return ""


def normalize(item, source):
    """Retain active versions with dependencies, sizes and download URLs for one store-specific package.

    Deprecated and NSFW packages are kept, flagged, because other mods may still depend on them.
    Search hides them."""
    owner, _, name = item["full_name"].partition("-")
    if not NAME.fullmatch(owner) or not NAME.fullmatch(name):
        return None
    releases = []
    for version in item["versions"]:
        number = version.get("version_number") or version["full_name"].split("-", 2)[-1]
        if version.get("is_active", True) and VERSION.fullmatch(number):
            release = dict(version=number, dependencies=version.get("dependencies", []),
                           size=int(version.get("file_size") or 0))
            url = version.get("download_url") or ""
            if url and url != download_template(owner, name, number, source) and trusted(url):
                release["url"] = url
            releases.append(release)
    if not releases:
        return None
    latest = next(v for v in item["versions"] if v.get("is_active", True))
    entry = dict(owner=owner, name=name, description=latest.get("description", ""),
                 categories=item.get("categories", []), updated=item.get("date_updated", ""),
                 downloads=sum(v.get("downloads", 0) for v in item["versions"]),
                 source=source, releases=releases, icon=latest.get("icon") or "")
    if item.get("is_deprecated"):
        entry["deprecated"] = True
    if item.get("has_nsfw_content"):
        entry["nsfw"] = True
    return entry


def community(slug, source):
    """Both stores serve the Thunderstore API under a per-game base URL."""
    return (f"https://thunderstore.io/c/{slug}" if source == STORES[0]
            else f"https://{slug}.hexium.gg")


def store_items(slug, source):
    """Stream each community's index chunks without retaining all raw versions."""
    for chunk in listing(community(slug, source) + "/api/v1/package-listing-index/"):
        for item in listing(chunk):
            entry = normalize(item, source)
            if entry:
                yield entry


def persist(path, data):
    """Replace a complete cache file atomically after a successful refresh."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


class Catalogue:
    """Cache each source independently, keeping variants for the same package together."""
    def __init__(self, cache):
        """Keep hot results in memory and use the Decky runtime directory for disk cache."""
        self.cache = cache
        self.lock = threading.Lock()
        self.loaded = {}
        self.retry = {}
        self.changelogs = {}

    def entries(self, slug, stores, force):
        """Serialize refreshes and use stale results while an unavailable source backs off."""
        rows, warnings = [], []
        with self.lock:
            for source in stores:
                key = (slug, source)
                path = self.cache / f"{slug}-{source}.v2.json.gz"
                if key not in self.loaded:
                    try:
                        self.loaded[key] = (path.stat().st_mtime, json.loads(gzip.decompress(path.read_bytes())))
                    except STORE_ERRORS:
                        self.loaded[key] = (0, [])
                stamp, items = self.loaded[key]
                now = time.time()
                if force or (now - stamp > 1800 and now > self.retry.get(key, 0)):
                    try:
                        fresh = list(store_items(slug, source))
                        if not fresh:
                            raise ValueError("Empty catalogue")
                        persist(path, gzip.compress(json.dumps(fresh).encode(), compresslevel=1))
                        self.loaded[key] = now, fresh
                        items = fresh
                        self.retry.pop(key, None)
                    except STORE_ERRORS as error:
                        log.warning("Could not refresh the %s index for %s: %r", source, slug, error)
                        self.retry[key] = now + 90
                if key in self.retry:
                    warnings.append(source + (" offline · cached results" if items else " unavailable"))
                rows.extend(items)
            self.loaded = {key: val for key, val in self.loaded.items() if key[0] == slug}
        return rows, warnings

    def rows(self, slug, source, force=False):
        """All cached packages of one source, refreshing when stale. Used by the engine registries."""
        rows, warnings = self.entries(slug, [source], force)
        if not rows and warnings:
            raise ValueError(f"{source} is unavailable. Check the connection and try again.")
        return rows

    def query(self, game, filters):
        """Filter before grouping so source choices and category filters remain exact."""
        rows, warnings = self.entries(game["slug"], game["stores"], filters.get("refresh"))
        text = filters.get("text", "").casefold().split()
        grouped, categories = {}, set()
        for row in rows:
            if row.get("deprecated") or row.get("nsfw"):
                continue
            categories.update(row["categories"])
            if filters.get("source") and row["source"] != filters["source"]:
                continue
            if filters.get("category") and filters["category"] not in row["categories"]:
                continue
            key = (row["owner"] + "-" + row["name"]).casefold()
            grouped.setdefault(key, []).append(row)
        results = []
        for key, variants in grouped.items():
            haystack = (key + " " + " ".join(r["description"] for r in variants)).casefold()
            if not all(word in haystack for word in text):
                continue
            results.append({"id": key, "variants": variants})
        sort = filters.get("sort")
        if sort == "Name":
            results.sort(key=lambda g: g["variants"][0]["name"].casefold())
        else:
            field = "updated" if sort == "Updated" else "downloads"
            results.sort(key=lambda g: max(v[field] for v in g["variants"]), reverse=True)
        start = max(0, int(filters.get("page", 0))) * 12
        return dict(items=results[start:start + 12], categories=sorted(categories),
                    count=len(results), warnings=warnings)

    def changelog(self, slug, source, ident, version):
        """The CHANGELOG.md published with one release, or "" when it has none."""
        source = next((s for s in STORES if s.casefold() == str(source).casefold()), None)
        owner, _, name = str(ident).partition("-")
        if (not source or not re.fullmatch(r"[a-z0-9-]+", slug) or not NAME.fullmatch(owner)
                or not NAME.fullmatch(name) or not VERSION.fullmatch(str(version))):
            raise ValueError("Unknown package.")
        # Thunderstore's experimental API is global; Hexium serves it per game.
        base = "https://thunderstore.io" if source == STORES[0] else community(slug, source)
        url = f"{base}/api/experimental/package/{owner}/{name}/{version}/changelog/"
        if url not in self.changelogs:
            try:
                text = json.loads(fetch(url, 1 << 20)).get("markdown") or ""
            except HTTPError as error:
                if error.code != 404:
                    log.warning("Could not read the changelog for %s %s: %r", ident, version, error)
                    raise ValueError(f"{source} is unavailable. Try again later.") from error
                text = ""
            except STORE_ERRORS as error:
                log.warning("Could not read the changelog for %s %s: %r", ident, version, error)
                raise ValueError(f"{source} is unavailable. Try again later.") from error
            self.changelogs[url] = text if isinstance(text, str) else ""
        return self.changelogs[url]

    def icon(self, url):
        """Cache small raster files only. Unsupported formats fall back to text."""
        if not trusted(url):
            return ""
        path = self.cache / "icons" / hashlib.sha256(url.encode()).hexdigest()
        try:
            data = path.read_bytes() if path.exists() else fetch(url, 512 << 10)
            if data.startswith(b"\x89PNG"):
                mime = "png"
            elif data.startswith(b"\xff\xd8"):
                mime = "jpeg"
            elif data[8:12] == b"WEBP":
                mime = "webp"
            else:
                return ""
            if not path.exists():
                persist(path, data)
            return "data:image/" + mime + ";base64," + base64.b64encode(data).decode()
        except STORE_ERRORS:
            return ""

