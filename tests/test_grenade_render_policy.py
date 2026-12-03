"""Synthetic enum serialization tests; no process or game package is opened."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from inspect_grenade_render_policy import depth_property_record, enum_record
from inspect_ue3_engine_package import Package


def fixture():
    package = Package.__new__(Package)
    package.names = ["None", "SDPG_UnrealEdBackground", "SDPG_World", "SDPG_Foreground"]
    package.imports = [{"name": "Enum", "outer": -2}, {"name": "Core", "outer": 0}]
    package.image = struct.pack("<iiiii", 0, 0, 0, 0, 3) + b"".join(
        struct.pack("<ii", index, 0) for index in (1, 2, 3))
    package.exports = [{"name": "ESceneDepthPriorityGroup", "outer": 2, "class_index": -1,
                        "serial_offset": 0, "serial_size": len(package.image)},
                       {"name": "Scene", "outer": 0}]
    return package


class EnumTests(unittest.TestCase):
    def test_serial_order_not_name_table_order_sets_values(self):
        package = fixture()
        result = enum_record(package)
        self.assertEqual(result["members"], {"SDPG_UnrealEdBackground": 0, "SDPG_World": 1, "SDPG_Foreground": 2})
        package.image = package.image[:20] + b"".join(struct.pack("<ii", i, 0) for i in (2, 1, 3))
        self.assertEqual(enum_record(package)["members"]["SDPG_World"], 0)

    def test_truncated_or_extra_payload_is_rejected(self):
        for delta in (-1, 1):
            with self.subTest(delta=delta):
                package = fixture()
                package.image += b"x"
                package.exports[0]["serial_size"] += delta
                with self.assertRaises(ValueError):
                    enum_record(package)

    def test_wrong_export_class_is_rejected(self):
        package = fixture()
        package.imports[0]["name"] = "ByteProperty"
        with self.assertRaises(ValueError):
            enum_record(package)

    def test_duplicate_members_are_rejected(self):
        package = fixture()
        package.image = package.image[:-8] + struct.pack("<ii", 2, 0)
        with self.assertRaises(ValueError):
            enum_record(package)

    def test_missing_world_member_is_rejected(self):
        package = fixture()
        package.names[2] = "SDPG_Unknown"
        with self.assertRaises(ValueError):
            enum_record(package)

    def property_fixture(self, reference=1):
        package = fixture()
        package.imports.append({"name": "ByteProperty", "outer": -2})
        payload = struct.pack("<iiiii", 0, 0, 0, 0, 1) + bytes(28) + struct.pack("<i", reference)
        package.exports += [{"name": "DepthPriorityGroup", "outer": 4, "class_index": -3,
                             "serial_offset": len(package.image), "serial_size": len(payload)},
                            {"name": "PrimitiveComponent", "outer": 0}]
        package.image += payload
        return package

    def test_byte_property_links_to_exact_enum_export(self):
        result = depth_property_record(self.property_fixture(), 1)
        self.assertEqual(result["enum_export_index"], 1)
        self.assertEqual(result["enum_package_table_path"], "Scene.ESceneDepthPriorityGroup")

    def test_missing_or_wrong_property_enum_reference_is_rejected(self):
        for reference in (0, 2):
            with self.subTest(reference=reference), self.assertRaises(ValueError):
                depth_property_record(self.property_fixture(reference), 1)


if __name__ == "__main__":
    unittest.main()
