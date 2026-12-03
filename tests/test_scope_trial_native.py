"""Module-only dispatch nomination tests; no game or native SDK is opened."""

import struct
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    from inspect_ue3_capture_native import Layout
    from inspect_scope_trial_native import nominate_tables, collect_tables, collect_leaf_windows
finally:
    sys.path.pop(0)


class TrialNativeTests(unittest.TestCase):
    def layout(self):
        layout = Layout(0x180000000, 0x10000, [(0x1000, 0x2000)], [(0x1000, 0x1020)])
        layout.readonly_data_ranges = ((0x8000, 0x9000),)
        return layout

    def trial(self, addresses, stable=True):
        raw = bytearray(256)
        for offset, address in addresses:
            struct.pack_into("<Q", raw, offset, address)
        return {"evidence": {"opaque_resource_address": "0x100000",
                             "resource_pointer_windows": {"windows": [{"address": "0x100000", "depth": 0,
                                 "bytes": 256, "same_on_second_read": stable, "raw_hex": raw.hex()}]}}}

    def test_only_retained_readonly_module_candidates_are_nominated(self):
        trial = self.trial([(0, 0x180008000), (8, 0x180001000), (16, 0x100000), (24, 0x180008ff0)])
        self.assertEqual([row["address"] for row in nominate_tables(trial, self.layout())], ["0x180008000"])

    def test_unstable_and_oversized_candidate_sets_rejected(self):
        with self.assertRaises(ValueError):
            nominate_tables(self.trial([(0, 0x180008000)], False), self.layout())
        with self.assertRaises(ValueError):
            nominate_tables(self.trial([(i * 8, 0x180008000 + i * 64) for i in range(4)]), self.layout())

    def test_four_byte_packed_secondary_candidate_is_retained(self):
        trial = self.trial([(0, 0x180008000), (0x64, 0x180008080), (0x7c, 0x180008100)])
        self.assertEqual([row["source_offset"] for row in nominate_tables(trial, self.layout())], [0, 0x64, 0x7c])

    def test_table_collection_never_follows_heap_or_noncode_entries(self):
        calls = []
        def read(address, size):
            calls.append((address, size))
            self.assertEqual(address, 0x180008000)
            return struct.pack("<8Q", 0x180001000, 0x100000, 0x180008000, 0, 0, 0, 0, 0)
        tables, roots = collect_tables(read, self.layout(), [{"label": "candidate", "address": "0x180008000"}])
        self.assertEqual(len(roots), 1)
        self.assertEqual(len(calls), 2)

    def test_leaf_windows_are_not_promoted_to_full_functions(self):
        calls = []
        def read(address, size):
            calls.append((address, size))
            return b"\xc3" + bytes(63)
        roots = [{"label": "unwind", "address": "0x180001000"},
                 {"label": "leaf", "address": "0x180001100"}]
        result = collect_leaf_windows(read, self.layout(), roots)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["coverage"], "opaque_executable_window_not_verified_function_extent")
        self.assertTrue(all(address == 0x180001100 and size == 64 for address, size in calls))


if __name__ == "__main__":
    unittest.main()
