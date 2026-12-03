"""Offline sparse carrier verification; never executes or loads generated PE."""

from pathlib import Path
import sys
import unittest
import pefile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    from build_scope_analysis_carrier import build_image
finally:
    sys.path.pop(0)


class AnalysisCarrierTests(unittest.TestCase):
    def test_original_relative_ranges_and_zero_entry_point(self):
        ranges = [(0x1000, b"\x48\x89\xc8\xc3", "code_extent"),
                  (0x9004, b"\x80\x00\x00\x00", "candidate_table_data")]
        image, observed, sections = build_image(0x180000000, ranges)
        pe = pefile.PE(data=image)
        try:
            self.assertEqual(pe.OPTIONAL_HEADER.AddressOfEntryPoint, 0)
            self.assertEqual(pe.OPTIONAL_HEADER.ImageBase, 0x180000000)
            for rva, data, kind in ranges:
                self.assertEqual(pe.get_data(rva, len(data)), data)
            self.assertEqual(observed, 8)
            self.assertEqual(sections, 3)
            self.assertEqual(pe.DIRECTORY_ENTRY_EXPORT.symbols[0].address, 0x1000)
        finally:
            pe.close()

    def test_conflicting_samples_are_not_silently_overwritten(self):
        with self.assertRaisesRegex(ValueError, "disagree"):
            build_image(0x180000000, [(0x1000, b"\xc3", "code_extent"), (0x1000, b"\xcc", "code_extent")])

    def test_repeated_equal_bytes_do_not_inflate_observation_count(self):
        data = [(0x1000, b"\xc3", "code_extent")] * 2
        self.assertEqual(build_image(0x180000000, data)[1], 1)


if __name__ == "__main__":
    unittest.main()
