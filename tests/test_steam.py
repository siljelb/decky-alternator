import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.steam import compat_tool, find_game, set_dll_override, uses_proton  # noqa: E402

CONFIG = '''"InstallConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"CompatToolMapping"
\t\t\t\t{
\t\t\t\t\t"0"
\t\t\t\t\t{
\t\t\t\t\t\t"name"\t\t"proton_experimental"
\t\t\t\t\t}
\t\t\t\t\t"1966720"
\t\t\t\t\t{
\t\t\t\t\t\t"name"\t\t"proton_9"
\t\t\t\t\t\t"config"\t\t""
\t\t\t\t\t}
\t\t\t\t}
\t\t\t\t"apps"
\t\t\t\t{
\t\t\t\t\t"892970"
\t\t\t\t\t{
\t\t\t\t\t\t"name"\t\t"not a tool"
\t\t\t\t\t}
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''
REG = '''WINE REGISTRY Version 2
;; All keys relative to \\\\User\\\\Current

[Software\\\\Wine\\\\DllOverrides] 1700000000
#time=1d9
"d3d11"="native"

[Software\\\\Wine\\\\Fonts] 1700000000
"Smoothing"="2"
'''


class SteamTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.steam = self.root / "Steam"
        self.sd = self.root / "sd"
        (self.steam / "steamapps").mkdir(parents=True)
        (self.sd / "steamapps/common/Valheim").mkdir(parents=True)
        (self.steam / "steamapps/libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{self.steam}"\n\t}}\n\t"1"\n\t{{\n\t\t"path"\t\t"{self.sd}"\n\t}}\n}}\n')
        (self.sd / "steamapps/appmanifest_892970.acf").write_text('"AppState"\n{\n\t"installdir"\t\t"Valheim"\n}\n')
        (self.steam / "config").mkdir()
        (self.steam / "config/config.vdf").write_text(CONFIG)

    def test_finds_game_in_other_library(self):
        game = find_game(self.steam, 892970)
        self.assertEqual(game.folder, self.sd / "steamapps/common/Valheim")
        self.assertEqual(game.prefix, self.sd / "steamapps/compatdata/892970/pfx")
        self.assertIsNone(find_game(self.steam, 1))

    def test_compat_tool_reads_only_the_mapping(self):
        self.assertEqual(compat_tool(self.steam, 1966720), "proton_9")
        self.assertIsNone(compat_tool(self.steam, 892970))

    def test_proton_detection_from_installed_build(self):
        game = find_game(self.steam, 892970)
        names = ["valheim.exe", "valheim.x86_64"]
        (game.folder / "valheim.x86_64").write_text("")
        self.assertFalse(uses_proton(self.steam, game, names))
        (game.folder / "valheim.x86_64").unlink()
        (game.folder / "valheim.exe").write_text("")
        self.assertTrue(uses_proton(self.steam, game, names))

    def test_dll_override_insert_update_and_new_section(self):
        reg = self.root / "user.reg"
        reg.write_text(REG)
        self.assertTrue(set_dll_override(reg, "winhttp"))
        text = reg.read_text()
        self.assertIn('"d3d11"="native"\n"winhttp"="native,builtin"\n\n[Software', text)
        self.assertFalse(set_dll_override(reg, "winhttp"))
        reg.write_text(text.replace('"winhttp"="native,builtin"', '"winhttp"="builtin"'))
        self.assertTrue(set_dll_override(reg, "winhttp"))
        self.assertEqual(reg.read_text().count('"winhttp"'), 1)

        reg.write_text("WINE REGISTRY Version 2\n")
        self.assertTrue(set_dll_override(reg, "winhttp"))
        self.assertRegex(reg.read_text(), r'\n\[Software\\\\Wine\\\\DllOverrides\] \d+\n#time=[0-9a-f]+\n"winhttp"="native,builtin"\n$')


if __name__ == "__main__":
    unittest.main()
