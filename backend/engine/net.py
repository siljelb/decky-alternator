# HTTP access restricted to the two stores, with bounded, cancellable downloads.
from __future__ import annotations

import os
import ssl
import threading
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

USER_AGENT = "Alternator (Decky Loader; +https://github.com/siljelb/decky-alternator)"
HOSTS = ("thunderstore.io", "hexium.gg")
DOWNLOAD_LIMIT = 1 << 30
CHUNK = 1 << 16
CA_BUNDLES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem", "/etc/pki/tls/certs/ca-bundle.crt",
              "/etc/ssl/ca-bundle.pem")


class Cancelled(Exception):
    pass


def trusted(url: str) -> bool:
    """HTTPS on the two stores and their CDN subdomains only."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(host == item or host.endswith("." + item) for item in HOSTS)


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted(newurl):
            raise ValueError("The store redirected to an unsupported host.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@cache
def tls_context() -> ssl.SSLContext:
    """Decky's bundled OpenSSL looks for CA certificates in its build machine's /usr/lib/ssl, which
    SteamOS and Arch-based systems lack, and Decky only gives its own requests a certifi context."""
    context = ssl.create_default_context()
    if context.cert_store_stats()["x509_ca"]:
        return context
    for path in CA_BUNDLES:
        if os.path.isfile(path):
            context.load_verify_locations(cafile=path)
            return context
    try:
        import certifi
        context.load_verify_locations(cafile=certifi.where())
    except ImportError:
        pass
    return context


def open_url(url: str, timeout: float = 30, data: bytes | None = None, content_type: str = ""):
    if not trusted(url):
        raise ValueError(f"Unsupported download host: {urlsplit(url).hostname or url}")
    headers = {"User-Agent": USER_AGENT, **({"Content-Type": content_type} if content_type else {})}
    return build_opener(HTTPSHandler(context=tls_context()), Redirects()).open(Request(url, data=data, headers=headers), timeout=timeout)


def fetch(url: str, limit: int) -> bytes:
    with open_url(url, timeout=15) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Store response exceeded size limit.")
    return data


def post(url: str, body: bytes, content_type: str, limit: int = 1 << 20) -> bytes:
    with open_url(url, timeout=60, data=body, content_type=content_type) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Store response exceeded size limit.")
    return data


def download(url: str, target: Path, progress=None, cancel: threading.Event | None = None,
             limit: int = DOWNLOAD_LIMIT) -> int:
    """Streams `url` into `target`. `progress(bytes_so_far)` is called per chunk."""
    total = 0
    with open_url(url) as response, open(target, "wb") as out:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            chunk = response.read(CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("Download exceeded size limit.")
            out.write(chunk)
            if progress:
                progress(total)
    return total
