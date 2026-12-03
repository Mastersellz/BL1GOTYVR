"""Tri-state native query remains conservative AFTER independent local caller validation."""
import unittest
from native_bridge import NativeBridge


class ReloadQueryTests(unittest.TestCase):
    def test_unknown_native_identity_is_not_interpreted_as_manual_mode_disabled(self):
        bridge=object.__new__(NativeBridge)
        bridge._block_reload=lambda weapon:-1
        self.assertTrue(bridge.block_reload(0x10000))

    def test_explicit_mode_off_or_known_foreign_identity_remains_false(self):
        bridge=object.__new__(NativeBridge)
        bridge._block_reload=lambda weapon:0
        self.assertFalse(bridge.block_reload(0x10000))

    def test_positive_local_suppression_stays_true(self):
        bridge=object.__new__(NativeBridge)
        bridge._block_reload=lambda weapon:1
        self.assertTrue(bridge.block_reload(0x10000))


if __name__=='__main__':unittest.main()
