"""Pinned, offline grenade function inventory; never executes Unreal bytecode."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

from inspect_ue3_engine_package import Cursor, Package, decompress_image, MAX_IMAGE

WILLOW_SHA256 = "7ea5f5e397bfa67fa6e4d42544744c649da1b62f987fe680e57d57b7f45f3204"


def inspect(package):
    results = []
    for index, entry in enumerate(package.exports, 1):
        extra = {"WillowProjectile.InitializeFromDefinition", "WillowProjectile.Init", "WillowProjectile.InitWithVelocity",
                 "WillowProjectile.SetVelocity", "WillowProjectile.GetVelocity", "WillowProjectile.GetProjectileDefinition",
                 "WillowPlayerController.Behavior_SpawnCurrentProjectile", "WillowPlayerController.ConsumeProjectileResource",
                 "WillowPlayerController.GrantProjectile", "WillowPlayerController.UngrantProjectile",
                 "WillowPlayerController.GetSpawnInstigator", "WillowPlayerController.GetProjectileExpLevelFromPlayerLevel",
                 "WillowPlayerController.GetProjectileExpLevelFromEquipmentLevel"}
        if ("grenade" not in entry["name"].lower() and entry["name"] not in {"PerformSharedWeaponActions", "GetCurrentProjectileDefinition"} and package.path(index) not in extra) or package.path(entry["class_index"]) != "Core.Function":
            continue
        path = package.path(index)
        if not path.startswith("WillowPlayerController.") and path not in extra:
            continue
        try:
            result = package.function_record(entry, index)
        except ValueError as error:
            # Retain only an explicitly cross-linked struct prefix when an
            # unsupported parameter type prevents a complete schema. No ABI
            # is inferred and this partial record must not authorize calls.
            cursor = Cursor(package.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
            net_index = cursor.i32()
            if package.fname(cursor) != "None":
                raise ValueError("Unexpected function prefix")
            fields = cursor.unpack("<9i")
            if fields[1] != entry["super_index"] or not 0 <= fields[8] <= fields[7] <= 1_048_576:
                raise ValueError("Unsupported function struct prefix")
            code = cursor.take(fields[8])
            native_token, precedence, flags = cursor.unpack("<HBI")
            replication_offset = cursor.unpack("<H")[0] if flags & 0x40 else None
            if package.fname(cursor) != entry["name"] or cursor.offset != cursor.end:
                raise ValueError("Function suffix mismatch")
            result = {"path": path, "export_index": index, "function_flags": hex(flags),
                      "native": bool(flags & 0x400), "script_hex_not_executed": code.hex(),
                      "replication_offset": replication_offset,
                      "schema_status": "unsupported_not_callable", "schema_error": str(error)}
            children, seen, inventory = fields[3], set(), []
            while children:
                if children in seen or len(seen) >= 128:
                    raise ValueError("Invalid bounded function field chain")
                seen.add(children)
                prop = package.entry(children)
                if prop["outer"] != index:
                    raise ValueError("Function field ownership mismatch")
                kind = package.entry(prop["class_index"])["name"]
                data = package.image[prop["serial_offset"]:prop["serial_offset"] + prop["serial_size"]]
                descriptor = Cursor(data)
                descriptor.i32()
                if package.fname(descriptor) != "None":
                    raise ValueError("Unexpected field defaults")
                children, dimension, property_flags = descriptor.unpack("<iiQ")
                field = {"name": prop["name"], "kind": kind, "flags": hex(property_flags),
                         "dimension": dimension, "parameter": bool(property_flags & 0x80),
                         "out": bool(property_flags & 0x100), "return": bool(property_flags & 0x400),
                         "raw_hex": data.hex()}
                if len(data) == 52 and kind in {"StructProperty", "ObjectProperty", "ClassProperty"}:
                    field["type_reference"] = package.path(int.from_bytes(data[48:52], "little", signed=True))
                inventory.append(field)
            result["field_inventory_not_runtime_abi"] = inventory
        code = bytes.fromhex(result["script_hex_not_executed"])
        references = []
        for offset in range(len(code) - 4):
            if code[offset] != 0x1c:
                continue
            reference = struct.unpack_from("<i", code, offset + 1)[0]
            if not reference or not -len(package.imports) <= reference <= len(package.exports):
                continue
            referenced = package.entry(reference)
            kind = referenced.get("class_name") if reference < 0 else package.path(referenced["class_index"])
            if kind in {"Function", "Core.Function"}:
                references.append({"offset": offset, "reference": reference, "path": package.path(reference)})
        result["byte_pattern_function_reference_candidates_NOT_decoded_calls"] = references
        results.append(result)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lzo-path", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Need a new output path")
    raw = args.package.read_bytes()
    if len(raw) > MAX_IMAGE or hashlib.sha256(raw).hexdigest() != WILLOW_SHA256:
        raise ValueError("Unsupported WillowGame.u build")
    sys.path.insert(0, str(args.lzo_path))
    import lzokay
    image, summary = decompress_image(raw, lzokay.decompress)
    package = Package(image, summary)
    result = {"mode": "offline-shipped-grenade-package-not-execution", "path": str(args.package.resolve()),
              "sha256": WILLOW_SHA256, "functions": inspect(package),
              "related_exports": [{"index": index, "path": package.path(index), "class": package.path(entry["class_index"])}
                                  for index, entry in enumerate(package.exports, 1)
                                  if re.search(r"Grenade|Toss", entry["name"], re.I)],
              "limitations": ["Pinned serialized schemas/bytecode only, never runtime execution.",
                               "Unsupported parameter types are retained as partial records, never guessed call ABIs."]}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "functions": [{key: entry[key] for key in ("path", "native", "field_inventory_not_runtime_abi", "parameters_child_chain_order_not_call_order", "byte_pattern_function_reference_candidates_NOT_decoded_calls")
                                     if key in entry} for entry in result["functions"]]}, indent=2))


if __name__ == "__main__":
    main()
