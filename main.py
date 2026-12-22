"""Decky entry point for Alternator. All game launches are explicit user actions."""

import asyncio
import functools
import inspect
import json
import sys
from pathlib import Path

import decky

sys.path.insert(0, str(Path(__file__).parent / "backend"))
from library import Library
from selfupdate import SelfUpdate


def plugin_version():
    """Decky passes package.json's version; read it directly when run outside Decky."""
    if getattr(decky, "DECKY_PLUGIN_VERSION", ""):
        return decky.DECKY_PLUGIN_VERSION
    try:
        return json.loads((Path(__file__).parent / "package.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return ""


def logged(cls):
    """Decky does not write RPC exceptions to the plugin log, so record them here before re-raising.
    ValueErrors are user-facing messages; anything else is logged with its traceback."""
    def wrap(name, method):
        @functools.wraps(method)
        async def call(*args):
            try:
                return await method(*args)
            except ValueError as error:
                decky.logger.warning("%s: %s", name, error)
                raise
            except Exception:
                decky.logger.exception("%s failed", name)
                raise
        return call
    for name, method in list(vars(cls).items()):
        if not name.startswith("_") and inspect.iscoroutinefunction(method):
            setattr(cls, name, wrap(name, method))
    return cls


@logged
class Plugin:
    """Decky RPC surface. Filesystem and network work runs off the asyncio event loop;
    long profile changes return a job that the UI polls."""

    async def _main(self):
        self.library = Library(decky.DECKY_USER_HOME, decky.DECKY_PLUGIN_SETTINGS_DIR,
                               decky.DECKY_PLUGIN_RUNTIME_DIR)
        self.icons = asyncio.Semaphore(4)
        self.selfupdate = SelfUpdate(plugin_version())
        self.library.updater.start()

    async def _unload(self):
        self.library.updater.stop.set()

    async def status(self):
        """Return the library, preferences, tasks and Alternator's version as a single UI snapshot."""
        data = await asyncio.to_thread(self.library.status)
        return {**data, "version": self.selfupdate.current}

    async def configure(self, action, slug, value):
        """Apply one preference change, then return the same shape as status."""
        await asyncio.to_thread(self.library.configure, action, slug, value)
        return await self.status()

    async def alternator_release(self, force=False):
        """The newest Alternator release on GitHub and whether it is newer than this one."""
        return await asyncio.to_thread(self.selfupdate.check, bool(force))

    async def launch(self, slug, profile):
        """Copy the loader into the game folder and start it through Steam. A null profile is vanilla."""
        return await asyncio.to_thread(self.library.launch, slug, profile)

    async def artwork(self, slug):
        """Read local Steam hero art only for a discovered app."""
        return await asyncio.to_thread(self.library.artwork, slug)

    async def browse(self, slug, filters):
        """Query a page of merged store results. The worker updates the cache as needed."""
        game = await asyncio.to_thread(self.library.game, slug)
        return await asyncio.to_thread(self.library.catalogue.query, game, filters)

    async def icon(self, url):
        """Return a cached inline image or an empty string for the initials fallback."""
        async with self.icons:
            return await asyncio.to_thread(self.library.catalogue.icon, url)

    async def profile(self, action, slug, name, new_name=None):
        """Create, rename, clone or delete a profile, then return the status snapshot."""
        operations = {"create": lambda: self.library.create_profile(slug, name),
                      "rename": lambda: self.library.rename_profile(slug, name, new_name),
                      "clone": lambda: self.library.clone_profile(slug, name, new_name),
                      "delete": lambda: self.library.delete_profile(slug, name)}
        if action not in operations:
            raise ValueError("Unknown profile action.")
        await asyncio.to_thread(operations[action])
        return await self.status()

    async def mods(self, slug, profile):
        """Locked packages with version, source, enabled and dependency information."""
        return await asyncio.to_thread(self.library.mods, slug, profile)

    async def preview(self, slug, profile, ident, source=None, version=None):
        """Resolve an install without writing anything, for the confirmation sheet."""
        return await asyncio.to_thread(self.library.preview, slug, profile, ident, source, version)

    async def add(self, slug, profile, ident, source=None, version=None):
        return await asyncio.to_thread(self.library.add, slug, profile, ident, source, version)

    async def remove(self, slug, profile, ident, remove_configs=False):
        return await asyncio.to_thread(self.library.remove, slug, profile, ident, remove_configs)

    async def toggle(self, slug, profile, ident, enabled):
        return await asyncio.to_thread(self.library.toggle, slug, profile, ident, enabled)

    async def upgrade(self, slug, profile, ids=None):
        return await asyncio.to_thread(self.library.upgrade, slug, profile, ids)

    async def repair(self, slug, profile):
        return await asyncio.to_thread(self.library.sync, slug, profile)

    async def updates(self, slug, profile, force=False):
        """Mods that Update would change. Reads the store index; writes nothing."""
        return await asyncio.to_thread(self.library.check_updates, slug, profile, force)

    async def changelog(self, slug, source, ident, version):
        """Markdown changelog of one release; "" when the author published none."""
        return await asyncio.to_thread(self.library.catalogue.changelog, slug, source, ident, version)

    async def check_all(self):
        """Check every profile for updates now; the counts appear in status."""
        return await asyncio.to_thread(self.library.updater.check_all)

    async def job(self, ident):
        return self.library.jobs.get(ident)

    async def jobs(self):
        return self.library.jobs.list()

    async def cancel(self, ident):
        self.library.jobs.cancel(ident)
        return self.library.jobs.get(ident)

    async def clean(self):
        """Delete downloaded packages that no profile uses."""
        return await asyncio.to_thread(self.library.clean)

    async def import_profile(self, slug, source, name=None):
        """Import a Thunderstore profile code or .r2z file as a new profile (runs as a job)."""
        return await asyncio.to_thread(self.library.import_profile, slug, source, name)

    async def import_gale(self, slug, gale_profile, name=None):
        """Copy a Gale profile's mods and configs into a new Alternator profile (runs as a job)."""
        return await asyncio.to_thread(self.library.import_gale, slug, gale_profile, name)

    async def export_profile(self, slug, profile, folder=None):
        """Write <profile>.r2z (Downloads by default). Returns the path and any Hexium mods left out."""
        return await asyncio.to_thread(self.library.export_profile, slug, profile, folder)

    async def share_profile(self, slug, profile):
        """Upload the profile to Thunderstore and return a profile code."""
        return await asyncio.to_thread(self.library.share_profile, slug, profile)
