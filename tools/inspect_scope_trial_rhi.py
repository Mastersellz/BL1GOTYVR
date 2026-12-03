"""VM_READ-only follow-up for the two observed texture-factory dispatch wrappers.

Reads one instruction-derived global pointer, the pointed object's vptr, and seven
selected module vtable slots/code. Does not call RHI/COM or touch game resources.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from inspect_ue3_scopes import WindowsReader
from inspect_ue3_capture_native import Budget, Layout, module_identity, snapshot_graph
from inspect_scope_trial_native import readonly_candidate, collect_leaf_windows


WRAPPERS = (0xc0370, 0xc02a0)
# +0x108 is the next indirect target observed inside the +0x110 implementation.
SLOTS = (0x108, 0x110, 0x1f0, 0x768, 0x840, 0x848, 0x858)


def wrapper_global(code, address):
    from capstone import Cs, CS_ARCH_X86, CS_MODE_64
    from capstone.x86 import X86_OP_REG, X86_OP_MEM, X86_REG_RCX, X86_REG_RIP
    decoder = Cs(CS_ARCH_X86, CS_MODE_64)
    decoder.detail = True
    instructions = list(decoder.disasm(code, address))
    if sum(item.size for item in instructions) != len(code):
        raise ValueError("Wrapper decode incomplete")
    candidates = []
    for item in instructions:
        ops = item.operands
        if (item.mnemonic == "mov" and len(ops) == 2 and ops[0].type == X86_OP_REG and
                ops[0].reg == X86_REG_RCX and ops[1].type == X86_OP_MEM and
                ops[1].mem.base == X86_REG_RIP and ops[1].mem.index == 0 and ops[1].size == 8):
            candidates.append(item.address + item.size + ops[1].mem.disp)
    if len(candidates) != 1:
        raise ValueError("Need one instruction-derived global object reference")
    return candidates[0]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--native-sha256", required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Need new output in existing directory")
    raw = args.native.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.native_sha256:
        raise ValueError("Native report digest mismatch")
    native = json.loads(raw)
    if native["mode"] != "module-only-dispatch-sampling-from-retained-trial" or native["pid"] != args.pid:
        raise ValueError("Need matching native report and explicit PID")
    expected = {**native["module"], "base": int(native["module"]["base"], 16)}
    reader, layout = WindowsReader(args.pid, args.exe), None
    try:
        module = module_identity(reader, args.pid, args.exe)
        if module != expected:
            raise ValueError("Process/module creation identity mismatch")
        layout = Layout.from_file(args.exe, module["base"], module["size"], reader.read)
        globals_found, source_wrappers = [], []
        for rva in WRAPPERS:
            address = module["base"] + rva
            rows = [row for graph in native["graphs"] for row in graph["functions"]
                    if row["address"] == hex(address) and row["status"] == "captured"]
            if not rows or any(row["runtime_hex"] != rows[0]["runtime_hex"] for row in rows):
                raise ValueError("Missing/inconsistent observed factory wrapper")
            code = bytes.fromhex(rows[0]["runtime_hex"])
            if reader.read(address, len(code)) != code:
                raise ValueError("Current factory wrapper differs from retained evidence")
            globals_found.append(wrapper_global(code, address))
            source_wrappers.append({"address": hex(address), "runtime_sha256": hashlib.sha256(code).hexdigest()})
        if len(set(globals_found)) != 1:
            raise ValueError("Factory wrappers do not refer to the same global")
        global_address = globals_found[0]
        global_rva = global_address - module["base"]
        if (not 0 <= global_rva <= module["size"] - 8 or
                any(lo <= global_rva < hi for lo, hi in layout.executable_ranges)):
            raise ValueError("Global reference is not non-executable image data")
        def pointer(address):
            raw = reader.read(address, 8)
            if raw is None or len(raw) != 8:
                raise ValueError("Unobserved pointer read")
            return struct.unpack("<Q", raw)[0]
        obj = pointer(global_address)
        if not 0x10000 <= obj < 0x800000000000 or obj % 4:
            raise ValueError("Global object pointer is not a bounded candidate")
        vtable = pointer(obj)
        if not readonly_candidate(layout, vtable, max(SLOTS) + 8):
            raise ValueError("Global dispatch table is not inside verified read-only image data")
        roots = [{"label": f"observed_factory_global_dispatch_slot+{slot:#x}",
                  "address": hex(pointer(vtable + slot)), "slot": slot} for slot in SLOTS]
        graph = snapshot_graph(reader.read, layout, roots,
                               Budget(max_functions=48, max_total_bytes=131072, max_depth=1))
        leaves = collect_leaf_windows(reader.read, layout, roots)
        if (pointer(global_address) != obj or pointer(obj) != vtable or
                any(pointer(vtable + root["slot"]) != int(root["address"], 16) for root in roots) or
                module_identity(reader, args.pid, args.exe) != module):
            raise ValueError("Global dispatch/process identity changed during sample")
        result = {"mode": "read-only-observed-factory-global-dispatch", "pid": args.pid,
                  "module": native["module"], "source_sha256": args.native_sha256,
                  "source_wrappers": source_wrappers, "global_address": hex(global_address),
                  "global_object_address": hex(obj), "vtable_address": hex(vtable),
                  "graphs": [graph], "leaf_windows": leaves, "tables": [],
                  "gpu_pixels_verified": False, "game_memory_written": False,
                  "limitations": ["Only the instruction-derived global object's first eight vptr bytes are read from heap.",
                                   "Dispatch slots are instruction-observed locations, not recovered method names or permission to call them.",
                                   "Native instructions are not runtime execution traces or proof of captured pixels; indirect targets remain unresolved.",
                                   "No game calls, COM/RHI access, capture creation, GPU copy/readback or manual resource destruction occurs."]}
    finally:
        if layout is not None:
            layout.close()
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "global_address": result["global_address"], "roots": graph["roots"],
                      "functions": len(graph["functions"]), "pending": graph["pending_addresses"]}, indent=2))


if __name__ == "__main__":
    main()
