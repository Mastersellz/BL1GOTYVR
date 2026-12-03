"""Deployment safety only: never imports SDK, opens a process, or loads a DLL."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import deploy_physical_interactions as deploy


class DeployTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "Binaries" / "Win64"
        self.bin.mkdir(parents=True)
        self.sdk = self.root / "sdk_mods"
        self.sdk.mkdir()
        self.build = self.root / "build"
        self.build.mkdir()
        self.dll = self.build / "BL1GOTYVR.dll"
        self.dll.write_bytes(b"candidate-not-executable")
        for name in deploy.BASELINE:
            (self.bin / name).write_bytes(b"existing-" + name.encode())
        (self.bin / "BL1GOTYVR-build-info.json").write_text(json.dumps({"scopePixelDiagnostic": {"defaultEnabled": False}}))
        (self.bin / "BL1GOTYVR.log").write_text("native log must remain")
        (self.bin / "Plugins").mkdir()
        (self.bin / "Plugins" / "unrealsdk.log").write_text("SDK log must remain")
        (self.sdk / "unrelated.py").write_text("user work")
        baseline = {name: deploy.digest(self.bin / name) for name in deploy.BASELINE}
        self.baseline_patch = patch.object(deploy, "BASELINE", baseline)
        self.baseline_patch.start()
        self.addCleanup(self.baseline_patch.stop)
        self.package = self.root / "package"
        self.manifest = deploy.build_package(Path(__file__).resolve().parents[1] / "experiments" / "physical_grenades", self.package)
        self.report = self.root / "report.json"
        self.closed_checks = 0

    def closed(self):
        self.closed_checks += 1

    def verify(self, build):
        return self.dll, {"sourceId": "123456789abc", "sourceSha256": "123456789abc" + "0" * 52,
                          "architecture": "x64", "nativeGrenadeStereoPhaseAbi": 1, "nativeLauncherReloadGuardAbi": 1,
                          "nativeManualOnlyReloadContract": 1,
                          "nativePauseMenuStateAbi": 1, "nativeGrenadeMotionReleaseAbi": 1, "nativeGrenadeGripGeometryAbi": 2}

    def install(self, **extra):
        return deploy.deploy(self.build, self.package, self.bin, self.report,
                             check_closed=extra.get("closed", self.closed), verify=extra.get("verify", self.verify))

    def test_round_trip_protects_proxy_ini_logs_and_other_mods(self):
        result = self.install()
        self.assertEqual(self.closed_checks, 2)
        self.assertTrue(result["candidate_identity_verified"])
        self.assertTrue(result["proxy_and_complete_ini_unchanged"])
        self.assertFalse(result["runtime_verified"])
        self.assertFalse(result["game_started_or_stopped"])
        self.assertEqual((self.sdk / "unrelated.py").read_text(), "user work")
        self.assertEqual((self.bin / "BL1GOTYVR.log").read_text(), "native log must remain")
        backup = Path(result["backup"])
        self.assertEqual(deploy.digest(backup / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertEqual((backup / "Plugins" / "unrealsdk.log").read_text(), "SDK log must remain")
        info = json.loads((self.bin / "BL1GOTYVR-build-info.json").read_text())
        self.assertFalse(info["scopePixelDiagnostic"]["defaultEnabled"])
        self.assertTrue(info["physicalInteractions"]["realProjectileLaunchEnabled"])
        self.assertEqual(info["physicalInteractions"]["grenadeDiagnosticMode"], "physical-throw-spawn-at-hand")
        self.assertEqual(info["physicalInteractions"]["physicalThrowContract"], 1)
        self.assertEqual(info["physicalInteractions"]["nativeStereoPhaseAbi"], 1)
        self.assertEqual(self.manifest["native_stereo_phase_abi"], 1)
        self.assertEqual(self.manifest["native_manual_only_reload_contract"], 1)
        self.assertEqual(info["physicalInteractions"]["nativeManualOnlyReloadContract"], 1)
        self.assertEqual(deploy.verify_package(self.sdk / deploy.MODULE), self.manifest)

    def test_process_open_rejected_before_any_game_write(self):
        def opened():
            raise ValueError("Game open")
        before = set(self.bin.iterdir())
        with self.assertRaisesRegex(ValueError, "Game open"):
            self.install(closed=opened)
        self.assertEqual(set(self.bin.iterdir()), before)
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_changed_baseline_never_overwritten(self):
        (self.bin / "BL1GOTYVR.ini").write_text("new user profiles")
        with self.assertRaisesRegex(ValueError, "baseline differs"):
            self.install()
        self.assertEqual((self.bin / "BL1GOTYVR.ini").read_text(), "new user profiles")
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_existing_sdk_destination_preserved(self):
        destination = self.sdk / deploy.MODULE
        destination.mkdir()
        (destination / "work.py").write_text("user work")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((destination / "work.py").read_text(), "user work")

    def test_tamper_or_unexpected_package_file_rejected(self):
        (self.package / "extra.py").write_text("not part of manifest")
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_source_tamper_rejected(self):
        (self.package / "native_bridge.py").write_text("changed")
        with self.assertRaises(ValueError):
            self.install()

    def test_bad_candidate_never_replaced(self):
        def bad(build):
            raise ValueError("No matching exports")
        with self.assertRaisesRegex(ValueError, "exports"):
            self.install(verify=bad)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])

    def test_stale_embedded_id_rejected_before_replacement(self):
        with patch.object(deploy, "verify_candidate", self.verify), self.assertRaisesRegex(ValueError, "embedded source ID"):
            self.install(verify=deploy.verify_native)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse(self.report.exists())
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_rejected_vanilla_fallback_candidate_cannot_be_deployed(self):
        def rejected(build):
            dll,info=self.verify(build)
            info["sourceId"]="7603df552d6b"
            return dll,info
        with patch.object(deploy,"verify_candidate",rejected), self.assertRaisesRegex(ValueError,"deployment forbidden"):
            self.install(verify=deploy.verify_native)
        self.assertFalse(self.report.exists())
        self.assertFalse((self.sdk/deploy.MODULE).exists())

    def test_incomplete_manual_only_work_cannot_be_deployed(self):
        def incomplete(build):
            dll,info=self.verify(build)
            info["candidateKind"]="work-in-progress-manual-only-reload-no-vanilla-fallback"
            return dll,info
        with patch.object(deploy,"verify_candidate",incomplete), self.assertRaisesRegex(ValueError,"deployment forbidden"):
            self.install(verify=deploy.verify_native)
        self.assertFalse(self.report.exists())
        self.assertFalse((self.sdk/deploy.MODULE).exists())

    def test_manual_sdk_cannot_pair_with_old_or_unknown_native_policy(self):
        for value in (None, 0, 2, True, "1"):
            with self.subTest(value=value):
                def incompatible(build):
                    dll, info = self.verify(build)
                    if value is None:
                        info.pop("nativeManualOnlyReloadContract")
                    else:
                        info["nativeManualOnlyReloadContract"] = value
                    return dll, info
                before = set(self.bin.iterdir())
                with self.assertRaisesRegex(ValueError, "manual-only reload contract"):
                    self.install(verify=incompatible)
                self.assertEqual(set(self.bin.iterdir()), before)
                self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
                self.assertFalse(self.report.exists())
                self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_manual_pairing_rejects_legacy_sdk_and_bad_types_both_directions(self):
        deploy.verify_manual_only_pairing({}, {})  # Allow verification of historical pairs.
        deploy.verify_manual_only_pairing({"native_manual_only_reload_contract": 1}, {"nativeManualOnlyReloadContract": 1})
        for sdk, native in ((None, 1), (1, None), (True, 1), (1, True), (0, 0), (2, 2)):
            with self.subTest(sdk=sdk, native=native), self.assertRaisesRegex(ValueError, "manual-only reload contract"):
                deploy.verify_manual_only_pairing({"native_manual_only_reload_contract": sdk}, {"nativeManualOnlyReloadContract": native})

    def test_legacy_sdk_cannot_be_deployed_with_manual_native(self):
        # Synthetic historical bridge carrier, never imported or executed.
        bridge = self.package / "native_bridge.py"
        bridge.write_text('GRIP_GEOMETRY_ABI = 2\n# BL1VRGrenadeGripGeometry\n')
        manifest = dict(self.manifest)
        manifest["files"] = dict(manifest["files"])
        manifest["files"][bridge.name] = deploy.digest(bridge)
        manifest["source_sha256"] = deploy.package_digest(manifest["files"])
        manifest.pop("native_manual_only_reload_contract")
        (self.package / deploy.PACKAGE_MANIFEST).write_text(json.dumps(manifest))
        self.assertEqual(deploy.verify_package(self.package), manifest)
        before = set(self.bin.iterdir())
        with self.assertRaisesRegex(ValueError, "manual-only reload contract"):
            self.install()
        self.assertEqual(set(self.bin.iterdir()), before)
        self.assertFalse((self.sdk / deploy.MODULE).exists())
        self.assertFalse(self.report.exists())

    def test_manual_native_manifest_requires_real_export_before_deployment(self):
        self.dll.write_bytes(b"synthetic PE carrier:123456789abc\0")
        names = (b"BL1VRGrenadeRead", b"BL1VRGrenadeHeartbeat", b"BL1VRGrenadeAck",
                 b"BL1VRGrenadeRenderPhase", b"BL1VRLauncherReloadHeartbeat", b"BL1VRShouldBlockLauncherReload",
                 b"BL1VRPauseMenuHeartbeat", b"BL1VRGrenadeGripGeometry")
        image = SimpleNamespace(DIRECTORY_ENTRY_EXPORT=SimpleNamespace(symbols=[SimpleNamespace(name=name) for name in names]), close=Mock())
        with patch.object(deploy, "verify_candidate", self.verify), patch("pefile.PE", return_value=image), \
                self.assertRaisesRegex(ValueError, "lacks declared manual-only reload contract"):
            self.install(verify=deploy.verify_native)
        image.close.assert_called_once()
        self.assertFalse((self.sdk / deploy.MODULE).exists())
        self.assertFalse(self.report.exists())

    def test_manual_sdk_manifest_cannot_drop_or_change_its_requirement(self):
        path = self.package / deploy.PACKAGE_MANIFEST
        for value in (None, 0, 2, True, "1"):
            manifest = dict(self.manifest)
            if value is None:
                manifest.pop("native_manual_only_reload_contract")
            else:
                manifest["native_manual_only_reload_contract"] = value
            path.write_text(json.dumps(manifest))
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "manual-only reload contract"):
                deploy.verify_package(self.package)

    def test_manual_requirement_is_literal_only_and_never_executes_source(self):
        self.assertEqual(deploy.manual_only_contract(b'MANUAL_ONLY_RELOAD_CONTRACT = 1\nraise RuntimeError("not executed")\n# BL1VRManualOnlyReloadContract'), 1)
        self.assertIsNone(deploy.manual_only_contract(b'raise RuntimeError("historical source not executed")'))
        for source in (b'# BL1VRManualOnlyReloadContract', b'MANUAL_ONLY_RELOAD_CONTRACT = True',
                       b'MANUAL_ONLY_RELOAD_CONTRACT = 2\n# BL1VRManualOnlyReloadContract',
                       b'MANUAL_ONLY_RELOAD_CONTRACT = int("1")\n# BL1VRManualOnlyReloadContract',
                       b'MANUAL_ONLY_RELOAD_CONTRACT = 1\nMANUAL_ONLY_RELOAD_CONTRACT = 1\n# BL1VRManualOnlyReloadContract'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                deploy.manual_only_contract(source)

    def test_embedded_id_requires_string_terminator(self):
        self.dll.write_bytes(b"not-a-DLL:123456789abc-decorated\0")
        with patch.object(deploy, "verify_candidate", self.verify), self.assertRaisesRegex(ValueError, "embedded source ID"):
            self.install(verify=deploy.verify_native)
        self.assertFalse(self.report.exists())

    def test_stereo_sdk_cannot_be_deployed_with_old_native_bridge(self):
        def old_native(build):
            dll, info = self.verify(build)
            info.pop("nativeGrenadeStereoPhaseAbi")
            return dll, info
        with self.assertRaisesRegex(ValueError, "stereo-phase ABI"):
            self.install(verify=old_native)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_second_process_check_aborts_before_replacement(self):
        def opened_later():
            self.closed_checks += 1
            if self.closed_checks == 2:
                raise ValueError("User opened game")
        with self.assertRaisesRegex(ValueError, "opened game"):
            self.install(closed=opened_later)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_launcher_sdk_requires_matching_native_abi(self):
        def old_native(build):
            dll, info = self.verify(build)
            info.pop("nativeLauncherReloadGuardAbi")
            return dll, info
        with self.assertRaisesRegex(ValueError, "launcher reload guard ABI"):
            self.install(verify=old_native)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_pause_movie_sdk_requires_matching_native_abi(self):
        def old_native(build):
            dll, info = self.verify(build)
            info.pop("nativePauseMenuStateAbi")
            return dll, info
        with self.assertRaisesRegex(ValueError, "pause movie state ABI"):
            self.install(verify=old_native)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_previous_five_file_sdk_still_verified_for_pinned_upgrade(self):
        (self.package / "sdk_pause_menu.py").unlink()
        (self.package / "sdk_grenade_launch.py").unlink()
        manifest = json.loads((self.package / deploy.PACKAGE_MANIFEST).read_text())
        manifest.pop("native_pause_menu_state_abi")
        manifest["files"].pop("sdk_pause_menu.py")
        manifest["files"].pop("sdk_grenade_launch.py")
        manifest.pop("physical_throw_contract")
        manifest.pop("native_motion_release_abi")
        manifest["real_projectile_launch_enabled"] = False
        manifest["diagnostic_mode"] = "held-preview-only-no-projectile-or-ammo"
        manifest["source_sha256"] = deploy.package_digest(manifest["files"])
        (self.package / deploy.PACKAGE_MANIFEST).write_text(json.dumps(manifest))
        self.assertEqual(deploy.verify_package(self.package), manifest)

    def test_motion_release_sdk_requires_matching_native_contract(self):
        def old_native(build):
            dll, info = self.verify(build)
            info.pop("nativeGrenadeMotionReleaseAbi")
            return dll, info
        with self.assertRaisesRegex(ValueError, "motion-release ABI"):
            self.install(verify=old_native)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_grip_sdk_requires_matching_native_contract(self):
        def old_native(build):
            dll, info = self.verify(build)
            info.pop("nativeGrenadeGripGeometryAbi")
            return dll, info
        with self.assertRaisesRegex(ValueError, "grip geometry ABI"):
            self.install(verify=old_native)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())

    def test_grip_abi2_sdk_rejects_abi1_native_before_replacement(self):
        def old_native(build):
            dll,info=self.verify(build)
            info["nativeGrenadeGripGeometryAbi"]=1
            return dll,info
        with self.assertRaisesRegex(ValueError,"grip geometry ABI"):
            self.install(verify=old_native)
        self.assertEqual(deploy.digest(self.bin/"BL1GOTYVR.dll"),deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk/deploy.MODULE).exists())

    def test_grip_abi_literal_reader_does_not_execute_sdk(self):
        source=b'GRIP_GEOMETRY_ABI = 2\nraise RuntimeError("must not execute")\n# BL1VRGrenadeGripGeometry\n'
        self.assertEqual(deploy.grip_abi(source),2)
        self.assertEqual(deploy.grip_abi(b'# BL1VRGrenadeGripGeometry\n'),1)
        with self.assertRaises(ValueError):
            deploy.grip_abi(b'GRIP_GEOMETRY_ABI = 3\n# BL1VRGrenadeGripGeometry\n')

    def test_grip_bridge_cannot_omit_required_manifest_abi(self):
        manifest = json.loads((self.package / deploy.PACKAGE_MANIFEST).read_text())
        manifest.pop("native_grip_geometry_abi")
        (self.package / deploy.PACKAGE_MANIFEST).write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "grip geometry ABI"):
            deploy.verify_package(self.package)

    def test_declared_physical_throw_package_cannot_omit_launcher(self):
        (self.package / "sdk_grenade_launch.py").unlink()
        with self.assertRaises(ValueError):
            deploy.verify_package(self.package)

    def test_declared_pause_sdk_cannot_omit_observer_file(self):
        (self.package / "sdk_pause_menu.py").unlink()
        with self.assertRaises(ValueError):
            deploy.verify_package(self.package)

    def test_partial_manifest_failure_restores_only_own_dll_and_preserves_sdk_copy(self):
        original = Path.replace
        def replace(path, target):
            if Path(target).name == "BL1GOTYVR-build-info.json":
                raise OSError("simulated manifest lock")
            return original(path, target)
        with patch.object(Path, "replace", replace), self.assertRaisesRegex(OSError, "lock"):
            self.install()
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), deploy.BASELINE["BL1GOTYVR.dll"])
        self.assertFalse((self.sdk / deploy.MODULE).exists())
        preserved = list(self.sdk.glob(".bl1_physical_grenades-incomplete-*"))
        self.assertEqual(len(preserved), 1)
        self.assertEqual(deploy.verify_package(preserved[0]), self.manifest)

    def upgrade(self, initial, **extra):
        return deploy.deploy(self.build, self.package, self.bin, self.root / "upgrade-report.json",
                             check_closed=self.closed, verify=self.verify, approved_baseline=initial["after"],
                             replace_sdk_source=extra.get("source", initial["sdk_source_sha256"]))

    def test_upgrade_preserves_runtime_cache_and_current_user_ini(self):
        initial = self.install()
        cache = self.sdk / deploy.MODULE / "__pycache__"
        cache.mkdir()
        (cache / "sdk_grenades.cpython-314.pyc").write_bytes(b"cache retained, never executed")
        (self.bin / "BL1GOTYVR.ini").write_text("new user calibration after play test")
        result = self.upgrade(initial)
        self.assertTrue(result["proxy_and_complete_ini_unchanged"])
        self.assertEqual((self.bin / "BL1GOTYVR.ini").read_text(), "new user calibration after play test")
        self.assertEqual((Path(result["sdk_backup"]) / "__pycache__" / "sdk_grenades.cpython-314.pyc").read_bytes(),
                         b"cache retained, never executed")
        self.assertEqual(result["previous_sdk_source_sha256"], initial["sdk_source_sha256"])

    def test_upgrade_wrong_sdk_source_or_modified_source_refused(self):
        initial = self.install()
        with self.assertRaises(ValueError):
            self.upgrade(initial, source="0" * 64)
        source = self.sdk / deploy.MODULE / "sdk_grenades.py"
        source.write_text("external user change")
        with self.assertRaises(ValueError):
            self.upgrade(initial)
        self.assertEqual(source.read_text(), "external user change")

    def test_upgrade_manifest_failure_restores_previous_sdk_and_dll(self):
        initial = self.install()
        previous_files = {p.name: p.read_bytes() for p in (self.sdk / deploy.MODULE).iterdir()}
        original = Path.replace
        def replace(path, target):
            if Path(target).name == "BL1GOTYVR-build-info.json":
                raise OSError("simulated upgrade manifest lock")
            return original(path, target)
        with patch.object(Path, "replace", replace), self.assertRaises(OSError):
            self.upgrade(initial)
        self.assertEqual({p.name: p.read_bytes() for p in (self.sdk / deploy.MODULE).iterdir()}, previous_files)
        self.assertEqual(deploy.digest(self.bin / "BL1GOTYVR.dll"), initial["after"]["BL1GOTYVR.dll"])

    def test_upgrade_report_requires_exact_digest(self):
        self.install()
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            deploy.upgrade_from_report(self.report, "0" * 64)
        self.assertEqual(deploy.upgrade_from_report(self.report, deploy.digest(self.report))["sdk_source_sha256"],
                         self.manifest["source_sha256"])

    def test_sdk_only_upgrade_never_replaces_unchanged_native_dll(self):
        initial = self.install()
        original = Path.replace
        def replace(path, target):
            if Path(target).name == "BL1GOTYVR.dll":
                raise AssertionError("SDK-only fix must not replace the accepted native DLL")
            return original(path, target)
        with patch.object(Path, "replace", replace):
            result = self.upgrade(initial)
        self.assertTrue(result["native_dll_unchanged"])
        self.assertEqual(result["after"]["BL1GOTYVR.dll"], initial["after"]["BL1GOTYVR.dll"])

    def test_new_approved_proxy_requires_exact_explicit_pin_and_is_never_written(self):
        (self.bin / "dxgi.dll").write_bytes(b"newer-user-approved-proxy")
        expected = dict(deploy.BASELINE)
        expected["dxgi.dll"] = deploy.digest(self.bin / "dxgi.dll")
        with self.assertRaisesRegex(ValueError, "baseline differs"):
            deploy.deploy(self.build, self.package, self.bin, self.report, self.closed, self.verify,
                          approved_baseline=expected)
        with self.assertRaisesRegex(ValueError, "baseline differs"):
            deploy.deploy(self.build, self.package, self.bin, self.report, self.closed, self.verify,
                          approved_baseline=expected, approved_proxy_sha256="0"*64)
        result = deploy.deploy(self.build, self.package, self.bin, self.report, self.closed, self.verify,
                               approved_baseline=expected, approved_proxy_sha256=expected["dxgi.dll"])
        self.assertEqual(result["before"]["dxgi.dll"], result["after"]["dxgi.dll"])
        self.assertEqual((self.bin / "dxgi.dll").read_bytes(), b"newer-user-approved-proxy")

    def test_proxy_pin_without_checkpoint_is_not_a_baseline_override(self):
        with self.assertRaisesRegex(ValueError, "approved baseline"):
            deploy.deploy(self.build, self.package, self.bin, self.report, self.closed, self.verify,
                          approved_proxy_sha256=deploy.BASELINE["dxgi.dll"])

    def test_identical_launch_code_retains_range_metadata_with_current_native_status(self):
        initial = self.install()
        path = self.bin / "BL1GOTYVR-build-info.json"
        info = json.loads(path.read_text())
        info["physicalInteractions"]["grenadeRangeAssistance"] = {
            "velocityMultiplier": 3., "maxLaunchSpeedUU": 4000., "nativeDllUnchanged": True, "runtimeVerified": False}
        path.write_text(json.dumps(info))
        initial["after"][path.name] = deploy.digest(path)
        self.dll.write_bytes(b"new-native-candidate")
        result = self.upgrade(initial)
        installed = json.loads(path.read_text())
        assistance = installed["physicalInteractions"]["grenadeRangeAssistance"]
        self.assertEqual(assistance["velocityMultiplier"], 3.)
        self.assertEqual(assistance["maxLaunchSpeedUU"], 4000.)
        self.assertFalse(assistance["nativeDllUnchanged"])
        self.assertFalse(result["native_dll_unchanged"])


if __name__ == "__main__":
    unittest.main()
