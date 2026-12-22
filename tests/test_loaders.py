import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from engine.core import PackageRef, Version  # noqa: E402
from engine.loaders import BepInEx, LaunchContext  # noqa: E402
from engine.schema import Schema, compact, convert_ruleset  # noqa: E402

PKG = PackageRef("Author-Name", Version(1))
VALHEIM_RULES = [
    {"route": "BepInEx/plugins", "defaultFileExtensions": [".dll"], "trackingMethod": "subdir", "isDefaultLocation": True},
    {"route": "BepInEx/core", "trackingMethod": "subdir"},
    {"route": "BepInEx/monomod", "defaultFileExtensions": [".mm.dll"], "trackingMethod": "subdir"},
    {"route": "BepInEx/config", "trackingMethod": "none"},
]


class BepInExTests(unittest.TestCase):
    def test_package_and_loader_mapping(self):
        loader = BepInEx()
        rules = loader.package_rules
        self.assertEqual(rules.map_file("nested/file.txt", PKG), "BepInEx/plugins/Author-Name/file.txt")
        self.assertEqual(rules.map_file("monomod/nested/patch.dll", PKG), "BepInEx/monomod/Author-Name/nested/patch.dll")
        self.assertEqual(rules.map_file("config/settings.json", PKG), "BepInEx/config/settings.json")
        self.assertEqual(loader.loader_rules.map_file("BepInExPack/doorstop_config.ini", PKG), "doorstop_config.ini")
        self.assertIsNone(loader.loader_rules.map_file("README.md", PKG))
        self.assertEqual(loader.package_dir(PKG), "BepInEx/plugins/Author-Name")

    def test_launch_args_follow_doorstop_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            core = profile / "BepInEx/core"
            core.mkdir(parents=True)
            (core / "BepInEx.Preloader.dll").write_text("x")
            ctx = LaunchContext(profile, profile / "game", proton=True)
            self.assertEqual(BepInEx().launch_args(ctx), ["--doorstop-enable", "true", "--doorstop-target", f"Z:{core}/BepInEx.Preloader.dll"])
            (profile / ".doorstop_version").write_text("4.3.0")
            self.assertEqual(BepInEx().launch_args(ctx)[:3], ["--doorstop-enabled", "true", "--doorstop-target-assembly"])
            self.assertEqual(BepInEx().launch_args(ctx, vanilla=True), ["--doorstop-enabled", "false"])
            (profile / ".doorstop_version").write_text("9")
            with self.assertRaises(ValueError):
                BepInEx().launch_args(ctx)

    def test_prepare_launch_copies_root_and_doorstop_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile, game = Path(tmp, "profile"), Path(tmp, "game")
            for name in ("winhttp.dll", "doorstop_config.ini", "doorstop_libs/lib.so", "BepInEx/plugins/a.dll",
                         "alternator.json", ".alternator/state.json"):
                (profile / name).parent.mkdir(parents=True, exist_ok=True)
                (profile / name).write_text(name)
            ctx = LaunchContext(profile, game)
            self.assertEqual(sorted(BepInEx().prepare_launch(ctx)), ["doorstop_config.ini", "doorstop_libs/lib.so", "winhttp.dll"])
            self.assertEqual(BepInEx().prepare_launch(ctx), [])


class SchemaTests(unittest.TestCase):
    def test_converts_r2modman_rules(self):
        rules = convert_ruleset({"installRules": VALHEIM_RULES, "relativeFileExclusions": ["*.md"]})
        self.assertEqual(rules.map_file("Mod.dll", PKG), "BepInEx/plugins/Author-Name/Mod.dll")
        self.assertEqual(rules.map_file("patch.mm.dll", PKG), "BepInEx/monomod/Author-Name/patch.mm.dll")
        self.assertEqual(rules.map_file("config/a.cfg", PKG), "BepInEx/config/a.cfg")
        self.assertTrue(rules.excluded("README.md"))
        self.assertTrue(rules.rules[3].mutable)

    def test_sub_routes_shift_the_default_index(self):
        rules = convert_ruleset({"installRules": [
            {"route": "Mods", "trackingMethod": "subdir", "subRoutes": [{"route": "Sub", "trackingMethod": "state"}]},
            {"route": "Plugins", "trackingMethod": "subdir", "isDefaultLocation": True},
        ]})
        self.assertEqual(rules.default, 2)
        self.assertEqual(rules.rules[1].target, "Mods/Sub")

    def test_picks_config_by_appid_and_rejects_other_loaders(self):
        server = {"packageLoader": "bepinex", "distributions": [{"platform": "steam", "identifier": "2"}],
                  "installRules": [{"route": "Server", "trackingMethod": "subdir", "isDefaultLocation": True}]}
        client = {"packageLoader": "bepinex", "distributions": [{"platform": "steam", "identifier": "1"}],
                  "installRules": VALHEIM_RULES}
        schema = Schema(compact({"games": {"g": {"r2modman": [client, server]}, "m": {"r2modman": [{"packageLoader": "melonloader"}]}},
                                 "modloaderPackages": [{"packageId": "denikson-BepInExPack_Valheim"}]}))
        self.assertEqual(schema.loader("g", 2).package_dir(PKG), "Server/Author-Name")
        self.assertEqual(schema.loader("g", 1).package_dir(PKG), "BepInEx/plugins/Author-Name")
        self.assertEqual(schema.loader("hexium-only").package_dir(PKG), "BepInEx/plugins/Author-Name")
        with self.assertRaises(ValueError):
            schema.loader("m")
        self.assertTrue(schema.is_mod_loader("Denikson-BepInExPack_Valheim"))

    def test_load_falls_back_to_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = b'{"games": {"g": {"r2modman": [{"packageLoader": "bepinex"}]}}}'
            self.assertIn("g", Schema.load(Path(tmp), lambda url, limit: good).games)

            def offline(url, limit):
                raise OSError("offline")
            self.assertIn("g", Schema.load(Path(tmp), offline, force=True).games)
            self.assertEqual(Schema.load(Path(tmp, "empty"), offline).games, {})


if __name__ == "__main__":
    unittest.main()
