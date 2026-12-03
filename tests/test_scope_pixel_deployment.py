"""Native deployment file-transaction simulations; no real game/DLL is loaded."""

import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import deploy_scope_pixel_diagnostic as deployer
finally:
    sys.path.pop(0)


class PixelDeploymentTests(unittest.TestCase):
    def fixture(self, root):
        binaries = root / "game" / "Binaries" / "Win64"
        binaries.mkdir(parents=True)
        for name in deployer.PROTECTED:
            (binaries / name).write_bytes(("user-owned-" + name).encode())
        (binaries / "BL1GOTYVR.log").write_text("preserve log", encoding="utf-8")
        candidate = root / "candidate.dll"
        candidate.write_bytes(b"fake-test-candidate-never-loaded")
        baseline = {name: deployer.digest(binaries / name) for name in deployer.BASELINE}
        info = {"sourceId": "a" * 12, "sourceSha256": "a" * 64, "architecture": "x64"}
        return binaries, candidate, baseline, lambda build: (candidate, info)

    def test_exact_baseline_is_backed_up_and_only_main_pair_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binaries, candidate, baseline, verify = self.fixture(root)
            before = {name: (binaries / name).read_bytes() for name in deployer.PROTECTED}
            with mock.patch.object(deployer, "BASELINE", baseline):
                report = deployer.deploy(root, binaries, root / "report.json", lambda: None, verify)
            backup = Path(report["backup"])
            for name, data in before.items():
                self.assertEqual((backup / name).read_bytes(), data)
            self.assertEqual((backup / "BL1GOTYVR.log").read_text(), "preserve log")
            self.assertEqual((binaries / "BL1GOTYVR.log").read_text(), "preserve log")
            self.assertEqual((binaries / "BL1GOTYVR.dll").read_bytes(), candidate.read_bytes())
            self.assertTrue(report["proxy_and_complete_ini_unchanged"])
            self.assertFalse(report["physical_scopes_deployed"])
            self.assertFalse(report["default_enabled"])
            self.assertTrue(report["candidate_identity_verified"])

    def test_unknown_baseline_is_not_moved_or_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binaries, candidate, baseline, verify = self.fixture(root)
            with self.assertRaises(ValueError):
                deployer.deploy(root, binaries, root / "report.json", lambda: None, verify)
            self.assertFalse(any(path.is_dir() for path in binaries.iterdir()))

    def test_running_game_rejected_before_any_backup_or_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binaries, candidate, baseline, verify = self.fixture(root)
            before = sorted(path.name for path in binaries.iterdir())
            with self.assertRaisesRegex(ValueError, "game open"):
                deployer.deploy(root, binaries, root / "report.json", mock.Mock(side_effect=ValueError("game open")), verify)
            self.assertEqual(sorted(path.name for path in binaries.iterdir()), before)

    def test_exact_previous_report_allows_only_its_verified_candidate_upgrade(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binaries, candidate, baseline, verify = self.fixture(root)
            with mock.patch.object(deployer, "BASELINE", baseline):
                first = deployer.deploy(root, binaries, root / "first.json", lambda: None, verify)
                approved = deployer.baseline_from_report(root / "first.json", deployer.digest(root / "first.json"))
                second = deployer.deploy(root, binaries, root / "second.json", lambda: None, verify, approved)
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    deployer.baseline_from_report(root / "first.json", "0" * 64)
            self.assertEqual((Path(second["backup"]) / "BL1GOTYVR.dll").read_bytes(), candidate.read_bytes())
            self.assertNotEqual(first["backup"], second["backup"])

    def test_concurrent_config_change_is_preserved_not_reverted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binaries, candidate, baseline, verify = self.fixture(root)
            calls = 0
            def check():
                nonlocal calls
                calls += 1
                if calls == 2:
                    (binaries / "BL1GOTYVR.ini").write_bytes(b"new-user-settings")
            with mock.patch.object(deployer, "BASELINE", baseline), self.assertRaisesRegex(ValueError, "concurrently"):
                deployer.deploy(root, binaries, root / "report.json", check, verify)
            self.assertEqual((binaries / "BL1GOTYVR.ini").read_bytes(), b"new-user-settings")
            self.assertEqual(deployer.digest(binaries / "BL1GOTYVR.dll"), baseline["BL1GOTYVR.dll"])


if __name__ == "__main__":
    unittest.main()
