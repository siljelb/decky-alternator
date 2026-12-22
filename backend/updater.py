"""Background update checks, modelled on tempest's `auto_fetch`, plus optional automatic upgrades."""
import logging
import threading
import time

from engine.steam import running_executables
from engine.util import read_json, write_json

log = logging.getLogger("alternator")
INTERVAL = 6 * 3600


class Updater:
    """Checks every profile for updates periodically and records the counts for the UI.

    With the `autoUpgrade` preference on, profiles with updates are upgraded too, but never while
    their game is running or while another task uses the profile."""

    def __init__(self, library, interval=INTERVAL, path=None):
        """Counts saved at `path` show at once after a restart, until the first check replaces them."""
        self.library = library
        self.interval = interval
        self.path = path
        self.updates, self.checked = {}, 0.0
        self.checking = False
        if path:
            try:
                saved = read_json(path, {}) or {}
                self.updates = {slug: {name: int(count) for name, count in names.items()}
                                for slug, names in saved.get("updates", {}).items()}
                self.checked = float(saved.get("checked", 0))
            except (ValueError, TypeError, AttributeError) as error:
                log.warning("Ignoring saved update counts: %s", error)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.loop, name="alternator-updater", daemon=True)
            self.thread.start()

    def loop(self):
        """Checks at once, then every `interval`. Offline stores fall back to the cached index."""
        while True:
            if self.library.prefs.get("autoUpdate", True):
                self.check_all()
            if self.stop.wait(self.interval):
                return

    def check_all(self, force=True):
        """Refreshes indexes once per game, then compares every profile. Returns the update counts."""
        with self.lock:
            self.checking = True
            previous = self.updates
        try:
            return self.check_games(previous, force)
        finally:
            with self.lock:
                self.checking = False

    def check_games(self, previous, force):
        library = self.library
        results, outdated = {}, []
        for game in library.games().values():
            slug = game["slug"]
            fresh = force
            for name in game["profiles"]:
                try:
                    changes = library.check_updates(slug, name, fresh)
                    fresh = False
                except Exception as error:  # noqa: BLE001 - offline or a broken profile
                    log.warning("Update check failed for %s/%s: %s", slug, name, error)
                    if name in previous.get(slug, {}):
                        results.setdefault(slug, {})[name] = previous[slug][name]
                    continue
                results.setdefault(slug, {})[name] = len(changes)
                if changes and library.prefs.get("autoUpgrade"):
                    outdated.append((game, name))
        with self.lock:
            self.updates = results
            self.checked = time.time()
        self.save()
        # After storing the counts, so an upgrade's own recount isn't overwritten.
        for game, name in outdated:
            self.upgrade(game, name)
        return results

    def upgrade(self, game, name):
        exe_names = self.library.schema().exe_names(game["slug"], game["appid"])
        if exe_names and running_executables(exe_names):
            return
        if self.library.jobs.busy(game["slug"], name):
            return
        try:
            self.library.upgrade(game["slug"], name)
        except ValueError as error:
            log.warning("Automatic update of %s/%s failed: %s", game["slug"], name, error)

    def recount(self, slug, name):
        """Recounts one profile after it changes, against the cached index. Never raises."""
        try:
            count = len(self.library.check_updates(slug, name, False))
        except Exception as error:  # noqa: BLE001 - a broken or deleted profile has no count
            log.debug("Recount failed for %s/%s: %s", slug, name, error)
            count = None
        with self.lock:
            names = self.updates.setdefault(slug, {})
            if count is None:
                names.pop(name, None)
            else:
                names[name] = count
        self.save()

    def save(self):
        if not self.path:
            return
        with self.lock:
            data = dict(updates=self.updates, checked=self.checked)
            try:
                write_json(self.path, data)
            except OSError as error:
                log.warning("Could not save update counts: %s", error)

    def snapshot(self):
        with self.lock:
            return dict(updates={slug: dict(names) for slug, names in self.updates.items()},
                        checked=self.checked, checking=self.checking)
