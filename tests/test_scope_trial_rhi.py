"""Offline instruction operand extraction, no process or renderer access."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    from inspect_scope_trial_rhi import wrapper_global
finally:
    sys.path.pop(0)


class TrialRhiTests(unittest.TestCase):
    def test_rip_relative_rcx_pointer_has_exact_instruction_end(self):
        self.assertEqual(wrapper_global(bytes.fromhex("488b0d10000000c3"), 0x180001000), 0x180001017)

    def test_missing_or_ambiguous_global_is_rejected(self):
        for code in ("c3", "488b0d10000000488b0d20000000c3", "488b0d"):
            with self.subTest(code=code), self.assertRaises(ValueError):
                wrapper_global(bytes.fromhex(code), 0x180001000)


if __name__ == "__main__":
    unittest.main()
