"""Bounded VM_READ snapshots for capture APIs and direct native callees.

Only an explicitly selected, already-running PID may be read by collect_live.
No target function, hook, thread, renderer or allocator is invoked. Saved bytes
are evidence for subsequent offline analysis, not callable ABIs or a capture.
"""

from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
import hashlib
import struct
from pathlib import Path


EXE_SHA256 = "57c5dc7b2636097a8aa9bd63749be91062941926bc04935310972cda02a9ef56"
ROOTS = (
    "Engine.SceneCapture2DComponent.SetView",
    "Engine.SceneCaptureComponent.SetFrameRate",
    "Engine.SceneCapture2DComponent.SetCaptureParameters",
    "Engine.Actor.AttachComponent",
    "Engine.Actor.DetachComponent",
    "Engine.TextureRenderTarget2D.Create",
)


def header_read_size(declared_size, pe_offset, optional_size, section_count):
    if (not 0 < declared_size <= 65536 or not 0 <= pe_offset <= 65536 or
            not 0 < optional_size <= 4096 or not 1 <= section_count <= 128):
        raise ValueError("Invalid bounded PE header/section count")
    size = max(declared_size, pe_offset + 4 + 20 + optional_size + section_count * 40)
    if size > 65536:
        raise ValueError("PE section table exceeds header-read budget")
    return size


def validate_header_sections(disk, live, header):
    """Admit only the observed zero-filled .bind descriptor past SizeOfHeaders.

    No differing mapped section or core PE identity is ignored. The omitted
    disk-only section is excluded from permitted code reads.
    """
    if disk["core"] != live["core"]:
        raise ValueError("Disk/live core PE identities differ")
    expected, observed = disk["sections"], live["sections"]
    missing = []
    if expected != observed:
        if len(expected) != len(observed) + 1 or expected[:-1] != observed:
            raise ValueError("Disk/live mapped section identities differ")
        tail = expected[-1]
        offset = tail["header_offset"]
        if (tail["name"] != ".bind" or offset < disk["headers_size"] or
                offset + 40 > len(header) or header[offset:offset + 40] != bytes(40)):
            raise ValueError("Unvalidated missing section descriptor")
        missing = [tail["name"]]
    return {"status": "matched" if not missing else "mapped_sections_match_with_zero_unmapped_bind_descriptor",
            "unobserved_disk_sections_excluded": missing,
            "observed_sections": [section["name"] for section in observed]}


def pe_identity(image):
    return {"core": (image.FILE_HEADER.Machine, image.FILE_HEADER.TimeDateStamp,
                     image.OPTIONAL_HEADER.Magic, image.OPTIONAL_HEADER.SizeOfImage,
                     image.OPTIONAL_HEADER.SizeOfHeaders, image.FILE_HEADER.NumberOfSections),
            "headers_size": image.OPTIONAL_HEADER.SizeOfHeaders,
            "sections": [{"name": s.Name.rstrip(b"\0").decode("ascii"), "rva": s.VirtualAddress,
                          "virtual_size": s.Misc_VirtualSize, "flags": s.Characteristics,
                          "raw_offset": s.PointerToRawData, "raw_size": s.SizeOfRawData,
                          "header_offset": s.get_file_offset()} for s in image.sections]}


@dataclass(frozen=True)
class Budget:
    max_functions: int = 48
    max_function_bytes: int = 16384
    max_total_bytes: int = 131072
    max_depth: int = 2

    def validate(self):
        values = (self.max_functions, self.max_function_bytes, self.max_total_bytes, self.max_depth)
        if any(type(value) is not int for value in values) or not (
                1 <= self.max_functions <= 64 and 1 <= self.max_function_bytes <= 32768 and
                1 <= self.max_total_bytes <= 262144 and 0 <= self.max_depth <= 3):
            raise ValueError("Invalid bounded native-capture budget")


class Layout:
    def __init__(self, base, size, executable_ranges, functions, disk_read=None):
        if base < 0x10000 or not 0 < size <= 128_000_000:
            raise ValueError("Invalid native image range")
        self.base, self.size = base, size
        self.executable_ranges = tuple(executable_ranges)
        self.functions = tuple(sorted(functions))
        self.starts = tuple(start for start, end in self.functions)
        self.disk_read = disk_read
        self._pe = None
        self.header_validation = {"status": "not_observed"}
        self.readonly_data_ranges = ()
        for start, end in self.executable_ranges:
            if not 0 <= start < end <= size:
                raise ValueError("Invalid executable section range")
        previous_end = 0
        for start, end in self.functions:
            if start < previous_end or not 0 <= start < end <= size:
                raise ValueError("Invalid/overlapping unwind ranges")
            previous_end = end

    def extent(self, address):
        start, end = self.containing_extent(address)
        if start != address - self.base:
            raise ValueError("Target is not an exact PE unwind-function entry")
        return start, end

    def containing_extent(self, address):
        rva = address - self.base
        index = bisect_right(self.starts, rva) - 1
        if index < 0 or not self.functions[index][0] <= rva < self.functions[index][1]:
            raise ValueError("Target has no containing PE unwind extent")
        start, end = self.functions[index]
        if not any(low <= start < end <= high for low, high in self.executable_ranges):
            raise ValueError("Function is not entirely in an executable section")
        return start, end

    @classmethod
    def from_file(cls, path, base, module_size, read):
        import pefile
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != EXE_SHA256:
            raise ValueError("Executable build does not match the investigated version")
        pe = pefile.PE(data=raw, fast_load=True)
        try:
            size = pe.OPTIONAL_HEADER.SizeOfImage
            header_size = pe.OPTIONAL_HEADER.SizeOfHeaders
            if size != module_size or not 0 < header_size <= 65536:
                raise ValueError("Module size/header does not match the disk image")
            # This shipped PE's last (.bind) section descriptor extends past
            # its declared SizeOfHeaders. Read the complete bounded table,
            # rather than silently dropping that descriptor in pefile.
            read_size = header_read_size(header_size, pe.DOS_HEADER.e_lfanew,
                                         pe.FILE_HEADER.SizeOfOptionalHeader, pe.FILE_HEADER.NumberOfSections)
            header = read(base, read_size)
            if header is None or len(header) != read_size:
                raise ValueError("Cannot validate the live module headers")
            live = pefile.PE(data=header, fast_load=True)
            try:
                validation = validate_header_sections(pe_identity(pe), pe_identity(live), header)
                if pe.FILE_HEADER.Machine != 0x8664:
                    raise ValueError("Expected x86-64 PE")
                # Never authorize reads in a disk-only executable section.
                ranges = [(s.VirtualAddress, s.VirtualAddress + s.Misc_VirtualSize)
                          for s in live.sections if s.Characteristics & 0x20000000]
                readonly_ranges = [(s.VirtualAddress, s.VirtualAddress + s.Misc_VirtualSize)
                                   for s in live.sections if s.Characteristics & 0x40000000 and
                                   not s.Characteristics & 0xA0000000]
            finally:
                live.close()
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXCEPTION"]])
            entries = getattr(pe, "DIRECTORY_ENTRY_EXCEPTION", [])
            if not 1 <= len(entries) <= 300000:
                raise ValueError("Missing/oversized PE unwind table")
            result = cls(base, size, ranges,
                         [(e.struct.BeginAddress, e.struct.EndAddress) for e in entries], pe.get_data)
            result._pe = pe
            result.header_validation = validation
            result.readonly_data_ranges = tuple(readonly_ranges)
            return result
        except BaseException:
            pe.close()
            raise

    def close(self):
        if self._pe is not None:
            self._pe.close()
            self._pe = None


def decode_flows(code, address):
    from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CS_GRP_JUMP
    from capstone.x86 import X86_OP_IMM
    decoder = Cs(CS_ARCH_X86, CS_MODE_64)
    decoder.detail = True
    instructions = list(decoder.disasm(code, address))
    flows = []
    for instruction in instructions:
        is_jump = instruction.group(CS_GRP_JUMP)
        if instruction.mnemonic != "call" and not is_jump:
            continue
        direct = len(instruction.operands) == 1 and instruction.operands[0].type == X86_OP_IMM
        target = instruction.operands[0].imm if direct else None
        if is_jump and target is not None and address <= target < address + len(code):
            continue  # Local control flow, not another function's entry.
        flows.append({"source": hex(instruction.address), "kind": "branch" if is_jump else "call",
                      "mnemonic": instruction.mnemonic,
                      "target": hex(target) if target is not None else None,
                      "operand": instruction.op_str})
    complete = sum(item.size for item in instructions) == len(code)
    if complete and instructions:
        last = instructions[-1]
        terminal = {"ret", "retf", "iret", "iretd", "iretq", "jmp", "ljmp", "ud2", "int3", "hlt"}
        if last.mnemonic not in terminal:
            flows.append({"source": hex(last.address), "kind": "fallthrough", "mnemonic": last.mnemonic,
                          "target": hex(address + len(code)), "operand": "next unwind extent candidate"})
    return {"complete_linear_decode": complete,
            "instruction_count": len(instructions), "flows": flows}


def snapshot_graph(read, layout, roots, budget=Budget(), decoder=decode_flows):
    budget.validate()
    if not 1 <= len(roots) <= 16:
        raise ValueError("Need a bounded explicit root list")
    queue = deque((int(root["address"], 16), 0) for root in roots)
    records, seen, retained, read_bytes = [], set(), 0, 0
    while queue and len(records) < budget.max_functions:
        address, depth = queue.popleft()
        if address in seen:
            continue
        seen.add(address)
        record = {"address": hex(address), "depth": depth}
        records.append(record)
        try:
            start, end = layout.extent(address)
            size = end - start
            record.update(begin_rva=hex(start), end_rva=hex(end), bytes=size)
            if size > budget.max_function_bytes or retained + size > budget.max_total_bytes:
                record["status"] = "byte_budget_rejected_not_clipped"
                continue
            # Charge attempted reads too, so unreadable/unstable ranges cannot
            # bypass the byte budget by never producing a retained code record.
            retained += size
            code = read(address, size)
            read_bytes += size
            again = read(address, size)
            read_bytes += size
            if code is None or again is None or len(code) != size or len(again) != size:
                raise ValueError("Native function bytes are unreadable")
            if code != again:
                record.update(status="code_changed_during_sample", first_sha256=hashlib.sha256(code).hexdigest(),
                              second_sha256=hashlib.sha256(again).hexdigest())
                continue
            record.update(status="captured", runtime_hex=code.hex(), runtime_sha256=hashlib.sha256(code).hexdigest())
            if layout.disk_read is not None:
                disk = layout.disk_read(start, size)
                if disk is not None and len(disk) == size:
                    record.update(disk_hex=disk.hex(), runtime_matches_disk=code == disk)
            decoded = decoder(code, address)
            record["decode"] = decoded
            for flow in decoded["flows"]:
                if flow["target"] is None:
                    flow["follow_status"] = "indirect_target_unresolved"
                    continue
                target = int(flow["target"], 16)
                continuation = flow["kind"] in {"branch", "fallthrough"}
                try:
                    target_start, target_end = (layout.containing_extent(target) if continuation else layout.extent(target))
                except ValueError:
                    flow["follow_status"] = "outside_scope_or_unvalidated_entry"
                    continue
                if not decoded["complete_linear_decode"]:
                    flow["follow_status"] = "partial_decode_not_followed"
                elif not continuation and depth >= budget.max_depth:
                    flow["follow_status"] = "depth_limit"
                else:
                    flow["follow_status"] = "scheduled_not_execution_observed"
                    flow["scheduled_extent_address"] = hex(layout.base + target_start)
                    queue.append((layout.base + target_start, depth if continuation else depth + 1))
        except (ValueError, OSError) as error:
            record.update(status="unvalidated", reason=str(error))
    pending = sorted({address for address, depth in queue if address not in seen})
    by_address = {entry["address"]: entry for entry in records}
    return {"roots": [{**root, "status": by_address.get(root["address"], {}).get("status", "function_budget_pending")} for root in roots],
            "functions": records, "pending_addresses": [hex(value) for value in pending],
            "budget": vars(budget), "charged_unique_bytes": retained, "code_bytes_read": read_bytes,
            "coverage": "bounded_code_samples_not_execution_or_complete_call_graph",
            "limitations": ["Only exact executable PE unwind entries in this module are read; larger bodies are rejected, not clipped.",
                            "Two identical reads are not an atomic process snapshot or runtime execution trace.",
                            "Direct call/tail-jump operands are decoded candidates; indirect calls, data dependencies and cross-module targets remain unresolved.",
                            "PE unwind entries may be fragments, not complete logical functions. Cross-extent branches/fallthroughs schedule whole containing extents at the same call depth; this is not proof of function ownership or runtime execution.",
                            "Disk/live code differences do not identify their cause; no bytes are patched or restored.",
                            "Function/depth/byte budgets bound traversal. Scheduled edges are not proof that a target was retained.",
                            "No object creation, rendering, GPU access, attachment, detachment or cleanup is exercised."]}


def module_identity(reader, pid, expected_exe):
    """Read-only module snapshot + creation time, using no VM_WRITE/full-access handle."""
    import ctypes as c
    from ctypes import wintypes as w

    class Module(c.Structure):
        _fields_ = [("dwSize", w.DWORD), ("th32ModuleID", w.DWORD), ("th32ProcessID", w.DWORD),
                    ("GlblcntUsage", w.DWORD), ("ProccntUsage", w.DWORD), ("modBaseAddr", c.c_void_p),
                    ("modBaseSize", w.DWORD), ("hModule", w.HMODULE), ("szModule", w.WCHAR * 256),
                    ("szExePath", w.WCHAR * 260)]

    api = reader.api
    api.CreateToolhelp32Snapshot.argtypes, api.CreateToolhelp32Snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    api.Module32FirstW.argtypes, api.Module32FirstW.restype = [w.HANDLE, c.POINTER(Module)], w.BOOL
    api.Module32NextW.argtypes, api.Module32NextW.restype = [w.HANDLE, c.POINTER(Module)], w.BOOL
    api.GetProcessTimes.argtypes, api.GetProcessTimes.restype = [w.HANDLE] + [c.POINTER(w.FILETIME)] * 4, w.BOOL
    api.GetExitCodeProcess.argtypes, api.GetExitCodeProcess.restype = [w.HANDLE, c.POINTER(w.DWORD)], w.BOOL
    exit_code = w.DWORD()
    if not api.GetExitCodeProcess(reader.handle, c.byref(exit_code)) or exit_code.value != 259:
        raise ValueError("Selected process is no longer active")
    times = [w.FILETIME() for _ in range(4)]
    if not api.GetProcessTimes(reader.handle, *(c.byref(value) for value in times)):
        raise OSError(c.get_last_error(), "Cannot bind process creation time")
    snapshot = api.CreateToolhelp32Snapshot(0x8 | 0x10, pid)
    if snapshot == c.c_void_p(-1).value:
        raise OSError(c.get_last_error(), "Cannot obtain read-only module snapshot")
    try:
        item = Module()
        item.dwSize = c.sizeof(Module)
        found, valid = [], api.Module32FirstW(snapshot, c.byref(item))
        count = 0
        while valid:
            count += 1
            if count > 1024:
                raise ValueError("Module inventory exceeded bound")
            if Path(item.szExePath).resolve() == expected_exe.resolve():
                if item.th32ProcessID != pid or str(item.szModule).casefold() != "borderlandsgoty.exe":
                    raise ValueError("Unexpected executable module identity")
                found.append((int(item.modBaseAddr), int(item.modBaseSize)))
            valid = api.Module32NextW(snapshot, c.byref(item))
        if len(found) != 1:
            raise ValueError("Need exactly one matching game executable module")
        return {"base": found[0][0], "size": found[0][1],
                "creation_filetime": hex((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)}
    finally:
        api.CloseHandle(snapshot)


def collect_live(reader, reflection, identity, api_report, pid, exe_path):
    from inspect_ue3_scope_details import object_path
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity changed before native snapshot")
    module = module_identity(reader, pid, exe_path)
    layout = Layout.from_file(exe_path, module["base"], module["size"], reader.read)
    roots, unresolved = [], []
    try:
        for name in ROOTS:
            entries = [entry for entry in api_report["apis"] if entry["requested"] == name]
            if len(entries) != 1 or entries[0]["status"] != "observed":
                unresolved.append({"requested": name, "reason": "missing_or_unvalidated_reflected_api"})
                continue
            entry = entries[0]
            descriptor = int(entry["object"]["address"], 16)
            if object_path(reflection, descriptor) != entry["object"]:
                raise ValueError("Function descriptor identity changed")
            flags = struct.unpack("<I", reflection.require(descriptor + 0xD0, 4))[0]
            native = reflection.pointer(descriptor + 0xF0)
            if flags != int(entry["function_flags"], 16) or not flags & 0x400 or flags & 0x40:
                raise ValueError("Function is no longer the validated local native API")
            if native != int(entry["native_entry_metadata"], 16):
                raise ValueError("Native descriptor entry changed")
            roots.append({"label": name, "address": hex(native), "descriptor": hex(descriptor),
                          "object": entry["object"], "function_flags": hex(flags)})
        if not roots:
            raise ValueError("No validated native capture roots")
        result = snapshot_graph(reader.read, layout, roots)
        if reflection.identity(identity[0]) != identity or module_identity(reader, pid, exe_path) != module:
            raise ValueError("Process/module/equipped identity changed during native snapshot")
        # Revalidate root descriptors as well as code bytes; do not silently
        # accept hook/rebinding changes that happened between sampling phases.
        for root in roots:
            descriptor = int(root["descriptor"], 16)
            if (reflection.pointer(descriptor + 0xF0) != int(root["address"], 16) or
                    object_path(reflection, descriptor) != root["object"] or
                    struct.unpack("<I", reflection.require(descriptor + 0xD0, 4))[0] != int(root["function_flags"], 16)):
                raise ValueError("Native root descriptor changed during snapshot")
        return {"mode": "live-read-only-native-capture-graph", "exe_sha256": EXE_SHA256,
                "module": {**module, "base": hex(module["base"])}, "unresolved_roots": unresolved,
                "header_validation": layout.header_validation,
                **result}
    finally:
        layout.close()
