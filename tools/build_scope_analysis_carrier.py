"""Build a NON-DEPLOYABLE sparse PE from pinned, retained native scope samples.

Never executes/loads the result. Missing bytes are synthetic INT3 padding;
exports are analyst labels, not recovered symbols. No source game file changes.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct


def align(value, size):
    return (value + size - 1) // size * size


def retained_ranges(document):
    if document["mode"] in {"module-only-dispatch-sampling-from-retained-trial",
                            "read-only-observed-factory-global-dispatch",
                            "read-only-scope-trial-policy-and-proxy-factory"}:
        graphs = document["graphs"]
        leaves = document["leaf_windows"]
        tables = document["tables"]
    elif document["mode"] == "live-read-only-user-started-scope-trial-observer":
        graphs = [document["evidence"]["active_scene_dispatch"]["graph"]]
        leaves, tables = [], []
    else:
        raise ValueError("Unsupported retained report kind")
    base, size = int(document["module"]["base"], 16), document["module"]["size"]
    records = []
    for graph in graphs:
        if graph is None:
            continue
        for row in graph["functions"]:
            if row["status"] == "captured":
                records.append((int(row["address"], 16) - base, bytes.fromhex(row["runtime_hex"]), "code_extent"))
    for row in leaves:
        records.append((int(row["address"], 16) - base, bytes.fromhex(row["runtime_hex"]), "opaque_code_window"))
    for row in tables:
        records.append((int(row["address"], 16) - base, bytes.fromhex(row["raw_hex"]), "candidate_table_data"))
    if not records or len(records) > 256 or any(not data or not 0x1000 <= rva < rva + len(data) <= size
                                               for rva, data, kind in records):
        raise ValueError("Retained ranges exceed module/sample budget")
    return base, records


def build_image(base, ranges):
    import pefile
    pages, observed, exports = {}, {}, set()
    for rva, data, kind in ranges:
        if kind not in {"code_extent", "opaque_code_window", "candidate_table_data"}:
            raise ValueError("Unknown retained range kind")
        code = kind != "candidate_table_data"
        if code:
            exports.add(rva)
        for index, value in enumerate(data):
            address = rva + index
            if address in observed and observed[address] != value:
                raise ValueError("Overlapping samples disagree; never silently replace evidence")
            observed[address] = value
            page = address // 4096 * 4096
            if page in pages and pages[page][0] != code:
                raise ValueError("Code/data page conflict")
            pages.setdefault(page, (code, bytearray(b"\xcc" * 4096)))[1][address - page] = value
    # Merge adjacent pages of the same kind to keep the PE section table bounded.
    groups = []
    for rva, (code, data) in sorted(pages.items()):
        if groups and groups[-1][0] + len(groups[-1][2]) == rva and groups[-1][1] == code:
            groups[-1][2].extend(data)
        else:
            groups.append((rva, code, bytearray(data)))
    if not groups or len(groups) > 80 or len(exports) > 256:
        raise ValueError("Sparse carrier budget exceeded")
    export_rva = align(groups[-1][0] + len(groups[-1][2]), 4096)
    targets = sorted(exports)
    # Synthetic export directory gives offline analyzers explicit entry seeds.
    count = len(targets)
    directory = bytearray(40 + count * 10)
    dll_name = len(directory)
    directory.extend(b"scope_observed_samples_NOT_A_MOD\0")
    names = []
    for rva in targets:
        names.append(export_rva + len(directory))
        directory.extend(f"observed_rva_{rva:08x}".encode() + b"\0")
    struct.pack_into("<IIHHIIIIIII", directory, 0, 0, 0, 0, 0, export_rva + dll_name, 1, count, count,
                     export_rva + 40, export_rva + 40 + count * 4, export_rva + 40 + count * 8)
    for index, (target, name) in enumerate(zip(targets, names)):
        struct.pack_into("<I", directory, 40 + index * 4, target)
        struct.pack_into("<I", directory, 40 + count * 4 + index * 4, name)
        struct.pack_into("<H", directory, 40 + count * 8 + index * 2, index)
    export_size = len(directory)
    groups.append((export_rva, False, directory))
    headers_size = align(0x80 + 24 + 240 + len(groups) * 40, 512)
    raw = bytearray(headers_size)
    raw[:2] = b"MZ"
    struct.pack_into("<I", raw, 0x3c, 0x80)
    raw[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", raw, 0x84, 0x8664, len(groups), 0, 0, 0, 240, 0x2022)
    opt = 0x98
    struct.pack_into("<H", raw, opt, 0x20b)
    struct.pack_into("<I", raw, opt + 16, 0)  # Never an executable entry point.
    struct.pack_into("<Q", raw, opt + 24, base)
    struct.pack_into("<II", raw, opt + 32, 4096, 512)
    struct.pack_into("<HH", raw, opt + 40, 6, 0)
    struct.pack_into("<II", raw, opt + 56, align(export_rva + export_size, 4096), headers_size)
    struct.pack_into("<H", raw, opt + 68, 3)
    struct.pack_into("<I", raw, opt + 108, 16)
    struct.pack_into("<II", raw, opt + 112, export_rva, export_size)
    for index, (rva, code, data) in enumerate(groups):
        offset = len(raw)
        extent = align(len(data), 512)
        name = (f".c{index:03x}" if code else f".d{index:03x}").encode().ljust(8, b"\0")
        struct.pack_into("<8sIIIIIIHHI", raw, 0x188 + index * 40, name, len(data), rva, extent, offset,
                         0, 0, 0, 0, 0x60000020 if code else 0x40000040)
        raw.extend(data)
        raw.extend(bytes(extent - len(data)))
    image = bytes(raw)
    pe = pefile.PE(data=image)
    try:
        if pe.OPTIONAL_HEADER.AddressOfEntryPoint != 0 or pe.OPTIONAL_HEADER.ImageBase != base:
            raise ValueError("Carrier header verification failed")
        for rva, data, kind in ranges:
            if pe.get_data(rva, len(data)) != data:
                raise ValueError("Carrier changed observed bytes")
    finally:
        pe.close()
    return image, len(observed), len(groups)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", required=True, type=Path)
    parser.add_argument("--source-sha256", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest_path = args.output.with_suffix(".manifest.json")
    if (len(args.source) != len(args.source_sha256) or args.output.exists() or manifest_path.exists()
            or not args.output.parent.is_dir()):
        parser.error("Need paired pinned source identities and new output/manifest")
    base, all_ranges, sources, mapping = None, [], [], []
    for path, expected in zip(args.source, args.source_sha256):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Source digest mismatch")
        current_base, ranges = retained_ranges(json.loads(raw))
        if base is not None and current_base != base:
            raise ValueError("Different historical image bases; relocation is not invented")
        base = current_base
        all_ranges.extend(ranges)
        sources.append({"path": str(path.resolve()), "sha256": expected})
        mapping.extend({"rva": hex(rva), "bytes": len(data), "kind": kind, "source": str(path.resolve()),
                        "sha256": hashlib.sha256(data).hexdigest()} for rva, data, kind in ranges)
    image, observed, sections = build_image(base, all_ranges)
    with args.output.open("xb") as stream:
        stream.write(image)
    manifest = {"mode": "derived_offline_analysis_carrier_not_a_mod", "historical_base": hex(base),
                "carrier_sha256": hashlib.sha256(image).hexdigest(), "carrier_bytes": len(image),
                "observed_unique_bytes": observed, "sections": sections, "sources": sources, "observed_ranges": mapping,
                "limitations": ["NOT deployable. Never loaded/executed or installed. Entry point is zero.",
                                 "Sparse original-relative native samples; absent code/imports/unwind/data remain unknown.",
                                 "All padding and export directory/labels are synthetic analyst scaffolding, not observed source bytes.",
                                 "Opaque windows can include unrelated trailing code. Decompilation does not establish runtime execution or GPU pixels."]}
    with manifest_path.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    print(json.dumps({key: manifest[key] for key in ("carrier_sha256", "carrier_bytes", "observed_unique_bytes", "sections")}, indent=2))


if __name__ == "__main__":
    main()
