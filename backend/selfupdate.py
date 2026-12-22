# Finds newer Alternator releases on GitHub. Decky's own installer replaces the plugin.
from __future__ import annotations

import json
import logging
import re
import threading
import time
from urllib.request import HTTPSHandler, Request, build_opener

from engine.net import USER_AGENT, tls_context

log = logging.getLogger("alternator")
REPO = "siljelb/decky-alternator"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
ASSET = "Alternator.zip"
# release.yml writes this before the changelog section, after the install instructions.
MARKER = "<!-- changelog -->"
FRESH = 3600
VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")


def version_key(text):
    """Semantic version order; a pre-release sorts before its release. None when unparsable."""
    match = VERSION.fullmatch(text.strip())
    if not match:
        return None
    major, minor, patch, pre = match.groups()
    parts = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in pre.split(".")) if pre else ()
    return int(major), int(minor), int(patch), not pre, parts


def github(url):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with build_opener(HTTPSHandler(context=tls_context())).open(request, timeout=15) as response:
        data = response.read((2 << 20) + 1)
    if len(data) > 2 << 20:
        raise ValueError("GitHub response exceeded size limit.")
    return json.loads(data)


class SelfUpdate:
    def __init__(self, current, fetch=github):
        self.current = current
        self.fetch = fetch
        self.result = None
        self.lock = threading.Lock()

    def check(self, force=False):
        """The newest published release with an Alternator.zip, pre-releases included, cached for an hour."""
        with self.lock:
            if self.result and not force and time.time() - self.result["checked"] < FRESH:
                return self.result
            try:
                releases = self.fetch(API)
            except Exception as error:  # noqa: BLE001 - offline, rate limited or a bad response
                log.warning("Alternator update check failed: %s", error)
                raise ValueError("GitHub is unavailable. Try again later.") from error
            best = None
            for release in releases if isinstance(releases, list) else []:
                key = version_key(str(release.get("tag_name", "")))
                asset = next((item for item in release.get("assets") or [] if item.get("name") == ASSET), None)
                if release.get("draft") or not key or not asset or not asset.get("browser_download_url"):
                    continue
                if not best or key > best[0]:
                    best = key, release, asset
            current = version_key(self.current)
            result = dict(current=self.current, latest="", available=False, url="", sha256="", notes="", page="",
                          checked=time.time())
            if best:
                key, release, asset = best
                body = str(release.get("body") or "")
                digest = str(asset.get("digest") or "")
                result.update(
                    latest=str(release["tag_name"]).lstrip("v"),
                    available=bool(current and key > current),
                    url=asset["browser_download_url"],
                    sha256=digest.removeprefix("sha256:") if digest.startswith("sha256:") else "",
                    notes=(body.split(MARKER, 1)[1] if MARKER in body else body).strip()[:20000],
                    page=str(release.get("html_url") or ""))
            self.result = result
            return result
