"""VM_READ-only capture template samples; never constructs or calls an object.

Bool storage and descriptor tails are retained raw: no bitmask ABI is guessed.
Requires the same currently live equipped identity as the supplied inventory.
"""

import argparse
import json
from pathlib import Path

from inspect_ue3_scopes import Reflection, WindowsReader, digest
from inspect_ue3_scope_details import belongs_to, object_path, sample, unique_property


TARGETS = {
    "Default__SceneCapture2DActor": "Engine.SceneCapture2DActor",
    "Default__SceneCapture2DComponent": "Engine.SceneCapture2DComponent",
    "Default__TextureRenderTarget2D": "Engine.TextureRenderTarget2D",
}
FIELDS = r"^SceneCapture$|^Owner$|^TextureTarget$|FrameRate|bNoDelete|bStatic|bAttached|bUpdate|OnlyRender|Capture|FieldOfView|NearPlane|FarPlane|SizeX|SizeY"


def template_fields(reflection, obj):
    fields = sample(reflection, obj, FIELDS)
    for field in fields:
        if field["type"] == "BoolProperty":
            # Preserve bytes that contain native subclass metadata. Their
            # semantic layout is deliberately not inferred by this reader.
            descriptor = int(field["metadata"], 16)
            field["raw_hex"] = reflection.require(obj + field["offset"], field["size"]).hex()
            field["descriptor_tail_offset"] = 0x98
            field["descriptor_tail_hex"] = reflection.require(descriptor + 0x98, 0x58).hex()
    return fields


def collect(reflection, identity):
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity no longer matches this inventory")
    matches = {name: [] for name in TARGETS}
    for obj in sorted(reflection.objects):
        try:
            name = reflection.object_name(obj)
            if name not in TARGETS:
                continue
            cls = reflection.pointer(obj + 0x50)
            if (object_path(reflection, cls)["path"] == TARGETS[name] and
                    object_path(reflection, obj)["path"] == "Engine." + name):
                matches[name].append(obj)
        except (ValueError, UnicodeError):
            continue
    result = {"templates": [], "limitations": [
        "Non-atomic metadata/default samples, not execution or lifecycle validation.",
        "Bool words and descriptor tails are raw; no flags are inferred.",
        "Default-object identity is name/class/Outer based, not a validated UClass CDO-pointer ABI."]}
    for name, candidates in matches.items():
        entry = {"requested": TARGETS[name], "default_name": name,
                 "status": "not_found" if not candidates else "ambiguous"}
        if len(candidates) == 1:
            obj = candidates[0]
            entry.update(status="observed", object=object_path(reflection, obj),
                         fields=template_fields(reflection, obj))
            if name == "Default__SceneCapture2DActor":
                prop = unique_property(entry["fields"], "SceneCapture", "ComponentProperty")
                component = reflection.pointer(obj + prop["offset"])
                if component:
                    chain = reflection.class_chain(reflection.pointer(component + 0x50))
                    if (not belongs_to(reflection, component, obj) or not any(
                            object_path(reflection, cls)["path"] == "Engine.SceneCapture2DComponent" for cls in chain)):
                        raise ValueError("Actor capture template ownership/type is unvalidated")
                    entry["component_template"] = {"object": object_path(reflection, component),
                                                    "fields": template_fields(reflection, component)}
                else:
                    entry["component_template"] = None
        result["templates"].append(entry)
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity changed during template sampling")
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
        parser.error("Need one validated live identity")
    identity = tuple(int(value, 16) for value in identities[0])
    reader = WindowsReader(prior["pid"], Path(prior["log_path"]).parent / "BorderlandsGOTY.exe")
    try:
        arrays = prior["log"]["array_addresses_from_log"]
        reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
        result = {"mode": "live-read-only-capture-defaults", "pid": prior["pid"],
                  "inventory_sha256": digest(args.inventory), "live": collect(reflection, identity)}
    finally:
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
