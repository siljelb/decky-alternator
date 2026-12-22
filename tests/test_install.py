import io
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from engine.core import PackageRef, Version, VersionReq  # noqa: E402
from engine.install import GlobRule, RouteRule, Ruleset, extract, install, uninstall  # noqa: E402

PKG = PackageRef("Author-Name", Version(1))


class VersionTests(unittest.TestCase):
    def test_ordering_follows_semver(self):
        ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-beta", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.10.0"]
        self.assertEqual(sorted(ordered[::-1], key=Version.parse), ordered)

    def test_requirements(self):
        cases = {
            "*": ("0.0.1", "9.9.9"),
            "^1.2": ("1.2.0", "1.9.0"),
            "^0.2.3": ("0.2.3", "0.2.9"),
            "=1.0.0": ("1.0.0",),
            ">=1, <2": ("1.0.0", "1.99.0"),
        }
        rejects = {"^1.2": ("2.0.0", "1.1.9"), "^0.2.3": ("0.3.0",), "=1.0.0": ("1.0.1",), ">=1, <2": ("2.0.0",)}
        for text, versions in cases.items():
            req = VersionReq.parse(text)
            for version in versions:
                self.assertTrue(req.matches(Version.parse(version)), (text, version))
            for version in rejects.get(text, ()):
                self.assertFalse(req.matches(Version.parse(version)), (text, version))

    def test_prerelease_only_when_allowed_or_named(self):
        beta = Version.parse("2.0.0-beta")
        self.assertFalse(VersionReq.parse("*").matches(beta))
        self.assertTrue(VersionReq.parse("*").matches(beta, allow_prerelease=True))
        self.assertTrue(VersionReq.parse("=2.0.0-beta").matches(beta))

    def test_package_ref_formats(self):
        self.assertEqual(PackageRef.parse("Owner-Mod_Name-1.2.3"), PackageRef("Owner-Mod_Name", Version(1, 2, 3)))
        self.assertEqual(str(PackageRef.parse("Owner-Mod@1.0.0-rc.1")), "Owner-Mod@1.0.0-rc.1")


class RouteRuleTests(unittest.TestCase):
    # Tables ported from loadsmith-install rule/route.rs.
    def check(self, rule, table):
        for path, expected in table:
            self.assertEqual(rule.map_file(path, PKG), expected, path)

    def test_name_is_last_target_segment(self):
        self.assertEqual(RouteRule("BepInEx/plugins").name, "plugins")
        self.assertEqual(RouteRule("MelonLoader").name, "MelonLoader")

    def test_matches(self):
        rule = RouteRule("BepInEx/plugins")
        for path in ("BepInEx/plugins/a.dll", "plugins/a.dll", "Plugins/a.dll", "Nested/BepInEx/plugins/a.dll"):
            self.assertTrue(rule.matches(path), path)
        for path in ("BepInEx/core/a.dll", "a.dll"):
            self.assertFalse(rule.matches(path), path)
        monomod = RouteRule("monomod", extensions=("mm.dll",))
        self.assertTrue(monomod.matches("x.mm.dll"))
        for path in ("x.dll", "x.mm", "x.mm.mm.dll"):
            self.assertFalse(monomod.matches(path), path)
        dll = RouteRule("plugins", extensions=("dll",))
        self.assertTrue(dll.matches("x.dll"))
        self.assertFalse(dll.matches("x.mm.dll"))

    def test_map_file_subdir_flatten(self):
        self.check(RouteRule("BepInEx/plugins", extensions=("plugin",)), [
            ("MyPlugin.dll", "BepInEx/plugins/Author-Name/MyPlugin.dll"),
            ("plugins/MyPlugin.dll", "BepInEx/plugins/Author-Name/MyPlugin.dll"),
            ("BepInEx/Plugins/MyPlugin.dll", "BepInEx/plugins/Author-Name/MyPlugin.dll"),
            ("Nested/plugins/MyPlugin.dll", "BepInEx/plugins/Author-Name/MyPlugin.dll"),
            ("Nested/MyPlugin.dll", "BepInEx/plugins/Author-Name/MyPlugin.dll"),
            ("Before/plugins/After/MyPlugin.plugin", "BepInEx/plugins/Author-Name/After/MyPlugin.plugin"),
        ])

    def test_map_file_no_subdir_flatten(self):
        self.check(RouteRule("BepInEx/plugins", subdir=False), [
            ("MyPlugin.dll", "BepInEx/plugins/MyPlugin.dll"),
            ("BepInEx/plugins/MyPlugin.dll", "BepInEx/plugins/MyPlugin.dll"),
            ("BepInEx/plugins/Nested/MyPlugin.plugin", "BepInEx/plugins/Nested/MyPlugin.plugin"),
        ])

    def test_map_file_no_subdir_no_flatten(self):
        self.check(RouteRule("BepInEx/plugins", subdir=False, flatten=False), [
            ("MyPlugin.dll", "BepInEx/plugins/MyPlugin.dll"),
            ("other/MyPlugin.dll", "BepInEx/plugins/other/MyPlugin.dll"),
            ("BepInEx/plugins/MyPlugin.dll", "BepInEx/plugins/BepInEx/MyPlugin.dll"),
            ("plugins/Nested/MyPlugin.plugin", "BepInEx/plugins/Nested/MyPlugin.plugin"),
        ])

    def test_map_empty_path_falls_back_to_package_folder(self):
        self.assertEqual(RouteRule("BepInEx/plugins", flatten=False).map_file("", PKG), "BepInEx/plugins/Author-Name")


class GlobRuleTests(unittest.TestCase):
    def test_star_crosses_directories(self):
        rule = GlobRule("*.rs", "target")
        self.assertTrue(rule.matches("main.rs"))
        self.assertTrue(rule.matches("src/main.rs"))
        self.assertFalse(rule.matches("src/main.txt"))
        self.assertEqual(rule.map_file("src/main.rs", PKG), "target/src/main.rs")

    def test_strip_levels_and_current_dirs(self):
        rule = GlobRule("UE4SS/Mods/*", "shimloader/mod", strip_levels=2)
        self.assertIsNone(rule.map_file("UE4SS/file.dll", PKG))
        self.assertEqual(rule.map_file("UE4SS/Mods/nested/file.dll", PKG), "shimloader/mod/nested/file.dll")
        top = GlobRule("*", "target", strip_levels=1)
        self.assertIsNone(top.map_file("./././file.dll", PKG))
        self.assertEqual(top.map_file("./nested/./file.dll", PKG), "target/file.dll")

    def test_braces(self):
        rule = GlobRule("*/*.{ini,cfg}", ".")
        self.assertTrue(rule.matches("BepInExPack/doorstop_config.ini"))
        self.assertFalse(rule.matches("BepInExPack/winhttp.dll"))


def bepinex_rules():
    return Ruleset([
        RouteRule("BepInEx/plugins"),
        RouteRule("BepInEx/monomod", extensions=("mm.dll",)),
        RouteRule("BepInEx/patchers"),
        RouteRule("BepInEx/core"),
        RouteRule("BepInEx/config", subdir=False, mutable=True),
    ], default=0)


class RulesetTests(unittest.TestCase):
    def test_bepinex_example(self):
        rules = bepinex_rules()
        pkg = PackageRef("Author-Mod", Version(1))
        self.assertEqual(rules.map_file("plugins/MyPlugin.dll", pkg), "BepInEx/plugins/Author-Mod/MyPlugin.dll")
        self.assertEqual(rules.map_file("mymonomod.mm.dll", pkg), "BepInEx/monomod/Author-Mod/mymonomod.mm.dll")
        self.assertEqual(rules.map_file("config/MyPlugin.cfg", pkg), "BepInEx/config/MyPlugin.cfg")
        self.assertEqual(rules.map_file("README.md", pkg), "BepInEx/plugins/Author-Mod/README.md")

    def test_path_beats_extension(self):
        rules = Ruleset([RouteRule("Mods", extensions=("dll",)), RouteRule("Plugins")])
        self.assertEqual(rules.map_file("Plugins/Plugin.dll", PackageRef("t-t", Version(1))), "Plugins/t-t/Plugin.dll")

    def test_exclusions(self):
        rules = Ruleset([RouteRule("BepInEx/plugins")], default=0, exclude=("icon.png", "*.md"))
        self.assertIsNone(rules.map_file("icon.png", PKG))
        self.assertIsNone(rules.map_file("docs/README.md", PKG))
        self.assertIsNotNone(rules.map_file("Mod.dll", PKG))


def write_zip(path: Path, entries: dict[str, bytes], symlink: str | None = None):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            bundle.writestr(info, "/etc/passwd")


class FileOperationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_extract_normalises_backslashes(self):
        archive = self.root / "a.zip"
        write_zip(archive, {"plugins\\Mod.dll": b"x", "manifest.json": b"{}"})
        files = extract(archive, self.root / "out")
        self.assertEqual(sorted(files), ["manifest.json", "plugins/Mod.dll"])
        self.assertTrue((self.root / "out/plugins/Mod.dll").is_file())

    def test_extract_rejects_unsafe_archives(self):
        for name, entries, link in (
            ("slip", {"../evil.dll": b"x"}, None),
            ("abs", {"/evil.dll": b"x"}, None),
            ("drive", {"C:\\evil.dll": b"x"}, None),
            ("link", {}, "plugins/link"),
        ):
            archive = self.root / f"{name}.zip"
            write_zip(archive, entries, link)
            with self.assertRaises(ValueError, msg=name):
                extract(archive, self.root / name)
        self.assertFalse((self.root / "evil.dll").exists())

    def test_extract_rejects_oversized_archives(self):
        from engine import install as module

        archive = self.root / "big.zip"
        write_zip(archive, {"a.bin": b"0" * 2048})
        limit = module.MAX_ARCHIVE_BYTES
        module.MAX_ARCHIVE_BYTES = 1024
        try:
            with self.assertRaises(ValueError):
                extract(archive, self.root / "big")
        finally:
            module.MAX_ARCHIVE_BYTES = limit

    def test_install_links_immutable_copies_mutable_and_keeps_configs(self):
        source = self.root / "store"
        (source / "plugins").mkdir(parents=True)
        (source / "config").mkdir()
        (source / "plugins/Mod.dll").write_bytes(b"dll")
        (source / "config/Mod.cfg").write_text("default")
        profile = self.root / "profile"
        existing = profile / "BepInEx/config/Mod.cfg"
        existing.parent.mkdir(parents=True)
        existing.write_text("user edit")

        files, overwritten = install(PKG, bepinex_rules(), source, profile)

        self.assertEqual(overwritten, [])
        # The existing config is adopted (tracked, mutable) but not overwritten.
        self.assertEqual([(f.path, f.link, f.mutable) for f in files],
                         [("BepInEx/config/Mod.cfg", False, True), ("BepInEx/plugins/Author-Name/Mod.dll", True, False)])
        self.assertEqual(os.stat(source / "plugins/Mod.dll").st_nlink, 2)
        self.assertEqual(existing.read_text(), "user edit")

        kept = uninstall(files, profile, keep=lambda f: not f.link)
        self.assertEqual([f.path for f in kept], ["BepInEx/config/Mod.cfg"])
        self.assertFalse((profile / "BepInEx/plugins").exists())
        self.assertTrue(existing.exists())

    def test_install_rejects_mapping_outside_profile(self):
        source = self.root / "store"
        source.mkdir()
        (source / "x.dll").write_bytes(b"x")
        with self.assertRaises(ValueError):
            install(PKG, Ruleset([GlobRule("*", "../escape")], default=0), source, self.root / "profile")


if __name__ == "__main__":
    unittest.main()
