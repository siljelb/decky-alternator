import io
import sys
import unittest
import zipfile
from pathlib import Path
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from engine import r2z  # noqa: E402
from engine.core import PackageRef  # noqa: E402

R2MODMAN = """profileName: My Pack
mods:
  - name: denikson-BepInExPack_Valheim
    version:
      major: 5
      minor: 4
      patch: 2202
    enabled: true
  - name: A-Mod
    version:
      major: 1
      minor: 0
      patch: 0
    enabled: false
"""

# serde_yaml (Gale) writes sequence items at the parent's indentation.
GALE = """profileName: 'It''s ours'
community: valheim
mods:
- name: A-Mod
  version:
    major: 1
    minor: 2
    patch: 3
  enabled: true
"""


def archive(manifest, files=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("export.r2x", manifest)
        for name, data in (files or {}).items():
            bundle.writestr(name, data)
    return zipfile.ZipFile(io.BytesIO(buffer.getvalue()))


class R2zTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_reads_r2modman_and_gale_manifests(self):
        first = r2z.read_manifest(archive(R2MODMAN))
        self.assertEqual((first.name, first.community), ("My Pack", None))
        self.assertEqual([(str(m.package), m.enabled) for m in first.mods],
                         [("denikson-BepInExPack_Valheim@5.4.2202", True), ("A-Mod@1.0.0", False)])
        second = r2z.read_manifest(archive(GALE))
        self.assertEqual((second.name, second.community, str(second.mods[0].package)), ("It's ours", "valheim", "A-Mod@1.2.3"))
        with self.assertRaisesRegex(ValueError, "export.r2x is missing"):
            r2z.read_manifest(r2z.open_archive(b"PK\x05\x06" + bytes(18)))

    def test_export_round_trip_keeps_configs_only(self):
        profile = self.root / "profile"
        for name, data in {"BepInEx/config/A.cfg": "a", "BepInEx/plugins/A-Mod/AMod.dll": "dll",
                           "BepInEx/plugins/A-Mod/manifest.json": "{}", "BepInEx/plugins/A-Mod/settings.json": "s",
                           "alternator.json": "{}", "doorstop_config.ini": "d"}.items():
            (profile / name).parent.mkdir(parents=True, exist_ok=True)
            (profile / name).write_text(data)
        data = r2z.export_r2z(profile, "Main", "valheim", [r2z.ImportedMod(PackageRef("A-Mod", r2z.Version(1, 0, 0)), False)])
        bundle = r2z.open_archive(data)
        self.assertEqual(sorted(bundle.namelist()), ["BepInEx/config/A.cfg", "BepInEx/plugins/A-Mod/settings.json",
                                                      "doorstop_config.ini", "export.r2x"])
        imported = r2z.read_manifest(bundle)
        self.assertEqual((imported.name, imported.community, imported.mods[0].enabled), ("Main", "valheim", False))

    def test_import_configs_skips_executables_and_never_writes_through_links(self):
        target = self.root / "target"
        store = self.root / "store.cfg"
        store.write_text("store")
        (target / "BepInEx/config").mkdir(parents=True)
        (target / "BepInEx/config/A.cfg").hardlink_to(store)
        bundle = archive(GALE, {"config/A.cfg": "mine", "BepInEx/plugins/Evil.dll": "x", "run.sh": "x",
                                "../escape.cfg": "x", "same.txt": "same"})
        (target / "same.txt").write_text("same")
        self.assertEqual(r2z.import_configs(bundle, target), ["BepInEx/config/A.cfg"])
        self.assertEqual((target / "BepInEx/config/A.cfg").read_text(), "mine")
        self.assertEqual(store.read_text(), "store")

    def test_gale_folder_mods_and_disabled_markers(self):
        plugins = self.root / "BepInEx/plugins"
        for ident, version, files in [("A-Mod", "1.0.0", ["A.dll"]), ("B-Lib", "2.0.0", ["B.dll.old"]), ("bad", "1", [])]:
            (plugins / ident).mkdir(parents=True)
            (plugins / ident / "manifest.json").write_text(f'{{"version_number": "{version}"}}')
            for name in files:
                (plugins / ident / name).touch()
        self.assertEqual([(str(m.package), m.enabled) for m in r2z.gale_mods(self.root)],
                         [("A-Mod@1.0.0", True), ("B-Lib@2.0.0", False)])

    def test_profile_codes(self):
        payload = b"zipdata"
        seen = {}

        def post(url, body, content_type):
            seen["body"] = body
            return b'{"key": "0123abcd-0000-4000-8000-00000000abcd"}'
        code = r2z.upload_code(payload, post)
        self.assertEqual(r2z.fetch_code(code, lambda url, limit: seen["body"]), payload)
        with self.assertRaisesRegex(ValueError, "profile code"):
            r2z.fetch_code("not-a-code", lambda url, limit: b"")


if __name__ == "__main__":
    unittest.main()
