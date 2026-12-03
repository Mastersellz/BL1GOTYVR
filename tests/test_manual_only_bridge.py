"""Exercise real bridge constructor with fake exports; never loads the VR DLL."""
import ctypes
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "experiments" / "physical_grenades" / "native_bridge.py"
spec = importlib.util.spec_from_file_location("manual_pairing_bridge_test", SOURCE)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class ManualOnlyBridgeTests(unittest.TestCase):
    def construct(self, contract):
        def lookup(module, name):
            self.assertEqual(module, 123)
            if name == b"BL1VRManualOnlyReloadContract":
                return None if contract is None else lambda: contract
            return lambda *args: 1
        self.api = SimpleNamespace(GetModuleHandleW=Mock(return_value=123), GetProcAddress=Mock(side_effect=lookup))
        # No ctypes callback or kernel32 function is ever invoked.
        with patch.object(ctypes, "WinDLL", return_value=self.api, create=True), \
                patch.object(ctypes, "CFUNCTYPE", side_effect=lambda *types: lambda address: address):
            return bridge.NativeBridge()

    def test_matching_contract_binds_remaining_exports(self):
        native = self.construct(1)
        self.assertTrue(native.block_reload(0x10000))
        self.assertEqual(self.api.GetProcAddress.call_args_list[0].args[1], b"BL1VRManualOnlyReloadContract")
        self.assertEqual(self.api.GetModuleHandleW.call_args.args, ("BL1GOTYVR.dll",))

    def test_old_native_without_contract_is_rejected_before_other_exports(self):
        with self.assertRaisesRegex(RuntimeError, "BL1VRManualOnlyReloadContract"):
            self.construct(None)
        self.assertEqual(self.api.GetProcAddress.call_count, 1)

    def test_wrong_policy_is_rejected_before_other_exports(self):
        for value in (0, 2, -1):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "contract mismatch"):
                self.construct(value)
            self.assertEqual(self.api.GetProcAddress.call_count, 1)


if __name__ == "__main__":
    unittest.main()
