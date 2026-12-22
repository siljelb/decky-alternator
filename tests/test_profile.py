import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine import net  # noqa: E402
from engine.manifest import ModSpec  # noqa: E402
from engine.core import VersionReq  # noqa: E402
from engine.profile import Engine, profile_name  # noqa: E402
from engine.schema import Schema  # noqa: E402
from test_engine import row, registries  # noqa: E402

PACK = row("denikson-BepInExPack_Valheim", ("5.4.2333",))
ROWS = [PACK, row("A-Mod", ("1.0.0", "B-Lib-1.0.0"), ("1.1.0", "B-Lib-1.0.0")), row("B-Lib", ("1.0.0",))]
ARCHIVES = {
    "denikson-BepInExPack_Valheim": {"BepInExPack_Valheim/winhttp.dll": b"proxy", "BepInExPack_Valheim/BepInEx/core/BepInEx.Preloader.dll": b"pre",
                                     "README.md": b"readme"},
    "A-Mod": {"AMod.dll": b"a", "config/A.cfg": b"default"},
    "B-Lib": {"BLib.dll": b"b"},
}


class SyncTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rows = list(ROWS)
        self.downloads = []
        self.fail = set()
        self.engine = Engine(self.root, lambda slug, sources, force: registries(self.rows), lambda force: Schema(),
                             download=self.download)
        self.profile = self.engine.create("valheim", "Main")

    def download(self, url, target, progress, cancel):
        parts = urlsplit(url).path.strip("/").split("/")
        ident, version = f"{parts[2]}-{parts[3]}", parts[4]
        self.downloads.append(f"{ident}@{version}")
        if ident in self.fail:
            raise ValueError("broken")
        with zipfile.ZipFile(target, "w") as bundle:
            for name, data in ARCHIVES[ident].items():
                bundle.writestr(name, data + version.encode() if name.endswith(".dll") else data)
        progress(10)
        return 10

    def add(self, *idents, update=False, purge=()):
        manifest = self.profile.manifest
        manifest = type(manifest).from_json(manifest.to_json())
        for ident in idents:
            manifest.add(ident, ModSpec())
        return self.engine.apply(self.profile, manifest, update=update, purge=purge)

    def test_add_installs_loader_and_dependencies(self):
        self.add("denikson-BepInExPack_Valheim", "A-Mod")
        path = self.profile.path
        self.assertTrue((path / "winhttp.dll").is_file())
        self.assertTrue((path / "BepInEx/core/BepInEx.Preloader.dll").is_file())
        self.assertFalse((path / "README.md").exists())
        self.assertTrue((path / "BepInEx/plugins/A-Mod/AMod.dll").is_file())
        self.assertTrue((path / "BepInEx/plugins/B-Lib/BLib.dll").is_file())
        self.assertEqual(sorted(self.profile.state.packages), ["A-Mod", "B-Lib", "denikson-BepInExPack_Valheim"])
        again = self.engine.open("valheim", "Main")
        self.assertEqual(again.state.diff_lockfile(again.lockfile.by_id()).empty(), True)
        self.assertFalse(self.engine.sync(again))

    def test_disable_remove_and_orphans(self):
        self.add("A-Mod")
        manifest = self.profile.manifest
        manifest.set_enabled("A-Mod", False)
        self.engine.apply(self.profile, manifest)
        dll = self.profile.path / "BepInEx/plugins/A-Mod/AMod.dll"
        self.assertFalse(dll.exists())
        self.assertTrue(dll.with_name("AMod.dll.old").exists())
        self.assertTrue((self.profile.path / "BepInEx/plugins/B-Lib/BLib.dll").exists())

        manifest.remove("A-Mod")
        self.engine.apply(self.profile, manifest)
        self.assertEqual(self.profile.state.packages, {})
        self.assertFalse((self.profile.path / "BepInEx/plugins").exists())
        self.assertTrue((self.profile.path / "BepInEx/config/A.cfg").exists())
        self.assertEqual(len(self.engine.clean()), 2)

    def test_purge_removes_configs(self):
        self.add("A-Mod")
        manifest = self.profile.manifest
        manifest.remove("A-Mod")
        self.engine.apply(self.profile, manifest, purge={"a-mod"})
        self.assertFalse((self.profile.path / "BepInEx/config/A.cfg").exists())

    def test_check_and_upgrade_keep_user_configs(self):
        self.rows[1] = row("A-Mod", ("1.0.0", "B-Lib-1.0.0"))
        self.add("A-Mod")
        cfg = self.profile.path / "BepInEx/config/A.cfg"
        cfg.write_text("mine")
        self.rows = list(ROWS)
        self.assertEqual(self.engine.check_for_updates(self.profile)[0]["latest"], "1.1.0")
        self.engine.apply(self.profile, self.profile.manifest, update=True)
        self.assertEqual((self.profile.path / "BepInEx/plugins/A-Mod/AMod.dll").read_bytes(), b"a1.1.0")
        self.assertEqual(cfg.read_text(), "mine")
        self.assertIn(("BepInEx/config/A.cfg", True), [(f.path, f.mutable) for f in self.profile.state.get("A-Mod").files])
        self.assertEqual(self.engine.check_for_updates(self.profile), [])

    def test_failed_resolution_writes_nothing_and_failed_download_resumes(self):
        with self.assertRaises(ValueError):
            self.add("Missing-Mod")
        self.assertEqual(self.engine.open("valheim", "Main").manifest.mods, {})

        self.fail = {"B-Lib"}
        with self.assertRaises(RuntimeError):
            self.add("A-Mod")
        self.fail = set()
        profile = self.engine.open("valheim", "Main")
        self.assertIn("A-Mod", profile.manifest.mods)
        self.assertTrue(self.engine.sync(profile))
        self.assertEqual(sorted(profile.state.packages), ["A-Mod", "B-Lib"])

    def test_cancel_stops_before_installing(self):
        cancel = threading.Event()
        cancel.set()
        manifest = self.profile.manifest
        manifest.add("B-Lib", ModSpec(VersionReq.parse("*")))
        with self.assertRaises(net.Cancelled):
            self.engine.apply(self.profile, manifest, cancel=cancel)
        self.assertEqual(self.profile.state.packages, {})

    def test_launch_args_prepare_game_folder(self):
        self.add("denikson-BepInExPack_Valheim")
        game = self.root / "game"
        game.mkdir()
        self.assertEqual(self.engine.launch_args("valheim", 892970, game, False, None), [])
        args = self.engine.launch_args("valheim", 892970, game, False, self.profile)
        self.assertEqual(args[:3], ["--doorstop-enable", "true", "--doorstop-target"])
        self.assertTrue((game / "winhttp.dll").is_file())
        self.assertEqual(self.engine.launch_args("valheim", 892970, game, False, None), ["--doorstop-enable", "false"])
        with self.assertRaises(ValueError):
            self.engine.launch_args("valheim", 892970, game, True, self.profile, game / "missing.reg")
        reg = game / "user.reg"
        reg.write_text("WINE REGISTRY Version 2\n")
        self.assertTrue(self.engine.launch_args("valheim", 892970, game, True, self.profile, reg)[3].startswith("Z:/"))
        self.assertIn('"winhttp"="native,builtin"', reg.read_text())

    def test_profile_operations(self):
        self.add("A-Mod")
        self.engine.clone("valheim", "Main", "Copy")
        self.engine.rename("valheim", "Copy", "Second")
        self.assertEqual(self.engine.profiles("valheim"), ["Main", "Second"])
        second = self.engine.open("valheim", "Second")
        self.assertTrue((second.path / "BepInEx/plugins/A-Mod/AMod.dll").is_file())
        self.engine.delete("valheim", "Main")
        self.assertEqual(self.engine.profiles("valheim"), ["Second"])
        self.assertEqual(self.engine.clean(), [])
        for bad in ("", "..", ".hidden", "a/b"):
            with self.assertRaises(ValueError):
                profile_name(bad)


if __name__ == "__main__":
    unittest.main()
