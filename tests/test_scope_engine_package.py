"""Synthetic offline package fixtures; no game files, handles or LZO required."""

import importlib.util
from pathlib import Path
import struct
import unittest


SPEC = importlib.util.spec_from_file_location(
    "engine_package", Path(__file__).resolve().parents[1] / "tools" / "inspect_ue3_engine_package.py")
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)


def name(index):
    return struct.pack("<ii", index, 0)


def small_package():
    p = engine.Package.__new__(engine.Package)
    p.names = ["None", "Flag", "BoolProperty", "Rate", "FloatProperty", "Mode", "ByteProperty", "EKind", "Choice", "DoThing"]
    p.imports = [{"name": "Object", "outer": -3}, {"name": "Function", "outer": -3},
                 {"name": "Core", "outer": 0}, {"name": "FloatProperty", "outer": -3}]
    p.exports = []
    return p


def serialized_default(tags):
    p = small_package()
    p.image = struct.pack("<i", 17) + tags + name(0)
    return p, {"serial_offset": 0, "serial_size": len(p.image)}


def chunked_fixture():
    # One identity-decoded 4-byte block. The injected decompressor is a fake,
    # so these tests verify container bounds, not a real codec implementation.
    raw = bytearray(121)
    struct.pack_into("<IHHii", raw, 0, engine.MAGIC, 594, 58, 113, 5)
    raw[16:21] = b"None\0"
    struct.pack_into("<I6iii", raw, 21, 0, 1, 113, 1, 115, 1, 114, 117, 0)
    struct.pack_into("<i3i4I", raw, 73, 1, 1, 1, 1, 1, 1, 2, 1)
    struct.pack_into("<4I", raw, 105, 113, 4, 121, 28)
    raw.extend(struct.pack("<6I", engine.MAGIC, 4, 4, 4, 4, 4) + b"abcd")
    return raw


class ContainerTests(unittest.TestCase):
    def test_one_block_exact_reconstruction(self):
        raw = chunked_fixture()
        image, summary = engine.decompress_image(bytes(raw), lambda data, size: data)
        self.assertEqual(image[113:], b"abcd")
        self.assertEqual(summary["compression"], 2)

    def test_truncated_chunk_is_rejected(self):
        with self.assertRaises(ValueError):
            engine.decompress_image(bytes(chunked_fixture()[:-1]), lambda data, size: data)

    def test_wrong_codec_output_size_is_rejected(self):
        with self.assertRaises(ValueError):
            engine.decompress_image(bytes(chunked_fixture()), lambda data, size: b"x")

    def test_wrong_version_is_rejected_before_codec(self):
        raw = chunked_fixture()
        struct.pack_into("<H", raw, 4, 595)
        with self.assertRaises(ValueError):
            engine.decompress_image(bytes(raw), lambda *args: self.fail("codec called"))

    def test_wrong_chunk_totals_are_rejected(self):
        raw = chunked_fixture()
        struct.pack_into("<I", raw, 121 + 8, 5)
        with self.assertRaises(ValueError):
            engine.decompress_image(bytes(raw), lambda *args: self.fail("codec called"))

    def test_excessive_block_count_is_rejected_before_table_allocation(self):
        raw = chunked_fixture()
        struct.pack_into("<I", raw, 105 + 4, 2048)
        struct.pack_into("<I", raw, 121 + 4, 1)
        struct.pack_into("<I", raw, 121 + 12, 2048)
        with self.assertRaisesRegex(ValueError, "block count"):
            engine.decompress_image(bytes(raw), lambda *args: self.fail("codec called"))

    def test_bad_name_string_terminator_is_rejected(self):
        with self.assertRaises(ValueError):
            engine.Cursor(struct.pack("<i", 3) + b"abc").string()


class DefaultTagTests(unittest.TestCase):
    def test_bool_header_is_four_bytes_and_next_tag_remains_aligned(self):
        tags = name(1) + name(2) + struct.pack("<iiI", 0, 0, 1)
        tags += name(3) + name(4) + struct.pack("<iif", 4, 0, 30.)
        p, entry = serialized_default(tags)
        report = p.default_properties(entry)
        self.assertEqual([f["value"] for f in report["properties"]], [True, 30.])
        self.assertEqual(report["remaining_serial_bytes"], 0)

    def test_enum_name_header_and_name_value_are_distinct(self):
        tags = name(5) + name(6) + struct.pack("<ii", 8, 0) + name(7) + name(8)
        p, entry = serialized_default(tags)
        field = p.default_properties(entry)["properties"][0]
        self.assertEqual((field["enum"], field["value"]), ("EKind", "Choice"))

    def test_non_boolean_tag_value_is_rejected(self):
        p, entry = serialized_default(name(1) + name(2) + struct.pack("<iiI", 0, 0, 2))
        with self.assertRaises(ValueError):
            p.default_properties(entry)

    def test_duplicate_default_property_is_rejected(self):
        tag = name(1) + name(2) + struct.pack("<iiI", 0, 0, 1)
        p, entry = serialized_default(tag + tag)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            p.default_properties(entry)

    def test_payload_cannot_cross_export_extent(self):
        p, entry = serialized_default(name(3) + name(4) + struct.pack("<ii", 1024, 0))
        with self.assertRaises(ValueError):
            p.default_properties(entry)

    def test_cyclic_outer_is_rejected(self):
        p = small_package()
        p.exports = [{"name": "Cycle", "outer": 1}]
        with self.assertRaises(ValueError):
            p.path(1)


class ClassPrefixTests(unittest.TestCase):
    def fixture(self):
        p = small_package()
        p.image = struct.pack("<10iIHII", 42, 0, -1, 0, 2, 0, -1, -1, 0, 0,
                              0, 0xFFFF, 2, 1)
        p.image += name(9) + struct.pack("<iIi", 2, 0x81, -1)
        entry = {"name": "Test", "class_index": 0, "super_index": -1,
                 "serial_offset": 0, "serial_size": len(p.image), "outer": 0}
        p.exports = [entry, {"name": "DoThing", "class_index": -2, "outer": 1}]
        return p, entry

    def test_cross_linked_native_abstract_prefix(self):
        p, entry = self.fixture()
        report = p.class_prefix(entry, 1)
        self.assertTrue(report["abstract_bit"])
        self.assertEqual(report["net_index"], 42, "NetIndex is not the export-table index")
        self.assertEqual(report["functions"][0]["name"], "DoThing")

    def test_super_mismatch_is_rejected(self):
        p, entry = self.fixture()
        entry["super_index"] = 0
        with self.assertRaises(ValueError):
            p.class_prefix(entry, 1)

    def test_foreign_function_owner_is_rejected(self):
        p, entry = self.fixture()
        p.exports[1]["outer"] = 2
        with self.assertRaises(ValueError):
            p.class_prefix(entry, 1)


class FunctionTests(unittest.TestCase):
    def fixture(self):
        p = small_package()
        prefix = struct.pack("<i", 100) + name(0)
        prefix += struct.pack("<9i", 0, 0, 0, 2, 0, -1, -1, 1, 1)
        function = prefix + b"\x53" + struct.pack("<HBI", 0, 0, 0x20401) + name(9)
        descriptor = struct.pack("<i", 101) + name(0) + struct.pack("<iiQ", 0, 1, 0x90) + bytes(20)
        p.image = function + descriptor
        entry = {"name": "DoThing", "class_index": -2, "super_index": 0, "outer": 0,
                 "serial_offset": 0, "serial_size": len(function)}
        p.exports = [entry, {"name": "NewRate", "class_index": -4, "outer": 1,
                            "serial_offset": len(function), "serial_size": len(descriptor)}]
        return p, entry

    def test_native_signature_is_read_without_executing_script(self):
        p, entry = self.fixture()
        report = p.function_record(entry, 1)
        self.assertTrue(report["native"])
        self.assertEqual(report["script_hex_not_executed"], "53")
        self.assertTrue(report["parameters_child_chain_order_not_call_order"][0]["optional"])

    def test_foreign_parameter_owner_is_rejected(self):
        p, entry = self.fixture()
        p.exports[1]["outer"] = 2
        with self.assertRaises(ValueError):
            p.function_record(entry, 1)

    def test_cyclic_parameter_chain_is_rejected(self):
        p, entry = self.fixture()
        raw = bytearray(p.image)
        struct.pack_into("<i", raw, p.exports[1]["serial_offset"] + 12, 2)
        p.image = bytes(raw)
        with self.assertRaises(ValueError):
            p.function_record(entry, 1)


if __name__ == "__main__":
    unittest.main()
