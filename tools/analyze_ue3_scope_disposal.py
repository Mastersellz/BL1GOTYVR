"""Offline, build-pinned SDK/PDB analysis of retained capture disposal flags.

No game process is opened and no target code is loaded/executed. llvm-pdbutil
reads the supplied PDB as data; pefile/Capstone inspect the DLL as data. This
does not validate native actor destruction or renderer/GC resource retirement.
"""

import argparse
import hashlib
import json
import re
import struct
import subprocess
import uuid
from pathlib import Path


SDK_SHA256 = "3f70206945ea78a1be842ba1f855790f043604502d594bb4a7316f908609b77f"
PROCEDURES = {
    "field_mask_getter": ("?FieldMask@ZBoolProperty@unreal@unrealsdk@@QEBAAEBIXZ", 856688, 28),
    "bool_offsets_getter": ("?get@Offsets@ZBoolProperty@unreal@unrealsdk@@SAGPEQ1234@G@Z", 856800, 25),
    "bool_value_getter": ("?get@?$PropTraits@VZBoolProperty@unreal@unrealsdk@@@unreal@unrealsdk@@SA_NPEBVZBoolProperty@23@_KAEBV?$UnrealPointer@X@23@@Z", 856736, 45),
    "bl1e_offsets_getter": ("?get_offsets@BL1EHook@game@unrealsdk@@UEBAAEBUOffsetList@offsets@unreal@3@XZ", 594864, 8),
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def derive_flags(defaults, mask_offset):
    if defaults.get("mode") != "live-read-only-capture-defaults":
        raise ValueError("Expected retained capture-defaults report")
    candidates = [entry for entry in defaults["live"]["templates"] if
                  entry["requested"] == "Engine.SceneCapture2DActor" and entry["status"] == "observed"]
    if len(candidates) != 1:
        raise ValueError("No unique retained capture actor template")
    template = candidates[0]
    if template["object"]["path"] != "Engine.Default__SceneCapture2DActor":
        raise ValueError("Unexpected capture actor template path")
    result = []
    for name in ("bStatic", "bNoDelete"):
        fields = [field for field in template["fields"] if field["name"] == name]
        if len(fields) != 1:
            raise ValueError("Missing/ambiguous disposal field")
        field = fields[0]
        if (field["type"] != "BoolProperty" or field["owner"] != "Actor" or
                field["size"] != 4 or field["dimension"] != 1):
            raise ValueError("Unsupported bool storage extent/type")
        raw = bytes.fromhex(field["raw_hex"])
        tail = bytes.fromhex(field["descriptor_tail_hex"])
        offset = mask_offset - field["descriptor_tail_offset"]
        if len(raw) != 4 or offset < 0 or offset + 4 > len(tail):
            raise ValueError("Mask not contained in retained descriptor bytes")
        mask = struct.unpack_from("<I", tail, offset)[0]
        if mask == 0 or mask & (mask - 1):
            raise ValueError("Expected one nonzero bool mask bit")
        word = struct.unpack("<I", raw)[0]
        result.append({"name": name, "storage_offset": field["offset"],
                       "storage_word": hex(word), "mask": hex(mask),
                       "historical_value_derived": bool(word & mask)})
    return result


def pdb_dump(tool, pdb, *options):
    result = subprocess.run([tool, "dump", *options, str(pdb)], capture_output=True,
                            check=True, timeout=60)
    if len(result.stdout) > 32_000_000:
        raise ValueError("Unexpectedly large PDB dump")
    return result.stdout.decode("utf-8", errors="strict")


def analyze(sdk, pdb, defaults_path, tool):
    if digest(sdk) != SDK_SHA256:
        raise ValueError("Unrecognized SDK binary: build-specific analysis refused")
    import pefile
    from capstone import Cs, CS_ARCH_X86, CS_MODE_64

    pe = pefile.PE(str(sdk))
    try:
        records = []
        for entry in getattr(pe, "DIRECTORY_ENTRY_DEBUG", []):
            if entry.struct.Type != 2:
                continue
            raw = pe.get_data(entry.struct.AddressOfRawData, entry.struct.SizeOfData)
            if raw[:4] == b"RSDS" and len(raw) >= 24:
                records.append((str(uuid.UUID(bytes_le=raw[4:20])).upper(), struct.unpack_from("<I", raw, 20)[0]))
        summary = pdb_dump(tool, pdb, "--summary")
        match = re.search(r"GUID:\s*\{([^}]+)\}", summary)
        age = re.search(r"Age:\s*(\d+)", summary)
        if len(records) != 1 or not match or not age or records[0] != (match[1].upper(), int(age[1])):
            raise ValueError("DLL RSDS identity does not match PDB GUID/age")
        publics = pdb_dump(tool, pdb, "--publics")
        section = pe.sections[0]
        if section.Name.rstrip(b"\0") != b".text" or section.VirtualAddress != 0x1000:
            raise ValueError("Unexpected PDB section mapping")
        decoder = Cs(CS_ARCH_X86, CS_MODE_64)
        base = pe.OPTIONAL_HEADER.ImageBase
        procedures = {}
        for label, (symbol, offset, size) in PROCEDURES.items():
            pattern = re.escape("`" + symbol + "`") + r"\s+flags = function, addr = 0001:" + f"{offset:06d}" + r"\b"
            if len(re.findall(pattern, publics)) != 1:
                raise ValueError(f"PDB symbol/address mismatch: {label}")
            rva = section.VirtualAddress + offset
            code = pe.get_data(rva, size)
            instructions = list(decoder.disasm(code, base + rva))
            if sum(item.size for item in instructions) != size:
                raise ValueError("Incomplete static procedure decode")
            procedures[label] = {"pdb_symbol": symbol, "pdb_section": 1, "pdb_offset": offset,
                                 "rva": hex(rva), "bytes_hex": code.hex(),
                                 "assembly": [f"{item.address:#x}: {item.mnemonic} {item.op_str}" for item in instructions]}
        # Matched build + inspected getter: BL1EHook::get_offsets returns this
        # immutable table. ZBoolProperty::Offsets::get reads uint16 at +0x3e.
        table_rva, table_size, member_offset = 0x1810E0, 112, 0x3E
        table = pe.get_data(table_rva, table_size)
        mask_offset = struct.unpack_from("<H", table, member_offset)[0]
        if len(table) != table_size or mask_offset != 0xB8:
            raise ValueError("Build-pinned FieldMask table entry changed")
        types = {index: pdb_dump(tool, pdb, "--types", "--type-index=" + index)
                 for index in ("0x68ED", "0x6985", "0x6987")}
        flags = derive_flags(json.loads(defaults_path.read_text(encoding="utf-8")), mask_offset)
        return {"mode": "offline-sdk-disposal-analysis", "sdk_sha256": SDK_SHA256,
                "pdb_sha256": digest(pdb), "defaults_sha256": digest(defaults_path),
                "pdb_identity": {"guid": records[0][0], "age": records[0][1]},
                "pdb_summary": summary, "pdb_type_records": types, "procedures": procedures,
                "offset_table": {"rva": hex(table_rva), "raw_hex": table.hex(),
                                 "bool_offsets_member": member_offset, "field_mask_offset": mask_offset},
                "historical_actor_flags": flags,
                "actor_probe_disposal_gate": "reject" if any(f["historical_value_derived"] for f in flags) else "not_rejected_by_these_flags_only",
                "limitations": ["Static SDK/PDB analysis and derived historical data, not runtime execution.",
                                "Layout is pinned to this exact SDK build and its Borderlands Enhanced offset table.",
                                "Does not prove Spawn/Destroy semantics, render-thread retirement, GC safety or GPU output.",
                                "No protected flag was cleared; no game process was opened."]}
    finally:
        pe.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", required=True, type=Path)
    parser.add_argument("--pdb", required=True, type=Path)
    parser.add_argument("--defaults", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--llvm-pdbutil", default="llvm-pdbutil")
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be a new file in an existing directory")
    result = analyze(args.sdk, args.pdb, args.defaults, args.llvm_pdbutil)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": digest(args.output),
                      "flags": result["historical_actor_flags"],
                      "disposal_gate": result["actor_probe_disposal_gate"]}, indent=2))


if __name__ == "__main__":
    main()
