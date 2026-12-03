"""Read-only, pinned scale-guard evidence. No UE code or game process executes."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from inspect_ue3_engine_package import Cursor, Package, decompress_image
from inspect_ue3_grenade_package import WILLOW_SHA256

CORE_SHA256 = "c5db3121c0bb4896599ed6ab0c861fec3449abc40e1f679d4461628699ffaa3c"


def inspect(willow, core):
    index, entry = next((i, e) for i, e in enumerate(core.exports, 1) if core.path(i) == "Object.NotEqual_VectorVector")
    cursor = Cursor(core.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
    cursor.i32()
    if core.fname(cursor) != "None":
        raise ValueError("Unsupported operator prefix")
    fields = cursor.unpack("<9i")
    if fields[1] != entry["super_index"] or not 0 <= fields[8] <= fields[7] <= 1_048_576:
        raise ValueError("Unsupported operator struct")
    cursor.take(fields[8])
    native, precedence, flags = cursor.unpack("<HBI")
    if native != 218 or not flags & 0x400:
        raise ValueError("Native 218 is not pinned vector inequality")
    # Native operators may use an operator symbol as friendly name. The generic
    # function-call ABI reader rejects these; no call ABI is inferred here.
    operator_metadata = {"path": core.path(index), "native_token": native, "flags": hex(flags), "precedence": precedence}
    index, entry = next((i, e) for i, e in enumerate(willow.exports, 1) if willow.path(i) == "WillowProjectile.InitializeFromDefinition")
    cursor = Cursor(willow.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
    cursor.i32()
    if willow.fname(cursor) != "None":
        raise ValueError("Unsupported initialization prefix")
    fields = cursor.unpack("<9i")
    if fields[1] != entry["super_index"] or not 0 <= fields[8] <= fields[7] <= 1_048_576:
        raise ValueError("Unsupported initialization struct")
    code = cursor.take(fields[8])
    window = code[1590:1650]
    if (len(window) != 60 or window[:4] != bytes.fromhex("07fa09da") or
            window[4:22] != bytes.fromhex("1901ec5600000900701c00000001701c0000") or
            window[22:36] != b"\x23" + b"\0" * 12 + b"\x16" or
            window[36:41] != bytes.fromhex("1cbff9ffff") or window[41:59] != window[4:22] or
            window[59:60] != b"\x16" or willow.path(22252) != "WillowProjectile.Definition" or
            willow.path(7280) != "ProjectileDefinition.Scale" or willow.path(-1601) != "Engine.Actor.SetDrawScale3D"):
        raise ValueError("Pinned scale guard/reference window differs")
    return {"operator": operator_metadata, "function": willow.path(index), "script_disk_range": [1590, 1650],
            "window_hex": window.hex(), "finding": "Scale != Vector(0,0,0) guards SetDrawScale3D(Definition.Scale)",
            "zero_scale_policy": "do not override actor scale; retain mesh component scale",
            "limitations": ["Bounded pinned bytecode/reference window only, not a full decompiler or native ABI.",
                            "No runtime template/definition values were read; prior log only reports rejected scale.",
                            "gd_grenades.upk layout is unsupported by the chunked package reader; its defaults were not decoded."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("willow", "core", "lzo-path", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be new")
    sys.path.insert(0, str(args.lzo_path))
    import lzokay
    packages, identities = [], []
    for path, sha in ((args.willow, WILLOW_SHA256), (args.core, CORE_SHA256)):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError("Pinned package digest mismatch")
        image, summary = decompress_image(raw, lzokay.decompress)
        packages.append(Package(image, summary))
        identities.append({"path": str(path.resolve()), "sha256": sha})
    result = {"mode": "offline-scale-guard-not-runtime", "packages": identities, **inspect(*packages)}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"report": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(), **result}, indent=2))


if __name__ == "__main__":
    main()
