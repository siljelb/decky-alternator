import os
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from engine.core import Dependency, PackageRef, Version, VersionReq  # noqa: E402
from engine.install import GlobRule, RouteRule, Ruleset  # noqa: E402
from engine.manifest import Manifest, ModSpec, resolve  # noqa: E402
from engine.registry import Registry, RegistrySet  # noqa: E402
from engine.state import ProfileState  # noqa: E402
from engine.store import PackageStore, StoreEntry  # noqa: E402
from engine import net  # noqa: E402


def ref(text):
    return PackageRef.parse(text)


def zip_bytes(path: Path, entries: dict):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
    return path


def plugin_rules():
    return Ruleset([
        RouteRule("BepInEx/plugins"),
        RouteRule("BepInEx/config", subdir=False, mutable=True),
    ], default=0)


class TempCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = PackageStore(self.root / "store")
        self.profile = self.root / "profile"
        self.profile.mkdir()

    def stored(self, text, entries, source="thunderstore"):
        entry = StoreEntry(source, ref(text))
        archive = zip_bytes(self.root / f"{text}.zip", entries)
        return self.store.add_archive(entry, archive)


class StoreTests(TempCase):
    def test_entry_paths_round_trip(self):
        entry = StoreEntry("hexium", ref("Owner-Mod@1.0.0-beta"))
        self.assertEqual(entry.relative(), Path("hexium/ow/Owner-Mod/1.0.0-beta"))
        self.assertEqual(StoreEntry.from_relative(entry.relative()), entry)
        with self.assertRaises(ValueError):
            StoreEntry.from_relative(Path("hexium/xx/Owner-Mod/1.0.0"))

    def test_add_lists_and_removes_entries(self):
        self.stored("A-Mod@1.0.0", {"Mod.dll": b"a"})
        self.stored("A-Mod@1.0.0", {"Mod.dll": b"a"}, source="hexium")
        entries = list(self.store.entries())
        self.assertEqual(len(entries), 2)
        used = {StoreEntry("thunderstore", ref("A-Mod@1.0.0"))}
        unused = self.store.unused(used)
        self.assertEqual([entry.source for entry in unused], ["hexium"])
        self.store.remove(unused[0])
        self.assertFalse((self.store.base / "hexium").exists())


class StateTests(TempCase):
    def test_install_disable_enable_and_upgrade_keeps_configs(self):
        source = self.stored("A-Mod@1.0.0", {"plugins/Mod.dll": b"1", "config/A.cfg": b"default"})
        state = ProfileState(self.profile)
        state.install(ref("A-Mod@1.0.0"), "thunderstore", plugin_rules(), source)
        dll = self.profile / "BepInEx/plugins/A-Mod/Mod.dll"
        cfg = self.profile / "BepInEx/config/A.cfg"
        self.assertTrue(dll.exists() and cfg.exists())

        state.set_enabled("a-mod", False)
        self.assertFalse(dll.exists())
        self.assertTrue((dll.parent / "Mod.dll.old").exists())
        self.assertTrue(cfg.exists())
        state.save()
        reloaded = ProfileState.load(self.profile)
        self.assertFalse(reloaded.get("A-Mod").enabled)
        reloaded.set_enabled("A-Mod", True)
        self.assertTrue(dll.exists())

        cfg.write_text("user edit")
        newer = self.stored("A-Mod@2.0.0", {"plugins/Mod.dll": b"2", "config/A.cfg": b"new default"})
        kept = reloaded.uninstall("A-Mod")
        reloaded.install(ref("A-Mod@2.0.0"), "thunderstore", plugin_rules(), newer, carried=kept)
        self.assertEqual(dll.read_bytes(), b"2")
        self.assertEqual(cfg.read_text(), "user edit")
        self.assertIn("BepInEx/config/A.cfg", [file.path for file in reloaded.get("A-Mod").files])

        reloaded.uninstall("A-Mod", keep_configs=False)
        self.assertFalse(cfg.exists())
        self.assertFalse((self.profile / "BepInEx").exists())

    def test_overwritten_files_change_owner(self):
        rules = Ruleset([GlobRule("*", ".")], default=0)
        first = self.stored("A-Pack@1.0.0", {"winhttp.dll": b"a"})
        second = self.stored("B-Pack@1.0.0", {"winhttp.dll": b"b"})
        state = ProfileState(self.profile)
        state.install(ref("A-Pack@1.0.0"), "thunderstore", rules, first)
        state.install(ref("B-Pack@1.0.0"), "thunderstore", rules, second)
        self.assertEqual(state.owner("winhttp.dll"), "B-Pack")
        self.assertEqual(state.get("A-Pack").files, [])
        state.uninstall("A-Pack")
        self.assertEqual((self.profile / "winhttp.dll").read_bytes(), b"b")

    def test_disabled_install_and_uninstall_of_disabled_files(self):
        source = self.stored("A-Mod@1.0.0", {"Mod.dll": b"1"})
        state = ProfileState(self.profile)
        state.install(ref("A-Mod@1.0.0"), "thunderstore", plugin_rules(), source, enabled=False)
        parked = self.profile / "BepInEx/plugins/A-Mod/Mod.dll.old"
        self.assertTrue(parked.exists())
        state.uninstall("A-Mod")
        self.assertFalse(parked.exists())


def row(ident, *releases, deprecated=False):
    owner, name = ident.split("-", 1)
    return {"owner": owner, "name": name, "deprecated": deprecated,
            "releases": [{"version": version, "dependencies": list(deps), "size": 10} for version, *deps in releases]}


def registries(thunderstore=(), hexium=()):
    return RegistrySet([Registry.from_rows("thunderstore", list(thunderstore)),
                        Registry.from_rows("hexium", [{**item, "releases": [{**r, "url": "https://cdn.hexium.gg/x.zip"}
                                                                                for r in item["releases"]]} for item in hexium])])


PACK = row("denikson-BepInExPack_Valheim", ("5.4.2333",), ("5.4.2360",))


class ResolveTests(unittest.TestCase):
    def test_breadth_first_with_transitive_flags_and_urls(self):
        regs = registries([PACK, row("A-Mod", ("1.0.0", "B-Lib-1.0.0")), row("B-Lib", ("1.0.0", "denikson-BepInExPack_Valheim-5.4.2333"), ("1.2.0",))])
        lock = resolve([Dependency("A-Mod")], regs)
        self.assertEqual([(str(p.package), p.transitive) for p in lock.packages],
                         [("A-Mod@1.0.0", False), ("B-Lib@1.2.0", True)])
        self.assertEqual(lock.packages[0].url, "https://thunderstore.io/package/download/A/Mod/1.0.0/")

    def test_hexium_mod_falls_back_to_thunderstore_dependency(self):
        regs = registries([PACK], hexium=[row("H-Mod", ("2.0.0", "denikson-BepInExPack_Valheim-5.4.2360"))])
        lock = resolve([Dependency("H-Mod", source="hexium")], regs)
        self.assertEqual([(p.package.id, p.source) for p in lock.packages],
                         [("H-Mod", "hexium"), ("denikson-BepInExPack_Valheim", "thunderstore")])
        with self.assertRaisesRegex(ValueError, "not found"):
            resolve([Dependency("H-Mod", source="thunderstore")], regs)

    def test_lock_reuse_update_and_selected_upgrade(self):
        regs = registries([row("A-Mod", ("1.0.0",)), row("B-Mod", ("1.0.0",))])
        old = resolve([Dependency("A-Mod"), Dependency("B-Mod")], regs)
        newer = registries([row("A-Mod", ("1.0.0",), ("1.1.0",)), row("B-Mod", ("1.0.0",), ("2.0.0",))])
        kept = resolve([Dependency("A-Mod"), Dependency("B-Mod")], newer, old)
        self.assertTrue(old.diff(kept).empty())
        some = resolve([Dependency("A-Mod"), Dependency("B-Mod")], newer, old, update={"a-mod"})
        self.assertEqual([str(p.package) for p in some.packages], ["A-Mod@1.1.0", "B-Mod@1.0.0"])
        everything = resolve([Dependency("A-Mod"), Dependency("B-Mod", VersionReq.parse("^1"))], newer, old, update=True)
        self.assertEqual(len(old.diff(everything).changed), 1)

    def test_competing_requirements_reresolve(self):
        lib = row("L-Lib", ("1.0.0",), ("1.5.0",), ("2.0.0",))
        regs = registries([lib, row("A-Mod", ("1.0.0", "L-Lib-1.0.0")), row("B-Mod", ("1.0.0", "L-Lib-1.5.0"))])
        pinned = resolve([Dependency("L-Lib", VersionReq.parse("=1.0.0")), Dependency("A-Mod")], regs)
        self.assertEqual(str(pinned.get("L-Lib").package), "L-Lib@1.0.0")
        with self.assertRaisesRegex(ValueError, "incompatible"):
            resolve([Dependency("L-Lib", VersionReq.parse("=1.0.0")), Dependency("B-Mod")], regs)
        locked = resolve([Dependency("A-Mod")], registries([row("L-Lib", ("1.0.0",)), row("A-Mod", ("1.0.0", "L-Lib-1.0.0"))]))
        both = resolve([Dependency("A-Mod"), Dependency("B-Mod")], regs, locked)
        self.assertEqual(str(both.get("L-Lib").package), "L-Lib@2.0.0")

    def test_prerelease_only_packages_resolve(self):
        regs = registries(hexium=[row("H-Beta", ("1.0.0-beta",), ("1.0.0-rc.1",))])
        lock = resolve([Dependency("H-Beta", source="hexium")], regs)
        self.assertEqual(str(lock.packages[0].package), "H-Beta@1.0.0-rc.1")

    def test_unreachable_packages_drop_out(self):
        regs = registries([row("A-Mod", ("1.0.0", "B-Lib-1.0.0")), row("B-Lib", ("1.0.0",)), row("C-Mod", ("1.0.0",))])
        old = resolve([Dependency("A-Mod"), Dependency("C-Mod")], regs)
        new = resolve([Dependency("C-Mod")], regs, old)
        self.assertEqual(sorted(p.package.id for p in old.diff(new).removed), ["A-Mod", "B-Lib"])

    def test_manifest_round_trip(self):
        manifest = Manifest("valheim", "thunderstore")
        manifest.add("A-Mod", ModSpec())
        manifest.add("H-Mod", ModSpec(VersionReq.parse("^2"), "hexium"))
        manifest.set_enabled("b-lib", False)
        again = Manifest.from_json(manifest.to_json())
        self.assertEqual(again.to_json(), manifest.to_json())
        self.assertFalse(again.enabled("B-Lib"))
        self.assertEqual([(d.id, d.source, d.fallback) for d in again.dependencies()],
                         [("A-Mod", "thunderstore", True), ("H-Mod", "hexium", False)])


if __name__ == "__main__":
    unittest.main()


class TlsTests(unittest.TestCase):
    @unittest.skipUnless(any(os.path.isfile(path) for path in net.CA_BUNDLES), "no system CA bundle")
    def test_loads_system_certificates_when_openssl_defaults_are_missing(self):
        # Decky's bundled OpenSSL points at /usr/lib/ssl, which Arch-based systems lack.
        net.tls_context.cache_clear()
        try:
            with mock.patch.dict(os.environ, {"SSL_CERT_FILE": "/nonexistent", "SSL_CERT_DIR": "/nonexistent"}):
                self.assertGreater(net.tls_context().cert_store_stats()["x509_ca"], 0)
        finally:
            net.tls_context.cache_clear()
