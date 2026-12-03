"""Observer parsing/window bounds only. No game/log/SDK process is opened."""

import sys
from pathlib import Path
import struct
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import watch_scope_capture_trial as observer
finally:
    sys.path.pop(0)


class ObserverTests(unittest.TestCase):
    def test_accepts_sdk_json_and_literal_status_without_eval(self):
        self.assertEqual(observer.parse_status('[ScopeComponentDiagnostic] {"allocation_attempted": false}'),
                         {"allocation_attempted": False})
        self.assertEqual(observer.parse_status("[ScopeCaptureProbe] {'allocation_attempted': True}"),
                         {"allocation_attempted": True})

    def test_expression_and_oversized_status_are_rejected(self):
        self.assertIsNone(observer.parse_status("[ScopeCaptureProbe] {'allocation_attempted': dangerous()}"))
        self.assertIsNone(observer.parse_status("[ScopeCaptureProbe] {" + "x" * 40000))

    def test_latest_status_ignores_non_status_lifecycle_notices(self):
        raw = b"[ScopeCaptureProbe] {'allocation_attempted': False}\n[ScopeComponentDiagnostic] Request finished\n"
        self.assertEqual(observer.latest_status(raw), {"allocation_attempted": False})

    def test_pointer_filter_rejects_bool_float_bits_and_unaligned_values(self):
        for value in (True, 2., 0, 0x12345, 0x3F80000000000000):
            self.assertFalse(observer.heap_pointer(value))
        self.assertTrue(observer.heap_pointer(0x12340000))

    def test_opaque_pointer_traversal_is_bounded_and_never_calls_candidates(self):
        calls = []
        def read(address, size):
            calls.append((address, size))
            return b"".join(struct.pack("<Q", address + 0x100 + i * 0x100) for i in range(32))
        result = observer.opaque_windows(read, 0x12340000, 0x180000000, 0x10000)
        self.assertEqual(len(result["windows"]), 12)
        self.assertTrue(all(size == 256 for address, size in calls))
        self.assertTrue(all(row["depth"] <= 2 for row in result["windows"]))


if __name__ == "__main__":
    unittest.main()
