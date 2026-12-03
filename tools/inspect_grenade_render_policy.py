"""Pinned offline depth-group evidence; never opens a process or executes UE code."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from inspect_ue3_engine_package import Cursor, ENGINE_SHA256, MAX_IMAGE, Package, decompress_image


def enum_record(package):
    matches = [(index, entry) for index, entry in enumerate(package.exports, 1)
               if package.path(index) == "Scene.ESceneDepthPriorityGroup"]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous scene-depth enum")
    index, entry = matches[0]
    if package.path(entry["class_index"]) != "Core.Enum":
        raise ValueError("Scene-depth export is not an Enum")
    cursor = Cursor(package.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
    cursor.i32()  # Serialized UObject net index.
    if package.fname(cursor) != "None":
        raise ValueError("Unexpected enum default-property prefix")
    next_field = cursor.i32()
    if next_field:
        package.entry(next_field)  # Validate the serialized UField link, never dereference it live.
    count = cursor.i32()
    if not 1 <= count <= 32 or cursor.end - cursor.offset != count * 8:
        raise ValueError("Unsupported enum name extent")
    names = [package.fname(cursor) for _ in range(count)]
    if len(set(names)) != count or not {"SDPG_World", "SDPG_UnrealEdBackground", "SDPG_Foreground"} <= set(names):
        raise ValueError("Unexpected scene-depth enum members")
    return {"package_table_path_not_runtime_object_path": "Engine." + package.path(index), "export_index": index,
            "serial_offset_in_reconstructed_image": entry["serial_offset"],
            "serial_size": entry["serial_size"],
            "raw_hex": package.image[entry["serial_offset"]:cursor.end].hex(),
            "members": dict(zip(names, range(count)))}


def depth_property_record(package, expected_enum_index):
    matches = [entry for index, entry in enumerate(package.exports, 1)
               if package.path(index) == "PrimitiveComponent.DepthPriorityGroup"]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous depth-group property")
    entry = matches[0]
    if entry["serial_size"] != 52 or package.path(entry["class_index"]) != "Core.ByteProperty":
        raise ValueError("Unsupported depth-group property descriptor")
    cursor = Cursor(package.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
    cursor.i32()
    if package.fname(cursor) != "None":
        raise ValueError("Unexpected property default prefix")
    cursor.i32()  # UField link; no runtime pointer access.
    if cursor.i32() != 1:
        raise ValueError("Unsupported property dimension")
    cursor.take(28)  # Property flags and other serialized metadata, not a runtime ABI.
    enum_index = cursor.i32()
    if enum_index != expected_enum_index:
        raise ValueError("Depth-group property does not reference the scene-depth enum")
    return {"package_table_path_not_runtime_object_path": "Engine.PrimitiveComponent.DepthPriorityGroup",
            "class": "Core.ByteProperty", "enum_export_index": enum_index,
            "enum_package_table_path": package.path(enum_index),
            "serial_offset_in_reconstructed_image": entry["serial_offset"],
            "serial_size": entry["serial_size"],
            "raw_hex": package.image[entry["serial_offset"]:cursor.end].hex()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "lzo-path", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be new in an existing directory")
    raw = args.engine.read_bytes()
    if len(raw) > MAX_IMAGE or hashlib.sha256(raw).hexdigest() != ENGINE_SHA256:
        raise ValueError("Pinned Engine.u identity mismatch")
    sys.path.insert(0, str(args.lzo_path))
    import lzokay
    image, summary = decompress_image(raw, lzokay.decompress)
    package = Package(image, summary)
    enum = enum_record(package)
    result = {"mode": "offline-grenade-render-policy-not-runtime",
              "package_path": str(args.engine.resolve()), "package_sha256": ENGINE_SHA256,
              "reconstructed_sha256": hashlib.sha256(image).hexdigest(),
              "enum": enum,
              "property": depth_property_record(package, enum["export_index"]),
              "finding": "Preview depthGroup=0 selects SDPG_UnrealEdBackground, not SDPG_World (1).",
              "limitations": ["Serialized metadata only; does not observe scene submission or rendered pixels.",
                              "Package-table paths are not runtime UObject paths; subobject separators are not reconstructed.",
                              "Changing depth group has not yet been verified in VR."]}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"report": str(args.output),
                      "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(), **result}, indent=2))


if __name__ == "__main__":
    main()
