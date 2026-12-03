"""Packaging/install simulations; no SDK import, game files or process opened."""

import importlib.util
import importlib
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "scope_packager", Path(__file__).resolve().parents[1] / "tools" / "package_scope_capture_diagnostic.py")
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)
SOURCE = Path(__file__).resolve().parents[1] / "experiments" / "scopes"


class PackageTests(unittest.TestCase):
    def test_packaged_startup_registers_only_command_without_engine_or_tick_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / package.MODULE
            package.build_package(target, SOURCE)
            sdk = ModuleType("unrealsdk")
            sdk.commands = NS(has_command=mock.Mock(return_value=False), add_command=mock.Mock(return_value=True))
            sdk.logging = NS(info=mock.Mock(), error=mock.Mock())
            sdk.hooks = NS(add_hook=mock.Mock(), Type=NS(POST="post"))
            sdk.find_class = mock.Mock(side_effect=AssertionError("startup read engine metadata"))
            sdk.construct_object = mock.Mock(side_effect=AssertionError("startup allocated"))
            unreal = ModuleType("unrealsdk.unreal")
            unreal.WeakPointer = mock.Mock()
            mods = ModuleType("mods_base")
            mods.ButtonOption = lambda identifier, **kw: NS(identifier=identifier, **kw)
            mods.build_mod = mock.Mock(return_value=NS(is_enabled=False))
            with mock.patch.dict(sys.modules, {"unrealsdk": sdk, "unrealsdk.unreal": unreal, "mods_base": mods}), \
                    mock.patch.object(sys, "path", [str(root), *sys.path]):
                module = importlib.import_module(package.MODULE)
                self.assertFalse(module._diagnostic.probe.status()["desired"])
                sdk.commands.add_command.assert_called_once()
                sdk.hooks.add_hook.assert_not_called()
                sdk.find_class.assert_not_called()
                sdk.construct_object.assert_not_called()
                self.assertFalse(mods.build_mod.call_args.kwargs["auto_enable"])

    def test_build_verifies_payload_without_importing_native_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "candidate"
            manifest = package.build_package(target, SOURCE)
            self.assertFalse(manifest["default_enabled"])
            self.assertFalse(manifest["startup_registers_per_frame_hook"])
            self.assertEqual(package.verify_package(target), manifest)

    def test_modified_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "candidate"
            package.build_package(target, SOURCE)
            (target / "scope_diagnostic_entry.py").write_text("changed", encoding="utf-8")
            with self.assertRaises(ValueError):
                package.verify_package(target)

    def test_install_only_creates_new_module_and_preserves_protected_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "candidate"
            package.build_package(target, SOURCE)
            sdk = root / "game" / "sdk_mods"
            binaries = sdk.parent / "Binaries" / "Win64"
            sdk.mkdir(parents=True)
            binaries.mkdir(parents=True)
            for name in package.PROTECTED:
                (binaries / name).write_bytes(("user-owned-" + name).encode())
            report = package.install_package(target, sdk, root / "deployment.json")
            self.assertTrue(report["protected_unchanged"])
            self.assertFalse(report["physical_scopes_deployed"])
            self.assertFalse(report["capture_trial_executed"])
            self.assertEqual(package.verify_package(sdk / package.MODULE)["module"], package.MODULE)

    def test_existing_user_module_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "candidate"
            package.build_package(target, SOURCE)
            sdk = root / "game" / "sdk_mods"
            existing = sdk / package.MODULE
            existing.mkdir(parents=True)
            sentinel = existing / "user.txt"
            sentinel.write_text("keep", encoding="utf-8")
            with self.assertRaises(ValueError):
                package.install_package(target, sdk, root / "deployment.json")
            self.assertEqual(sentinel.read_text(), "keep")
            self.assertEqual([p.name for p in existing.iterdir()], ["user.txt"])

    def test_explicit_upgrade_preserves_entire_previous_package_and_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "candidate"
            manifest = package.build_package(target, SOURCE)
            sdk = root / "game" / "sdk_mods"
            binaries = sdk.parent / "Binaries" / "Win64"
            sdk.mkdir(parents=True)
            binaries.mkdir(parents=True)
            for name in package.PROTECTED:
                (binaries / name).write_bytes(name.encode())
            package.install_package(target, sdk, root / "first.json")
            cache = sdk / package.MODULE / "__pycache__"
            cache.mkdir()
            (cache / "preserve.pyc").write_bytes(b"generated cache")
            report = package.install_package(target, sdk, root / "second.json", manifest["source_sha256"])
            backup = Path(report["previous_package_backup"])
            self.assertTrue(backup.name.startswith("."))
            self.assertEqual((backup / "__pycache__" / "preserve.pyc").read_bytes(), b"generated cache")
            self.assertTrue(report["protected_unchanged"])

    def test_wrong_upgrade_source_does_not_move_existing_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "candidate"
            package.build_package(target, SOURCE)
            sdk = root / "game" / "sdk_mods"
            sdk.mkdir(parents=True)
            import shutil
            shutil.copytree(target, sdk / package.MODULE)
            with self.assertRaises(ValueError):
                package.install_package(target, sdk, root / "no.json", "wrong-source")
            self.assertTrue((sdk / package.MODULE / "diagnostic-manifest.json").exists())
            self.assertFalse(any(p.name.startswith(".") for p in sdk.iterdir()))


if __name__ == "__main__":
    unittest.main()
