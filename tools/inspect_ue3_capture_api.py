"""Read-only factory/lifecycle schema inventory for an existing scope session.

Does NOT load the SDK probe, register hooks, spawn actors or invoke functions.
An old inventory is rejected if its live equipped ownership no longer matches.
"""

import argparse
import json
import struct
from pathlib import Path

from inspect_ue3_scopes import Reflection, WindowsReader, digest
from inspect_ue3_scope_details import object_path


REQUESTS = {
    "WillowGame.WillowPlayerController": ("Spawn",),
    "Engine.Actor": ("Spawn", "AttachComponent", "DetachComponent", "SetLocation", "SetRotation", "Destroy"),
    "Engine.TextureRenderTarget2D": ("Create", "Init", "InitAutoFormat", "InitCustomFormat", "UpdateResource", "UpdateResourceImmediate"),
    "Engine.SceneCaptureComponent": ("SetFrameRate", "NeedsUpdate"),
    "Engine.SceneCapture2DComponent": ("SetCaptureParameters", "SetView", "CaptureScene", "UpdateContent", "UpdateCapture"),
    "WillowGame.WillowWeapon": ("GetZoomSocket",),
}


def parameter_metadata(reflection, function):
    fields = []
    for prop in reflection.properties(function, "Function"):
        entry = dict(prop)
        descriptor = int(prop["metadata"], 16)
        flags = struct.unpack("<Q", reflection.require(descriptor + 0x70, 8))[0]
        entry["flags"] = hex(flags)
        entry["is_parameter"] = bool(flags & 0x80)
        entry["is_optional"] = bool(flags & 0x10)
        entry["is_out"] = bool(flags & 0x100)
        entry["is_return"] = bool(flags & 0x400)
        references = []
        for offset in range(0x98, 0xF0, 8):
            pointer = reflection.pointer(descriptor + offset)
            if pointer not in reflection.objects:
                continue
            desc = reflection.describe(pointer)
            if desc["class"] in {"Class", "ScriptStruct", "Enum"}:
                references.append({"slot": offset, "object": object_path(reflection, pointer)})
        entry["type_reference_candidates"] = references
        fields.append(entry)
    return fields


def collect(reflection, identity, requests=REQUESTS):
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity does not match the selected inventory")
    class_names = {path.rsplit(".", 1)[-1] for path in requests}
    member_names = {name for names in requests.values() for name in names}
    classes, functions, ambiguous_classes = {}, {}, set()
    unreadable = 0
    for obj in sorted(reflection.objects):
        try:
            name = reflection.object_name(obj)
            if name not in class_names and name not in member_names:
                continue
            desc = reflection.describe(obj)
            if desc["class"] == "Class":
                path = object_path(reflection, obj)["path"]
                if path in requests:
                    if path in classes:
                        ambiguous_classes.add(path)
                    classes[path] = obj
            elif desc["class"] == "Function" and name in member_names:
                owner = reflection.pointer(obj + 0x40)
                functions.setdefault((owner, name), []).append(obj)
        except (ValueError, UnicodeError):
            unreadable += 1
    result = {"apis": [], "unreadable_or_unvalidated_objects": unreadable,
              "limitations": ["Names/parameter schemas do not prove engine execution, object lifecycle or GPU output.",
                              "This is a bounded read-only, non-atomic inventory; no functions were called."]}
    for class_path, names in requests.items():
        cls = classes.get(class_path)
        chain = reflection.class_chain(cls) if cls is not None and class_path not in ambiguous_classes else []
        for name in names:
            entry = {"requested": class_path + "." + name, "status": "class_not_found" if cls is None else "not_found_in_class_chain"}
            if class_path in ambiguous_classes:
                entry["status"] = "ambiguous_class"
            for owner in chain:
                matches = functions.get((owner, name), [])
                if not matches:
                    continue
                if len(matches) != 1:
                    entry["status"] = "ambiguous_function"
                    break
                function = matches[0]
                entry.update(status="observed", object=object_path(reflection, function),
                             function_flags=hex(struct.unpack("<I", reflection.require(function + 0xD0, 4))[0]),
                             parameter_size=struct.unpack("<H", reflection.require(function + 0xE2, 2))[0],
                             native_entry_metadata=hex(reflection.pointer(function + 0xF0)))
                try:
                    entry["properties"] = parameter_metadata(reflection, function)
                except ValueError as error:
                    entry["status"] = "schema_unvalidated"
                    entry["schema_error"] = str(error)
                break
            result["apis"].append(entry)
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity changed during API inventory")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be a new file in an existing directory")
    prior = json.loads(args.inventory.read_text(encoding="utf-8"))
    identities = prior.get("live", {}).get("validated_identity_candidates", [])
    if prior.get("mode") != "live-read-only" or len(identities) != 1:
        parser.error("Need a live inventory with exactly one validated identity")
    identity = tuple(int(value, 16) for value in identities[0])
    reader = WindowsReader(prior["pid"], Path(prior["log_path"]).parent / "BorderlandsGOTY.exe")
    try:
        arrays = prior["log"]["array_addresses_from_log"]
        reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
        result = {"mode": "live-read-only-capture-api", "pid": prior["pid"],
                  "inventory_sha256": digest(args.inventory), "live": collect(reflection, identity)}
    finally:
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "apis": [
        {key: entry[key] for key in ("requested", "status")} for entry in result["live"]["apis"]]}, indent=2))


if __name__ == "__main__":
    main()
