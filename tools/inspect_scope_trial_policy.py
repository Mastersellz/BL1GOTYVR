"""Read the exact trial component/default policies and proxy-factory code.

No UObject creation, function call, hook registration or game memory writes.
Boolean words/metadata tails remain opaque; no bitmask ABI is guessed.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from inspect_ue3_scopes import WindowsReader, Reflection, log_inventory
from inspect_ue3_scope_details import object_path, sample
from inspect_ue3_capture_native import Layout, Budget, module_identity, snapshot_graph
from inspect_scope_trial_native import readonly_candidate, collect_leaf_windows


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
    raw = args.trial.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.trial_sha256:
        raise ValueError("Trial identity mismatch")
    trial = json.loads(raw)
    if trial["mode"] != "live-read-only-user-started-scope-trial-observer" or trial["pid"] != args.pid:
        raise ValueError("Need matching explicit PID/trial")
    expected = {**trial["module"], "base": int(trial["module"]["base"], 16)}
    exe = args.log.parent / "BorderlandsGOTY.exe"
    reader, layout = WindowsReader(args.pid, exe), None
    try:
        if module_identity(reader, args.pid, exe) != expected:
            raise ValueError("Process/module identity mismatch")
        arrays = log_inventory(args.log.read_text(encoding="utf-8", errors="replace"))["array_addresses_from_log"]
        reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
        audit = trial["observed_status"]["audit"]
        component = int(audit["component_address"], 16)
        defaults = []
        for obj in reflection.objects:
            try:
                if (reflection.object_name(obj) == "Default__SceneCapture2DComponent" and
                        object_path(reflection, obj)["path"] == "Engine.Default__SceneCapture2DComponent"):
                    defaults.append(obj)
            except (ValueError, UnicodeError):
                continue
        if len(defaults) != 1:
            raise ValueError("Need one exact capture class default")
        cls = reflection.pointer(defaults[0] + 0x50)
        if object_path(reflection, cls)["path"] != "Engine.SceneCapture2DComponent":
            raise ValueError("Default capture class identity mismatch")
        component_present = (component in reflection.objects and
                             reflection.object_name(component) == audit["component_name"] and
                             reflection.pointer(component + 0x50) == cls)
        # Never dereference a historical allocation after it leaves GObjects.
        # A CDO-only fallback is explicit, not evidence about the expired object.
        selected_objects = (component, defaults[0]) if component_present else (defaults[0],)
        dispatch_source = component if component_present else defaults[0]
        fields = []
        for obj in selected_objects:
            selected = sample(reflection, obj, r"^b|Capture|FrameRate|Time|TextureTarget|ViewMode|FieldOfView|NearPlane|FarPlane")
            for prop in selected:
                if prop["type"] == "BoolProperty":
                    prop["raw_hex"] = reflection.require(obj + prop["offset"], prop["size"]).hex()
                    prop["descriptor_tail_offset"] = 0x98
                    prop["descriptor_tail_hex"] = reflection.require(int(prop["metadata"], 16) + 0x98, 0x58).hex()
            fields.append({"object": object_path(reflection, obj), "fields": selected})
        layout = Layout.from_file(exe, expected["base"], expected["size"], reader.read)
        vptr = reflection.pointer(dispatch_source)
        if not readonly_candidate(layout, vptr, 0x2c8):
            raise ValueError("Component table is outside verified read-only image data")
        target = reflection.pointer(vptr + 0x2c0)
        roots = [{"label": "observed_Scene_add_capture_component_dispatch+0x2c0", "address": hex(target)}]
        graph = snapshot_graph(reader.read, layout, roots, Budget(max_functions=48, max_total_bytes=131072, max_depth=2))
        leaves = collect_leaf_windows(reader.read, layout, roots)
        proxy_graph, proxy_table = None, None
        # The retained factory calls this exact in-module constructor candidate,
        # which has no accepted unwind entry. Preserve only an opaque 512-byte
        # executable window; never pretend its trailing bytes are a function.
        constructor = expected["base"] + 0x82f280
        factory = next(row for row in graph["functions"] if row["address"] == hex(target))
        if any(flow["kind"] == "call" and flow["target"] == hex(constructor)
               for flow in factory.get("decode", {}).get("flows", [])):
            rva = constructor - expected["base"]
            if any(lo <= rva and rva + 512 <= hi for lo, hi in layout.executable_ranges):
                code = reflection.require(constructor, 512)
                if reader.read(constructor, 512) != code:
                    raise ValueError("Constructor candidate window changed")
                leaves.append({"label": "factory_direct_constructor_candidate_opaque_window", "address": hex(constructor),
                               "rva": hex(rva), "bytes": 512, "runtime_hex": code.hex(),
                               "runtime_sha256": hashlib.sha256(code).hexdigest(),
                               "coverage": "opaque_executable_window_not_verified_function_extent"})
                # Nominate the final RIP-relative vtable initializer before the
                # first return, never from unrelated trailing window bytes.
                from capstone import Cs, CS_ARCH_X86, CS_MODE_64
                from capstone.x86 import X86_OP_REG, X86_OP_MEM, X86_REG_RAX, X86_REG_RIP
                decoder = Cs(CS_ARCH_X86, CS_MODE_64)
                decoder.detail = True
                initialized_tables = []
                for instruction in decoder.disasm(code, constructor):
                    if instruction.mnemonic.startswith("ret"):
                        break
                    ops = instruction.operands
                    if (instruction.mnemonic == "lea" and len(ops) == 2 and ops[0].type == X86_OP_REG and
                            ops[0].reg == X86_REG_RAX and ops[1].type == X86_OP_MEM and ops[1].mem.base == X86_REG_RIP):
                        initialized_tables.append(instruction.address + instruction.size + ops[1].mem.disp)
                if initialized_tables and readonly_candidate(layout, initialized_tables[-1], 64):
                    proxy_vtable = initialized_tables[-1]
                    proxy_raw = reflection.require(proxy_vtable, 64)
                    proxy_roots = [{"label": f"constructor_initialized_proxy_dispatch+{i * 8:#x}", "address": hex(value[0])}
                                   for i, value in enumerate(struct.iter_unpack("<Q", proxy_raw))]
                    proxy_graph = snapshot_graph(reader.read, layout, proxy_roots,
                                                 Budget(max_functions=48, max_total_bytes=131072, max_depth=1))
                    leaves.extend(collect_leaf_windows(reader.read, layout, proxy_roots))
                    if reader.read(proxy_vtable, 64) != proxy_raw:
                        raise ValueError("Proxy candidate table changed")
                    proxy_table = {"label": "constructor_initialized_proxy_dispatch", "address": hex(proxy_vtable), "raw_hex": proxy_raw.hex()}
        if (reflection.pointer(dispatch_source + 0x50) != cls or
                reflection.pointer(dispatch_source) != vptr or reflection.pointer(vptr + 0x2c0) != target or
                module_identity(reader, args.pid, exe) != expected):
            raise ValueError("Component/dispatch/process identity changed during sample")
        result = {"mode": "read-only-scope-trial-policy-and-proxy-factory", "pid": args.pid, "module": trial["module"],
                  "trial_component_present_with_same_identity": component_present,
                  "dispatch_source": object_path(reflection, dispatch_source),
                  "trial_sha256": args.trial_sha256, "objects": fields,
                  "graphs": [graph] + ([proxy_graph] if proxy_graph is not None else []), "leaf_windows": leaves,
                  "tables": [proxy_table] if proxy_table is not None else [],
                  "gpu_pixels_verified": False, "game_memory_written": False,
                  "limitations": ["Policy values are non-atomic post-trial samples, not live capture execution.",
                                   "Boolean words/descriptor tails are opaque; no bitmask ABI is inferred.",
                                   "Dispatch +0x2c0 is called by the retained Scene registration code, but not invoked by this tool.",
                                   "Bounded code graphs do not prove renderer scheduling, visibility eligibility, pixels or GPU retirement."]}
    finally:
        if layout is not None:
            layout.close()
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "fields": [[entry["name"] for entry in obj["fields"]] for obj in fields],
                      "factory_root": graph["roots"], "functions": len(graph["functions"])}, indent=2))


if __name__ == "__main__":
    main()
