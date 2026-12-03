"""Instruction-derived handle-window parsing, no game/renderer access."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    from inspect_scope_trial_resource import decode_native_wrapper
finally:
    sys.path.pop(0)


class TrialResourceTests(unittest.TestCase):
    def test_four_byte_packed_members_and_dimensions(self):
        raw = bytearray(0x120)
        struct.pack_into("<Q", raw, 0, 0x180008000)
        struct.pack_into("<Q", raw, 0x14, 0x12340000)
        struct.pack_into("<Q", raw, 0x1c, 0x12345000)
        struct.pack_into("<II", raw, 0x108, 256, 256)
        struct.pack_into("<I", raw, 0x11c, 2)
        fields = decode_native_wrapper(raw)
        self.assertEqual(fields["native_texture_output_candidate_NOT_validated_COM"], "0x12345000")
        self.assertEqual((fields["width"], fields["height"]), (256, 256))
        self.assertEqual(fields["format_engine_enum_not_DXGI"], 2)

    def test_truncated_or_extra_windows_rejected(self):
        for size in (0, 0x11f, 0x121):
            with self.assertRaises(ValueError):
                decode_native_wrapper(bytes(size))


if __name__ == "__main__":
    unittest.main()
