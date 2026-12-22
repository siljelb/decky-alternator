"""Exercise the plugin with a temporary Steam library. Never launch real games or touch real profiles."""
import json
import logging
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

quiet = logging.getLogger("alternator-tests")
quiet.propagate = False
quiet.addHandler(logging.NullHandler())
logging.getLogger("alternator").addHandler(logging.NullHandler())
sys.modules["decky"] = SimpleNamespace(logger=quiet)
from main import Plugin  # noqa: E402
import catalogue  # noqa: E402
import library  # noqa: E402
import updater  # noqa: E402
import selfupdate  # noqa: E402
from engine.schema import Schema  # noqa: E402
from test_profile import ARCHIVES, ROWS  # noqa: E402
from test_engine import registries  # noqa: E402
from test_r2z import archive  # noqa: E402


class Backend(unittest.IsolatedAsyncioTestCase):
    """Each case gets a profile with spaces and a game on a second Steam library."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        env = {"PATH": "/usr/bin", "XDG_DATA_HOME": str(self.home / "data")}
        with patch.object(library, "session_env", return_value=env):
            self.lib = library.Library(self.home, self.home / "prefs", self.home / "runtime")
        self.lib.schema_memo = (float("inf"), Schema())
        self.plugin = Plugin()
        self.plugin.library = self.lib
        self.plugin.selfupdate = selfupdate.SelfUpdate("0.5.0", fetch=lambda url: [])
        steamapps = self.lib.steam / "steamapps"
        steamapps.mkdir(parents=True)
        external = self.home / "External Drive"
        (external / "steamapps/common/Valheim").mkdir(parents=True)
        (external / "steamapps/common/Valheim/valheim.x86_64").touch()
        (steamapps / "libraryfolders.vdf").write_text(f'"path" "{external}"')
        (external / "steamapps/appmanifest_892970.acf").write_text('"installdir" "Valheim"')
        self.game = external / "steamapps/common/Valheim"
        self.lib.engine.create("valheim", "Local co-op")
        self.lib.engine.create("valheim", "Another")

    def test_discovery(self):
        self.assertEqual(self.lib.data, self.home / "data/alternator")
        self.assertEqual(self.lib.settings, self.home / "prefs/alternator.json")
        manifest = self.lib.engine.profile_dir("valheim", "Local co-op") / "alternator.json"
        self.assertTrue(manifest.is_file())
        game = self.lib.game("valheim")
        self.assertTrue(game["installed"])
        self.assertFalse(game["proton"])
        self.assertTrue(game["nativeLoader"])
        self.assertEqual(game["profiles"], ["Another", "Local co-op"])
        self.assertEqual(game["stores"], ["Thunderstore", "Hexium"])
        gale = self.home / "data/com.kesomannen.gale/valheim/profiles/Old"
        gale.mkdir(parents=True)
        self.assertEqual(self.lib.game("valheim")["galeProfiles"], ["Old"])

    def test_profile_shortcuts_preserve_game_pins_and_order(self):
        """Legacy favourites are game slugs and must never become profile names."""
        self.lib.configure("favourite", "valheim", "")
        self.lib.configure("profileFavourite", "valheim", "Local co-op")
        self.lib.configure("profileFavourite", "valheim", "Another")
        saved = json.loads(self.lib.settings.read_text())
        self.assertEqual(saved["favourites"], ["valheim"])
        self.assertEqual(saved["profileFavourites"], {"valheim": ["Local co-op", "Another"]})
        self.lib.configure("profileFavourite", "valheim", "Another")
        self.assertEqual(self.lib.prefs["profileFavourites"]["valheim"], ["Local co-op"])
        with self.assertRaisesRegex(ValueError, "Profile missing"):
            self.lib.configure("profileFavourite", "valheim", "Gone")

    async def test_profile_actions_follow_preferences(self):
        self.lib.configure("select", "valheim", "Local co-op")
        self.lib.configure("profileFavourite", "valheim", "Local co-op")
        status = await self.plugin.profile("rename", "valheim", "Local co-op", "Co-op")
        self.assertEqual(status["prefs"]["selected"]["valheim"], "Co-op")
        self.assertEqual(status["prefs"]["profileFavourites"]["valheim"], ["Co-op"])
        await self.plugin.profile("clone", "valheim", "Co-op", "Copy")
        status = await self.plugin.profile("delete", "valheim", "Co-op")
        self.assertEqual(status["prefs"]["selected"]["valheim"], "")
        self.assertEqual(status["prefs"]["profileFavourites"]["valheim"], [])
        self.assertEqual(status["games"][0]["profiles"], ["Another", "Copy"])
        status = await self.plugin.profile("create", "valheim", "New one")
        self.assertEqual(status["prefs"]["selected"]["valheim"], "New one")
        for bad in ["", "../other", "a/b", ".hidden"]:
            with self.assertRaises(ValueError):
                await self.plugin.profile("create", "valheim", bad)

    async def test_modded_and_vanilla_launch(self):
        with patch.object(library, "applaunch") as spawn:
            with self.assertRaisesRegex(ValueError, "BepInEx is not installed"):
                await self.plugin.launch("valheim", "Local co-op")
            spawn.assert_not_called()
            core = self.lib.engine.profile_dir("valheim", "Local co-op") / "BepInEx/core"
            core.mkdir(parents=True)
            (core / "BepInEx.Preloader.dll").touch()
            (core.parent.parent / "start_game_bepinex.sh").write_text("#!/bin/sh")
            await self.plugin.launch("valheim", "Local co-op")
            self.assertEqual(spawn.call_args.args[0], 892970)
            self.assertEqual(spawn.call_args.args[1][:2], ["--doorstop-enable", "true"])
            self.assertTrue((self.game / "start_game_bepinex.sh").stat().st_mode & 0o100)
            await self.plugin.launch("valheim", None)
            self.assertEqual(spawn.call_args.args[1], ["--doorstop-enable", "false"])
            with self.assertRaises(ValueError):
                await self.plugin.launch("valheim", "Gone")

    async def test_busy_profile_rejects_changes(self):
        import threading
        gate = threading.Event()
        self.lib.jobs.start("sync", "valheim", "Another", "Waiting", lambda progress, cancel: gate.wait(5))
        with self.assertRaisesRegex(ValueError, "busy"):
            await self.plugin.profile("delete", "valheim", "Another")
        with self.assertRaisesRegex(ValueError, "busy"):
            await self.plugin.repair("valheim", "Another")
        gate.set()

    async def test_import_pins_versions_and_keeps_configs(self):
        def download(url, target, progress, cancel):
            parts = url.strip("/").split("/")
            ident = f"{parts[-3]}-{parts[-2]}"
            with zipfile.ZipFile(target, "w") as bundle:
                for name, data in ARCHIVES[ident].items():
                    bundle.writestr(name, data)
            return 10
        regs = registries(ROWS)
        self.lib.engine.registries = self.lib.registries = lambda slug, sources, force=False: regs
        self.lib.engine.download = download
        export = self.home / "pack.r2z"
        manifest = """profileName: Local co-op
community: valheim
mods:
- name: denikson-BepInExPack_Valheim
  version: {major: 5, minor: 4, patch: 2333}
  enabled: true
- name: A-Mod
  version: {major: 1, minor: 0, patch: 0}
  enabled: false
- name: B-Lib
  version: {major: 1, minor: 0, patch: 0}
  enabled: true
- name: Gone-Mod
  version: {major: 1, minor: 0, patch: 0}
  enabled: true
"""
        with zipfile.ZipFile(export, "w") as bundle:
            bundle.writestr("export.r2x", manifest)
            bundle.writestr("config/A.cfg", "mine")
        job = await self.plugin.import_profile("valheim", str(export))
        self.lib.jobs.wait(job["id"])
        result = self.lib.jobs.get(job["id"])
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(result["result"], {"profile": "Local co-op (2)", "mods": 2, "missing": ["Gone-Mod@1.0.0"]})
        mods = {m["id"]: m for m in self.lib.mods("valheim", "Local co-op (2)")}
        self.assertEqual((mods["A-Mod"]["version"], mods["A-Mod"]["explicit"], mods["A-Mod"]["enabled"]), ("1.0.0", True, False))
        self.assertFalse(mods["B-Lib"]["explicit"])
        path = self.lib.engine.profile_dir("valheim", "Local co-op (2)")
        self.assertEqual((path / "BepInEx/config/A.cfg").read_text(), "mine")
        self.assertEqual(self.lib.prefs["selected"]["valheim"], "Local co-op (2)")
        self.assertEqual([c["id"] for c in self.lib.check_updates("valheim", "Local co-op (2)")], ["A-Mod"])
        with self.assertRaisesRegex(ValueError, "not Valheim"):
            bundle = archive("profileName: x\ncommunity: lethal-company\nmods: []\n")
            with patch.object(library.r2z, "open_archive", return_value=bundle):
                self.lib.import_profile("valheim", str(export))
        shared = await self.plugin.export_profile("valheim", "Local co-op (2)", str(self.home))
        self.assertEqual(shared["skipped"], [])
        self.assertIn("BepInEx/config/A.cfg", zipfile.ZipFile(shared["path"]).namelist())

        plugin = self.home / "data/com.kesomannen.gale/valheim/profiles/Old/BepInEx/plugins/A-Mod"
        plugin.mkdir(parents=True)
        (plugin / "manifest.json").write_text('{"version_number": "1.0.0"}')
        (plugin / "A.dll").write_text("a")
        self.assertEqual(self.lib.game("valheim")["galeProfiles"], ["Old"])
        job = await self.plugin.import_gale("valheim", "Old")
        self.assertEqual(self.lib.jobs.wait(job["id"])["state"], "done")
        self.assertEqual(self.lib.game("valheim")["galeProfiles"], [])
        self.lib.delete_profile("valheim", "Old")
        self.assertEqual(self.lib.game("valheim")["galeProfiles"], ["Old"])

    def test_updater_counts_and_auto_upgrade(self):
        changes = [{"id": "Team-Mod", "current": "1.0.0", "latest": "1.1.0"}]
        with patch.object(self.lib, "check_updates", return_value=changes), \
                patch.object(self.lib, "upgrade") as upgrade:
            self.assertEqual(self.lib.updater.check_all(), {"valheim": {"Another": 1, "Local co-op": 1}})
            upgrade.assert_not_called()
            self.lib.configure("autoUpgrade", "", True)
            self.lib.updater.check_all()
            self.assertEqual(upgrade.call_count, 2)
        # A failed check keeps the last known count instead of hiding the badge.
        def flaky(slug, name, force):
            if name == "Another":
                raise ValueError("offline")
            return []
        with patch.object(self.lib, "check_updates", side_effect=flaky):
            self.lib.updater.check_all()
        self.assertEqual(self.lib.status()["updates"], {"valheim": {"Another": 1, "Local co-op": 0}})
        # A profile change recounts that profile before its job ends.
        diff = SimpleNamespace(added=[], removed=[], changed=[])
        with patch.object(self.lib, "check_updates", return_value=changes * 2), \
                patch.object(self.lib.engine, "apply", return_value=diff):
            job = self.lib.upgrade("valheim", "Another", ["Team-Mod"])
            self.assertEqual(self.lib.jobs.wait(job["id"])["state"], "done")
        self.assertEqual(self.lib.status()["updates"]["valheim"]["Another"], 2)
        # Counts survive a restart.
        restarted = updater.Updater(self.lib, path=self.home / "runtime" / "updates.json")
        self.assertEqual(restarted.snapshot()["updates"], {"valheim": {"Another": 2, "Local co-op": 0}})
        self.assertGreater(restarted.snapshot()["checked"], 0)
        self.assertFalse(restarted.snapshot()["checking"])

    def test_self_update_picks_newest_release(self):
        def release(tag, **extra):
            return {"tag_name": tag, "html_url": f"https://github.com/r/{tag}", "body": "Install\n<!-- changelog -->\n### Fixed\n- X",
                    "assets": [{"name": "Alternator.zip", "browser_download_url": f"https://github.com/d/{tag}/Alternator.zip",
                                "digest": "sha256:abc"}], **extra}
        calls = []
        releases = [release("v0.5.0"), release("v0.6.0-beta.2", prerelease=True), release("v0.6.0-beta.10"),
                    release("v9.0.0", draft=True), {"tag_name": "v8.0.0", "assets": []}, release("not-a-version")]
        check = selfupdate.SelfUpdate("0.5.0", fetch=lambda url: calls.append(url) or releases)
        result = check.check()
        self.assertEqual((result["latest"], result["available"], result["sha256"], result["notes"]),
                         ("0.6.0-beta.10", True, "abc", "### Fixed\n- X"))
        self.assertEqual(result["url"], "https://github.com/d/v0.6.0-beta.10/Alternator.zip")
        check.check()
        self.assertEqual(len(calls), 1)
        releases.append(release("v0.6.0"))
        self.assertEqual(check.check(force=True)["latest"], "0.6.0")
        self.assertFalse(selfupdate.SelfUpdate("0.6.0", fetch=lambda url: releases).check()["available"])
        self.assertLess(selfupdate.version_key("1.0.0-rc.1"), selfupdate.version_key("1.0.0"))

        def offline(url):
            raise OSError("down")
        with self.assertRaisesRegex(ValueError, "GitHub is unavailable"):
            selfupdate.SelfUpdate("0.5.0", fetch=offline).check()

    async def test_toggle_and_remove_validation(self):
        job = await self.plugin.toggle("valheim", "Another", "Team-Mod", False)
        self.assertEqual(self.lib.jobs.wait(job["id"])["state"], "done")
        self.assertEqual(self.lib.engine.open("valheim", "Another").manifest.disabled, ["Team-Mod"])
        with self.assertRaisesRegex(ValueError, "dependency"):
            await self.plugin.remove("valheim", "Another", "Team-Mod")
        with self.assertRaises(ValueError):
            await self.plugin.add("valheim", "Another", "not an id")


class Catalogue(unittest.TestCase):
    """Store fixtures cover cross-source identity, version retention and offline use."""

    def test_combined_listing_with_cache(self):
        def fixture(slug, store):
            for i in range(14):
                yield catalogue.normalize({
                    "full_name": f"team-package{i}", "categories": ["UI"], "versions": [
                        {"version_number": "1.0.0", "description": "Better map", "downloads": i},
                        {"version_number": "0.9.1"}]}, store)
        with tempfile.TemporaryDirectory() as cache:
            api = catalogue.Catalogue(Path(cache))
            with patch.object(catalogue, "store_items", fixture):
                results = api.query({"slug": "valheim", "stores": catalogue.STORES}, {"text": "map"})
                self.assertEqual(results["count"], 14)
                self.assertEqual(len(results["items"]), 12)
                self.assertEqual(len(results["items"][0]["variants"]), 2)
                self.assertEqual(len(api.query({"slug": "valheim", "stores": catalogue.STORES}, {"page": 1})["items"]), 2)
            with patch.object(catalogue, "store_items", side_effect=OSError):
                cold = catalogue.Catalogue(Path(cache))
                result = cold.query({"slug": "valheim", "stores": catalogue.STORES}, {"refresh": True, "source": "Hexium"})
                self.assertEqual(len(result["warnings"]), 2)
                self.assertEqual(result["items"][0]["variants"][0]["source"], "Hexium")
                self.assertEqual(len(result["items"][0]["variants"][0]["releases"]), 2)

    def test_changelog_urls_missing_and_cache(self):
        from urllib.error import HTTPError
        api = catalogue.Catalogue(Path("/nonexistent"))
        replies = {
            "https://thunderstore.io/api/experimental/package/Team/Mod/1.1.0/changelog/":
                b'{"markdown": "## 1.1.0"}',
            "https://valheim.hexium.gg/api/experimental/package/Team/Lib/2.0.0/changelog/": None}

        def fetch(url, limit):
            if replies[url] is None:
                error = HTTPError(url, 404, "Not Found", {}, None)
                error.close()
                raise error
            return replies[url]
        with patch.object(catalogue, "fetch", side_effect=fetch) as get:
            self.assertEqual(api.changelog("valheim", "thunderstore", "Team-Mod", "1.1.0"), "## 1.1.0")
            self.assertEqual(api.changelog("valheim", "thunderstore", "Team-Mod", "1.1.0"), "## 1.1.0")
            self.assertEqual(api.changelog("valheim", "Hexium", "Team-Lib", "2.0.0"), "")
            self.assertEqual(get.call_count, 2)
            for args in [("valheim", "other", "Team-Mod", "1.0.0"), ("valheim", "hexium", "Team-Mod/../x", "1.0.0"),
                         ("valheim", "hexium", "Team-Mod", "1.0.0/../../x"), ("x.evil.com/", "hexium", "Team-Mod", "1.0.0")]:
                with self.assertRaises(ValueError):
                    api.changelog(*args)
            get.side_effect = OSError
            with self.assertRaisesRegex(ValueError, "Thunderstore is unavailable"):
                api.changelog("valheim", "thunderstore", "Team-Other", "1.0.0")

    def test_store_host_boundary(self):
        self.assertTrue(catalogue.trusted("https://cdn.hexium.gg/icon.png"))
        for url in ["https://fakehexium.gg/", "https://thunderstore.io.example.org/",
                    "http://hexium.gg/", "file:///etc/hosts"]:
            self.assertFalse(catalogue.trusted(url))
