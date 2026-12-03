"""Focused, read-only follow-up to a scope inventory from the SAME live session.

No engine functions are called. No game state or installed files are written.
Definitions are followed only through reflected, bounded inline struct fields.
"""

import argparse
import json
import math
import re
import struct
from pathlib import Path

from inspect_ue3_scopes import Reflection, WindowsReader, digest


def unique_property(properties, name, kind=None):
    candidates = [p for p in properties if p["name"] == name and p["dimension"] == 1
                  and (kind is None or p["type"] == kind)]
    if len(candidates) != 1:
        raise ValueError(f"Missing/ambiguous property {name}")
    return candidates[0]


def struct_type(reflection, prop, expected_name):
    """Same bounded unique-descriptor-reference check used by UE3Scanner.cpp."""
    if prop["type"] != "StructProperty":
        raise ValueError("Not a StructProperty")
    metadata = int(prop["metadata"], 16)
    matches = []
    for offset in range(0x90, 0xF0, 8):
        pointer = reflection.pointer(metadata + offset)
        if pointer in reflection.objects:
            desc = reflection.describe(pointer)
            if desc["name"] == expected_name and desc["class"] == "ScriptStruct":
                matches.append((pointer, offset))
    if len(matches) != 1:
        raise ValueError(f"No unique {expected_name} descriptor in property metadata")
    return matches[0]


def object_path(reflection, obj):
    desc = reflection.describe(obj)
    names, visited, current = [], set(), obj
    while current:
        if current in visited or len(visited) >= 32:
            raise ValueError("Cyclic/oversized Outer chain")
        visited.add(current)
        names.append(reflection.object_name(current))
        current = reflection.pointer(current + 0x40)
    desc["path"] = ".".join(reversed(names))
    return desc


def name_value(reflection, raw):
    index, number = struct.unpack("<ii", raw)
    if number < 0:
        raise ValueError("Invalid FName number")
    name = reflection.name(index)
    return f"{name}_{number - 1}" if number else name


def decode(reflection, prop, raw):
    kind, size = prop["type"], prop["size"]
    if prop["dimension"] != 1 or len(raw) != size:
        raise ValueError("Unsupported field extent")
    if kind in {"ObjectProperty", "ComponentProperty", "ClassProperty"} and size == 8:
        pointer = struct.unpack("<Q", raw)[0]
        if pointer == 0:
            return None
        return object_path(reflection, pointer)
    if kind == "NameProperty" and size == 8:
        return name_value(reflection, raw)
    if kind == "FloatProperty" and size == 4:
        value = struct.unpack("<f", raw)[0]
        return value if math.isfinite(value) else None
    if kind in {"ByteProperty", "IntProperty"} and size == (1 if kind == "ByteProperty" else 4):
        return int.from_bytes(raw, "little", signed=kind == "IntProperty")
    if kind == "StructProperty" and size == 12:
        try:
            struct_type(reflection, prop, "Vector")
        except ValueError:
            struct_type(reflection, prop, "Rotator")
            return list(struct.unpack("<iii", raw))
        values = struct.unpack("<fff", raw)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Nonfinite Vector")
        return list(values)
    raise ValueError("Field not decoded: no layout/bitmask/array ABI guess")


def sample(reflection, obj, pattern):
    result = []
    for prop in reflection.properties(reflection.pointer(obj + 0x50)):
        if not re.search(pattern, prop["name"], re.I):
            continue
        entry = dict(prop)
        try:
            raw = reflection.require(obj + prop["offset"], prop["size"])
            entry["value"] = decode(reflection, prop, raw)
            entry["raw_hex"] = raw.hex()
        except ValueError as error:
            entry["not_decoded"] = str(error)
        result.append(entry)
    return result


def inline_definition(reflection, weapon):
    prop = unique_property(reflection.properties(reflection.pointer(weapon + 0x50)),
                           "DefinitionData", "StructProperty")
    structure, reference_offset = struct_type(reflection, prop, "WeaponDefinitionData")
    raw = reflection.require(weapon + prop["offset"], prop["size"])
    fields = []
    for field in reflection.properties(structure, "ScriptStruct"):
        if field["offset"] + field["size"] * field["dimension"] > len(raw):
            raise ValueError("Definition field exceeds containing struct extent")
        entry = dict(field)
        value_bytes = raw[field["offset"]:field["offset"] + field["size"]]
        try:
            entry["value"] = decode(reflection, field, value_bytes)
        except ValueError as error:
            entry["not_decoded"] = str(error)
        fields.append(entry)
    return {"property": prop, "struct": object_path(reflection, structure),
            "descriptor_reference_offset": reference_offset, "raw_hex": raw.hex(),
            "fields": fields}


def belongs_to(reflection, obj, owner):
    visited = set()
    while obj:
        if obj == owner:
            return True
        if obj in visited or len(visited) >= 16:
            return False
        visited.add(obj)
        obj = reflection.pointer(obj + 0x40)
    return False


def investigate(reflection, identity, inventory):
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Original equipped identity no longer matches")
    weapon = identity[2]
    definition = inline_definition(reflection, weapon)
    result = {"identity": [hex(value) for value in identity], "definition": definition,
              "definitions": {}, "weapon_mesh_fields": sample(reflection, weapon, r"mesh|socket|scope|sight"),
              "capture_schemas": [], "function_metadata_not_called": [], "socket_candidates": []}
    for field in definition["fields"]:
        value = field.get("value")
        if field["name"] not in {"SightPartDefinition", "WeaponTypeDefinition"} or not isinstance(value, dict):
            continue
        obj = int(value["address"], 16)
        expected_class = "WeaponPartDefinition" if field["name"] == "SightPartDefinition" else "WeaponTypeDefinition"
        if not any(reflection.object_name(cls) == expected_class for cls in
                   reflection.class_chain(reflection.pointer(obj + 0x50))):
            raise ValueError("Definition object does not derive from expected class")
        result["definitions"][field["name"]] = {
            "object": value, "fields": sample(reflection, obj, r"mesh|material|socket|zoom|scope|sight|parttype")}

    for schema in inventory["schema_object_candidates"]:
        if schema["name"] not in {"SceneCapture2DComponent", "SceneCaptureComponent", "TextureRenderTarget2D"}:
            continue
        obj = int(schema["address"], 16)
        if reflection.describe(obj) != {k: schema[k] for k in ("address", "name", "class")}:
            raise ValueError("Capture schema identity changed")
        result["capture_schemas"].append({"object": object_path(reflection, obj),
                                         "properties": reflection.properties(obj)})
    for function in inventory["function_name_candidates_not_called"]:
        if (function["name"], function["owner"]) not in {
            ("SetCaptureParameters", "SceneCapture2DComponent"), ("GetZoomSocket", "WillowWeapon"),
            ("IsScoped", "WillowWeapon"), ("GetZoomEffect", "WillowWeapon")
        }:
            continue
        obj = int(function["address"], 16)
        if reflection.describe(obj)["name"] != function["name"]:
            raise ValueError("Function identity changed")
        entry = {"object": object_path(reflection, obj),
                 "flags": hex(struct.unpack("<I", reflection.require(obj + 0xD0, 4))[0]),
                 "parameter_size": struct.unpack("<H", reflection.require(obj + 0xE2, 2))[0],
                 "native_entry_metadata": hex(reflection.pointer(obj + 0xF0))}
        try:
            entry["properties"] = reflection.properties(obj, "Function")
        except ValueError as error:
            entry["schema_error"] = str(error)
        result["function_metadata_not_called"].append(entry)

    meshes = set()
    for field in result["weapon_mesh_fields"]:
        value = field.get("value")
        if not isinstance(value, dict):
            continue
        obj = int(value["address"], 16)
        if not belongs_to(reflection, obj, weapon):
            continue
        if any(reflection.object_name(cls) == "SkeletalMeshComponent" for cls in
               reflection.class_chain(reflection.pointer(obj + 0x50))):
            field["component_mesh_fields"] = sample(reflection, obj, r"^SkeletalMesh$|material|socket")
            for mesh_field in field["component_mesh_fields"]:
                mesh = mesh_field.get("value")
                if isinstance(mesh, dict):
                    pointer = int(mesh["address"], 16)
                    if any(reflection.object_name(cls) == "SkeletalMesh" for cls in
                           reflection.class_chain(reflection.pointer(pointer + 0x50))):
                        meshes.add(pointer)
    result["component_meshes_examined"] = [object_path(reflection, mesh) for mesh in sorted(meshes)]
    for obj in sorted(reflection.objects):
        try:
            if not reflection.object_name(obj).startswith("SkeletalMeshSocket"):
                continue
            if reflection.describe(obj)["class"] != "SkeletalMeshSocket":
                continue
            if not any(belongs_to(reflection, obj, mesh) for mesh in meshes):
                continue
            result["socket_candidates"].append({"object": object_path(reflection, obj),
                                                "fields": sample(reflection, obj, r"socket|bone|relative")})
        except ValueError:
            continue
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity changed during follow-up")
    prop = definition["property"]
    if reflection.require(weapon + prop["offset"], prop["size"]).hex() != definition["raw_hex"]:
        raise ValueError("Weapon definition changed during follow-up")
    result["limitations"] = ["Non-atomic read-only samples; no rendering or function invocation was tested.",
                             "Zoom/attachment sockets are candidates, not measured ocular centre/radius/eye relief.",
                             "Function metadata does not validate native camera/capture lifetime or rendering ABI."]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be a new file in an existing directory")
    prior = json.loads(args.inventory.read_text(encoding="utf-8"))
    if prior["mode"] != "live-read-only" or len(prior["live"]["validated_identity_candidates"]) != 1:
        parser.error("Need an inventory with exactly one validated live identity")
    identity = tuple(int(value, 16) for value in prior["live"]["validated_identity_candidates"][0])
    log = Path(prior["log_path"])
    reader = WindowsReader(prior["pid"], log.parent / "BorderlandsGOTY.exe")
    try:
        arrays = prior["log"]["array_addresses_from_log"]
        reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
        result = {"mode": "live-read-only-follow-up", "pid": prior["pid"],
                  "inventory_sha256": digest(args.inventory),
                  "live": investigate(reflection, identity, prior["live"])}
    finally:
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "identity": result["live"]["identity"],
                      "definitions": result["live"]["definitions"],
                      "socket_candidates": len(result["live"]["socket_candidates"])}, indent=2))


if __name__ == "__main__":
    main()
