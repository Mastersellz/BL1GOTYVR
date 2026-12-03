"""Read module-only native dispatch candidates from an observed scope trial.

No trial is started. No saved heap pointer is dereferenced: the saved resource
window only nominates candidate vtable addresses inside verified read-only image
sections. Candidates are NOT recovered C++ layouts or callable private APIs.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from inspect_ue3_scopes import WindowsReader
from inspect_ue3_capture_native import Budget, Layout, module_identity, snapshot_graph


def readonly_candidate(layout, address, size):
    rva = address - layout.base
    return address % 8 == 0 and any(lo <= rva and rva + size <= hi for lo, hi in layout.readonly_data_ranges)


def nominate_tables(trial, layout):
    windows = trial["evidence"]["resource_pointer_windows"]["windows"]
    root = trial["evidence"]["opaque_resource_address"]
    matches = [row for row in windows if row["address"] == root and row["depth"] == 0]
    if len(matches) != 1 or matches[0]["bytes"] != 256 or not matches[0]["same_on_second_read"]:
        raise ValueError("Need one stable retained root resource window")
    raw = bytes.fromhex(matches[0]["raw_hex"])
    if len(raw) != 256:
        raise ValueError("Invalid retained root extent")
    candidates = []
    # This UE3 build uses four-byte member packing even for some pointer-sized
    # secondary subobjects. The captured init body adjusts this by +0x64/+0x7c.
    # Scan four-byte offsets without asserting that each hit is a C++ vptr.
    for offset in range(0, 192, 4):
        address = struct.unpack_from("<Q", raw, offset)[0]
        if readonly_candidate(layout, address, 64):
            candidates.append({"label": f"retained_resource_window+{offset:#x}_vtable_candidate",
                               "address": hex(address), "source_offset": offset})
    if not 1 <= len(candidates) <= 3:
        raise ValueError("Resource read-only pointer candidates exceed the selected table budget")
    return candidates


def collect_tables(read, layout, candidates):
    tables, roots = [], []
    for candidate in candidates:
        address = int(candidate["address"], 16)
        if not readonly_candidate(layout, address, 64):
            raise ValueError("Table candidate outside read-only image data")
        raw = read(address, 64)
        if raw is None or len(raw) != 64 or read(address, 64) != raw:
            raise ValueError("Candidate table unreadable or changed")
        entries = []
        for index, (target,) in enumerate(struct.iter_unpack("<Q", raw)):
            rva = target - layout.base
            executable = any(lo <= rva < hi for lo, hi in layout.executable_ranges)
            entry = {"slot": index * 8, "address": hex(target), "in_executable_section": executable}
            entries.append(entry)
            if executable:
                roots.append({"label": candidate["label"] + f"_slot+{index * 8:#x}", "address": hex(target)})
        tables.append({**candidate, "raw_hex": raw.hex(), "entries": entries})
    return tables, roots


def collect_leaf_windows(read, layout, roots):
    result, seen = [], set()
    for root in roots:
        address = int(root["address"], 16)
        if address in seen:
            continue
        seen.add(address)
        try:
            layout.extent(address)
            continue
        except ValueError:
            pass
        rva = address - layout.base
        if not any(lo <= rva and rva + 64 <= hi for lo, hi in layout.executable_ranges):
            continue
        raw = read(address, 64)
        if raw is not None and len(raw) == 64 and read(address, 64) == raw:
            result.append({**root, "rva": hex(rva), "bytes": 64, "runtime_hex": raw.hex(),
                           "runtime_sha256": hashlib.sha256(raw).hexdigest(),
                           "coverage": "opaque_executable_window_not_verified_function_extent"})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--trial-sha256", required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Need new output in existing directory")
    raw = args.trial.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.trial_sha256:
        raise ValueError("Trial evidence identity mismatch")
    trial = json.loads(raw)
    if (trial["mode"] != "live-read-only-user-started-scope-trial-observer" or
            trial["status"] != "bounded_resource_evidence_saved_not_pixels" or trial["pid"] != args.pid):
        raise ValueError("Need matching explicit PID and observed bounded trial")
    reader, layout = WindowsReader(args.pid, args.exe), None
    try:
        module = module_identity(reader, args.pid, args.exe)
        expected = {**trial["module"], "base": int(trial["module"]["base"], 16)}
        if module != expected:
            raise ValueError("Process creation/module identity no longer matches trial")
        layout = Layout.from_file(args.exe, module["base"], module["size"], reader.read)
        tables, roots = collect_tables(reader.read, layout, nominate_tables(trial, layout))
        graphs = [snapshot_graph(reader.read, layout, roots[index:index + 16],
                                 Budget(max_functions=32, max_total_bytes=65536, max_depth=1))
                  for index in range(0, len(roots), 16)]
        leaves = collect_leaf_windows(reader.read, layout, roots)
        if module_identity(reader, args.pid, args.exe) != module:
            raise ValueError("Process identity changed during collection")
        for table in tables:
            if reader.read(int(table["address"], 16), 64) != bytes.fromhex(table["raw_hex"]):
                raise ValueError("Candidate table changed during collection")
        result = {"mode": "module-only-dispatch-sampling-from-retained-trial", "pid": args.pid,
                  "module": trial["module"], "trial_sha256": args.trial_sha256,
                  "tables": tables, "graphs": graphs, "leaf_windows": leaves,
                  "game_memory_written": False, "live_heap_read": False, "gpu_pixels_verified": False,
                  "limitations": ["Retained resource bytes only nominate module-data candidates; secondary subobject types/ownership are unknown.",
                                   "Only eight slots per candidate table. Graphs retain bounded native instructions, not execution traces.",
                                   "No heap access, COM/native calls, RHI access, resource lifecycle operations or rendering occurs.",
                                   "Opaque 64-byte leaf windows may include unrelated trailing instructions; do not treat them as function extents."]}
    finally:
        if layout is not None:
            layout.close()
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "tables": len(tables), "graphs": len(graphs), "leaf_windows": len(leaves)}, indent=2))


if __name__ == "__main__":
    main()
