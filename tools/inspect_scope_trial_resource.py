"""Observe the original trial's still-valid UObject/native handle chain, VM_READ.

Native offsets are specific to the retained 18844 factory/init instructions.
No COM candidate is dereferenced or called. Detachment is not GPU retirement.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from inspect_ue3_scopes import WindowsReader, Reflection, log_inventory
from inspect_ue3_scope_details import object_path
from inspect_ue3_capture_native import Layout, module_identity
from watch_scope_capture_trial import pointer_field
from inspect_scope_trial_native import readonly_candidate


def decode_native_wrapper(raw):
    if len(raw) != 0x120:
        raise ValueError("Need the instruction-observed 0x120 native allocation window")
    return {"vptr": hex(struct.unpack_from("<Q", raw)[0]),
            "factory_device_candidate": hex(struct.unpack_from("<Q", raw, 0x14)[0]),
            "native_texture_output_candidate_NOT_validated_COM": hex(struct.unpack_from("<Q", raw, 0x1c)[0]),
            "width": struct.unpack_from("<I", raw, 0x108)[0],
            "height": struct.unpack_from("<I", raw, 0x10c)[0],
            "format_engine_enum_not_DXGI": struct.unpack_from("<I", raw, 0x11c)[0]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--trial-sha256", required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Need new output in existing directory")
    source = args.trial.read_bytes()
    if hashlib.sha256(source).hexdigest() != args.trial_sha256:
        raise ValueError("Trial digest mismatch")
    trial = json.loads(source)
    if trial["mode"] != "live-read-only-user-started-scope-trial-observer" or trial["pid"] != args.pid:
        raise ValueError("Need matching trial/PID")
    expected = {**trial["module"], "base": int(trial["module"]["base"], 16)}
    exe = args.log.parent / "BorderlandsGOTY.exe"
    reader, layout = WindowsReader(args.pid, exe), None
    try:
        if module_identity(reader, args.pid, exe) != expected:
            raise ValueError("Process/module identity no longer matches trial")
        layout = Layout.from_file(exe, expected["base"], expected["size"], reader.read)
        arrays = log_inventory(args.log.read_text(encoding="utf-8", errors="replace"))["array_addresses_from_log"]
        reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
        audit = trial["observed_status"]["audit"]
        comp, target = int(audit["component_address"], 16), int(audit["target_address"], 16)
        component_desc, target_desc = object_path(reflection, comp), object_path(reflection, target)
        if (component_desc["name"] != audit["component_name"] or target_desc["name"] != audit["target_name"] or
                object_path(reflection, reflection.pointer(comp + 0x50))["path"] != "Engine.SceneCapture2DComponent" or
                object_path(reflection, reflection.pointer(target + 0x50))["path"] != "Engine.TextureRenderTarget2D" or
                pointer_field(reflection, comp, "TextureTarget")[1] != target):
            raise ValueError("Original trial's UObject/target provenance changed or expired")
        owner = pointer_field(reflection, comp, "Owner")[1]
        scene = pointer_field(reflection, comp, "Scene", "StructProperty")[1]
        resource = pointer_field(reflection, target, "Resource", "StructProperty")[1]
        if resource != int(trial["evidence"]["opaque_resource_address"], 16):
            raise ValueError("Original resource no longer belongs to this target")
        raw = reflection.require(resource, 192)
        vptr = struct.unpack_from("<Q", raw)[0]
        if not readonly_candidate(layout, vptr, 64) or struct.unpack_from("<Q", raw, 0xa0)[0] != target:
            raise ValueError("Resource vptr/owner backpointer is not validated")
        handle = struct.unpack_from("<Q", raw, 0xa8)[0]
        if not 0x10014 <= handle < 0x800000000000 or handle % 4:
            raise ValueError("Native texture handle unavailable")
        # Retained texture factory returns allocation+0x14, not a COM pointer.
        wrapper = handle - 0x14
        wrapper_raw = reflection.require(wrapper, 0x120)
        details = decode_native_wrapper(wrapper_raw)
        if (not readonly_candidate(layout, int(details["vptr"], 16), 8) or
                (details["width"], details["height"]) != (256, 256)):
            raise ValueError("Native wrapper class/dimensions do not match the trial")
        # Compare identity-bearing fields, not volatile refcounts/opaque bytes.
        again = reflection.require(wrapper, 0x120)
        again_resource = reflection.require(resource, 192)
        if (decode_native_wrapper(again) != details or again_resource[:8] != raw[:8] or
                again_resource[0xa0:0xb0] != raw[0xa0:0xb0] or
                pointer_field(reflection, target, "Resource", "StructProperty")[1] != resource or
                pointer_field(reflection, comp, "TextureTarget")[1] != target or
                pointer_field(reflection, comp, "Owner")[1] != owner or
                pointer_field(reflection, comp, "Scene", "StructProperty")[1] != scene or
                module_identity(reader, args.pid, exe) != expected):
            raise ValueError("Resource/wrapper/attachment/process changed during sample")
        result = {"mode": "read-only-same-trial-native-handle-chain-not-COM-access", "pid": args.pid,
                  "module": trial["module"], "trial_sha256": args.trial_sha256,
                  "component": component_desc, "target": target_desc, "owner_address": hex(owner),
                  "scene_address": hex(scene), "resource_address": hex(resource), "resource_window_hex": raw.hex(),
                  "handle_address": hex(handle), "wrapper_address": hex(wrapper), "wrapper_window_hex": wrapper_raw.hex(),
                  "wrapper_fields_instruction_derived": details,
                  "gpu_pixels_verified": False, "gpu_retirement_verified": False, "game_memory_written": False,
                  "limitations": ["This post-trial snapshot is non-atomic; only identity-bearing fields are rechecked.",
                                   "Owner/Scene null are CPU-side observations, not GPU retirement, GC completion or memory release.",
                                   "Offsets belong only to the pinned executable and retained factory/init instructions.",
                                   "The native output candidate is never dereferenced or called as COM; only a later renderer-owned resource identity match could validate it."]}
    finally:
        if layout is not None:
            layout.close()
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "owner": result["owner_address"], "scene": result["scene_address"],
                      "wrapper_fields": details, "gpu_pixels_verified": False}, indent=2))


if __name__ == "__main__":
    main()
