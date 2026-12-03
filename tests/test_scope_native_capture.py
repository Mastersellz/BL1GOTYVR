"""Synthetic native-memory snapshots. Never opens a process or game file."""

import importlib.util
from pathlib import Path
import sys
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    "capture_native_test_module", Path(__file__).resolve().parents[1] / "tools" / "inspect_ue3_capture_native.py")
native = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = native
SPEC.loader.exec_module(native)

BASE = 0x180000000


def root(rva=0x1000, label="SetView"):
    return {"label": label, "address": hex(BASE + rva)}


def no_flows(code, address):
    return {"complete_linear_decode": True, "instruction_count": 1, "flows": []}


class SnapshotTests(unittest.TestCase):
    def layout(self, functions=((0x1000, 0x1002), (0x2000, 0x2002)), disk_read=None):
        return native.Layout(BASE, 0x10000, [(0x1000, 0x3000)], functions, disk_read)

    def test_captures_exact_body_twice_and_records_disk_difference_without_attribution(self):
        read = mock.Mock(return_value=b"\x90\xc3")
        report = native.snapshot_graph(read, self.layout(disk_read=lambda rva, size: b"\x00\x00"),
                                       [root()], decoder=no_flows)
        entry = report["functions"][0]
        self.assertEqual(entry["runtime_hex"], "90c3")
        self.assertFalse(entry["runtime_matches_disk"])
        self.assertEqual(read.call_args_list, [mock.call(BASE + 0x1000, 2)] * 2)
        self.assertEqual(report["code_bytes_read"], 4)
        self.assertEqual(entry["status"], "captured")

    def test_mid_function_address_is_never_read(self):
        read = mock.Mock()
        report = native.snapshot_graph(read, self.layout(), [root(0x1001)], decoder=no_flows)
        read.assert_not_called()
        self.assertEqual(report["functions"][0]["status"], "unvalidated")

    def test_function_outside_executable_section_is_never_read(self):
        read = mock.Mock()
        layout = native.Layout(BASE, 0x10000, [(0x2000, 0x3000)], [(0x1000, 0x1002)])
        native.snapshot_graph(read, layout, [root()], decoder=no_flows)
        read.assert_not_called()

    def test_oversized_body_is_rejected_not_clipped(self):
        read = mock.Mock()
        report = native.snapshot_graph(read, self.layout(), [root()],
                                       native.Budget(max_function_bytes=1), no_flows)
        read.assert_not_called()
        self.assertEqual(report["functions"][0]["status"], "byte_budget_rejected_not_clipped")

    def test_total_byte_budget_applies_to_unreadable_ranges_too(self):
        read = mock.Mock(return_value=None)
        report = native.snapshot_graph(read, self.layout(), [root(), root(0x2000)],
                                       native.Budget(max_total_bytes=2), no_flows)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(report["charged_unique_bytes"], 2)
        self.assertEqual(report["functions"][1]["status"], "byte_budget_rejected_not_clipped")

    def test_changing_code_is_not_followed_or_published_as_stable(self):
        read = mock.Mock(side_effect=[b"aa", b"bb"])
        decoder = mock.Mock()
        report = native.snapshot_graph(read, self.layout(), [root()], decoder=decoder)
        decoder.assert_not_called()
        self.assertEqual(report["functions"][0]["status"], "code_changed_during_sample")
        self.assertNotIn("runtime_hex", report["functions"][0])

    def test_short_read_is_rejected(self):
        read = mock.Mock(return_value=b"a")
        report = native.snapshot_graph(read, self.layout(), [root()], decoder=no_flows)
        self.assertEqual(report["functions"][0]["status"], "unvalidated")

    def test_duplicate_roots_do_not_repeat_body_reads(self):
        read = mock.Mock(return_value=b"aa")
        report = native.snapshot_graph(read, self.layout(), [root(), root(label="Alias")], decoder=no_flows)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(len(report["functions"]), 1)
        self.assertTrue(all(r["status"] == "captured" for r in report["roots"]))

    def test_direct_in_module_callee_is_followed_with_bounded_depth(self):
        def flows(code, address):
            return {"complete_linear_decode": True, "flows": [
                {"source": hex(address), "target": hex(BASE + 0x2000), "kind": "call", "operand": "synthetic"}]}
        report = native.snapshot_graph(lambda a, n: b"aa", self.layout(), [root()],
                                       native.Budget(max_depth=1), flows)
        self.assertEqual([f["depth"] for f in report["functions"]], [0, 1])
        self.assertEqual(report["functions"][1]["decode"]["flows"][0]["follow_status"], "depth_limit")

    def test_external_and_indirect_targets_are_not_dereferenced(self):
        def flows(code, address):
            return {"complete_linear_decode": True, "flows": [
                {"target": "0x7ff000001234", "kind": "call"}, {"target": None, "kind": "call"}]}
        read = mock.Mock(return_value=b"aa")
        report = native.snapshot_graph(read, self.layout(), [root()], decoder=flows)
        self.assertEqual(read.call_count, 2)
        statuses = [f["follow_status"] for f in report["functions"][0]["decode"]["flows"]]
        self.assertEqual(statuses, ["outside_scope_or_unvalidated_entry", "indirect_target_unresolved"])

    def test_partial_linear_decode_does_not_follow_calls(self):
        def flows(code, address):
            return {"complete_linear_decode": False, "flows": [{"target": hex(BASE + 0x2000), "kind": "call"}]}
        report = native.snapshot_graph(lambda a, n: b"aa", self.layout(), [root()], decoder=flows)
        self.assertEqual(len(report["functions"]), 1)
        self.assertEqual(report["functions"][0]["decode"]["flows"][0]["follow_status"], "partial_decode_not_followed")

    def test_function_budget_keeps_other_root_explicitly_pending(self):
        report = native.snapshot_graph(lambda a, n: b"aa", self.layout(), [root(), root(0x2000)],
                                       native.Budget(max_functions=1), no_flows)
        self.assertEqual(report["roots"][1]["status"], "function_budget_pending")
        self.assertEqual(report["pending_addresses"], [hex(BASE + 0x2000)])

    def test_cross_extent_branch_captures_containing_range_not_a_mid_function_slice(self):
        def flows(code, address):
            return {"complete_linear_decode": True, "flows": ([
                {"target": hex(BASE + 0x2001), "kind": "branch"}] if address == BASE + 0x1000 else [])}
        read = mock.Mock(return_value=b"aa")
        report = native.snapshot_graph(read, self.layout(), [root()], native.Budget(max_depth=0), flows)
        self.assertEqual([entry["depth"] for entry in report["functions"]], [0, 0])
        self.assertEqual(read.call_args_list[-1], mock.call(BASE + 0x2000, 2))

    def test_fallthrough_fragment_is_followed_without_increasing_call_depth(self):
        layout = self.layout(((0x1000, 0x1002), (0x1002, 0x1004)))
        def flows(code, address):
            return {"complete_linear_decode": True, "flows": ([
                {"target": hex(BASE + 0x1002), "kind": "fallthrough"}] if address == BASE + 0x1000 else [])}
        report = native.snapshot_graph(lambda a,n: b"aa", layout, [root()], native.Budget(max_depth=0), flows)
        self.assertEqual(len(report["functions"]), 2)
        self.assertTrue(all(entry["depth"] == 0 for entry in report["functions"]))

    def test_invalid_budgets_and_overlapping_unwind_ranges_fail_closed(self):
        for budget in (native.Budget(max_depth=4), native.Budget(max_functions=True), native.Budget(max_total_bytes=0)):
            with self.assertRaises(ValueError):
                budget.validate()
        with self.assertRaises(ValueError):
            self.layout(((0x1000, 0x1004), (0x1002, 0x1006)))

    def test_header_read_covers_section_table_beyond_declared_header_size(self):
        self.assertEqual(native.header_read_size(1024, 400, 240, 10), 1064)
        self.assertEqual(native.header_read_size(4096, 400, 240, 10), 4096)

    def test_header_budget_rejects_unbounded_section_metadata(self):
        for values in ((1024, 400, 240, 100000), (1024, 65535, 240, 10), (0, 400, 240, 10)):
            with self.assertRaises(ValueError):
                native.header_read_size(*values)

    def test_only_zero_bind_descriptor_beyond_declared_headers_is_admitted(self):
        text = {"name": ".text", "header_offset": 664, "rva": 4096}
        tail = {"name": ".bind", "header_offset": 1024, "rva": 0x2926000}
        disk = {"core": (1, 2, 3), "headers_size": 1024, "sections": [text, tail]}
        live = {"core": (1, 2, 3), "headers_size": 1024, "sections": [text]}
        report = native.validate_header_sections(disk, live, bytes(1064))
        self.assertEqual(report["unobserved_disk_sections_excluded"], [".bind"])

    def test_section_exemption_never_accepts_other_differences(self):
        import copy
        disk = {"core": (1, 2, 3), "headers_size": 1024, "sections": [
            {"name": ".text", "header_offset": 664}, {"name": ".bind", "header_offset": 1024}]}
        live = {"core": (1, 2, 3), "headers_size": 1024, "sections": [dict(disk["sections"][0])]}
        for kind in ("core", "mapped_section", "different_missing_name", "inside_headers", "nonzero_tail"):
            with self.subTest(kind=kind):
                d, l, header = copy.deepcopy(disk), copy.deepcopy(live), bytearray(1064)
                if kind == "core": l["core"] = (9, 2, 3)
                if kind == "mapped_section": l["sections"][0]["name"] = ".other"
                if kind == "different_missing_name": d["sections"][-1]["name"] = ".code"
                if kind == "inside_headers": d["sections"][-1]["header_offset"] = 1000
                if kind == "nonzero_tail": header[1024] = 1
                with self.assertRaises(ValueError):
                    native.validate_header_sections(d, l, header)


@unittest.skipUnless(importlib.util.find_spec("capstone"), "optional offline Capstone dependency is unavailable")
class DecoderTests(unittest.TestCase):
    def test_direct_call_operand_preserves_target(self):
        decoded = native.decode_flows(bytes.fromhex("e80b000000c3"), BASE + 0x1000)
        self.assertTrue(decoded["complete_linear_decode"])
        self.assertEqual(decoded["flows"][0]["target"], hex(BASE + 0x1010))

    def test_indirect_call_stays_unresolved(self):
        decoded = native.decode_flows(bytes.fromhex("ffd0c3"), BASE + 0x1000)
        self.assertIsNone(decoded["flows"][0]["target"])

    def test_local_jump_is_not_treated_as_another_function(self):
        decoded = native.decode_flows(bytes.fromhex("eb0190c3"), BASE + 0x1000)
        self.assertEqual(decoded["flows"], [])

    def test_incomplete_instruction_is_explicit(self):
        decoded = native.decode_flows(bytes.fromhex("90e8"), BASE + 0x1000)
        self.assertFalse(decoded["complete_linear_decode"])

    def test_external_conditional_branch_and_fallthrough_are_retained(self):
        decoded = native.decode_flows(bytes.fromhex("7402"), BASE + 0x1000)
        self.assertEqual([flow["kind"] for flow in decoded["flows"]], ["branch", "fallthrough"])
        self.assertEqual([flow["target"] for flow in decoded["flows"]], [hex(BASE + 0x1004), hex(BASE + 0x1002)])


if __name__ == "__main__":
    unittest.main()
