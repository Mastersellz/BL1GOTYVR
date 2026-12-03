"""Read-only scope investigation; never launches the game or calls UE3 functions.

Default: inspect an existing mod log offline. --pid explicitly opts into reading
an already-running BorderlandsGOTY.exe. Output files must not already exist.
The reflection layout is BL1 Enhanced-specific; failed validation stops sampling.
"""

import argparse
import hashlib
import json
import math
import re
import struct
from pathlib import Path


OPTIC = re.compile(r"scope|sight|zoom|DefinitionData|PartListCollection", re.I)
SCHEMA = re.compile(
    r"SceneCapture|TextureRenderTarget2D|WeaponDefinitionData|WeaponPartDefinition|"
    r"WeaponTypeDefinition|WeaponGestalt", re.I
)
SCHEMA_FIELD = re.compile(r"scope|sight|zoom|capture|texture|render|target|mesh|material|socket|bone|part|fov", re.I)
PROPERTY = re.compile(
    r"\[WeaponProps\] (?P<owner>\w+)\.(?P<name>\w+) type=(?P<type>\w+) "
    r"offset=\+0x(?P<offset>[0-9A-Fa-f]+) size=(?P<size>\d+)"
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def log_inventory(text):
    arrays = {}
    for kind in ("GNames", "GObjects"):
        matches = list(re.finditer(
            rf"{kind} candidate at ([0-9A-Fa-f]+): count=(\d+)", text
        ))
        if matches:
            arrays[kind] = int(matches[-1][1], 16)
    properties = {}
    for match in PROPERTY.finditer(text):
        if OPTIC.search(match["name"]):
            entry = match.groupdict()
            entry["offset"] = int(entry["offset"], 16)
            entry["size"] = int(entry["size"])
            properties[(entry["owner"], entry["name"])] = entry
    profiles = sorted(set(re.findall(
        r"Weapon aim profile active:.*? name=(\S+)", text
    )))
    return {"array_addresses_from_log": arrays,
            "historical_properties": list(properties.values()),
            "historical_weapon_mesh_names": profiles,
            "limitations": [
                "Log offsets/names are historical candidates, not live field bindings.",
                "A weapon family/mesh name does not prove that a scope is fitted.",
                "No optic centre, radius, eye relief or capture function is validated by this log.",
            ]}


class Reflection:
    """Bounded reader over a supplied read(address,size) callback; no write API."""

    def __init__(self, read, names_address, objects_address):
        self.read = read
        self.names_data, self.names_count = self.array(names_address, 1_000_000)
        objects_data, count = self.array(objects_address, 2_000_000)
        raw = self.require(objects_data, count * 8)
        self.objects = {p[0] for p in struct.iter_unpack("<Q", raw) if p[0] >= 0x10000}
        self.names_cache = {}
        self.schemas = {}

    def require(self, address, size):
        if address < 0x10000 or not 0 < size <= 16_000_000:
            raise ValueError("Invalid address/read size")
        data = self.read(address, size)
        if data is None or len(data) != size:
            raise ValueError(f"Unreadable memory at 0x{address:X}")
        return data

    def array(self, address, maximum):
        pointer, count, capacity = struct.unpack("<Qii", self.require(address, 16))
        if pointer < 0x10000 or not 0 < count <= maximum or not count <= capacity <= maximum * 2:
            raise ValueError("Invalid UE3 array header")
        return pointer, count

    def pointer(self, address):
        return struct.unpack("<Q", self.require(address, 8))[0]

    def name(self, index):
        if not 0 <= index < self.names_count:
            raise ValueError("FName index out of range")
        if index not in self.names_cache:
            pointer = self.pointer(self.names_data + index * 8)
            raw = self.require(pointer + 0x14, 128).split(b"\0", 1)[0]
            name = raw.decode("ascii")
            if not name or any(ord(c) < 32 or ord(c) > 126 for c in name):
                raise ValueError("Invalid FName text/layout")
            self.names_cache[index] = name
        return self.names_cache[index]

    def object_name(self, obj):
        if obj not in self.objects:
            raise ValueError("Pointer is not in this GObjects snapshot")
        index, number = struct.unpack("<ii", self.require(obj + 0x48, 8))
        if number < 0:
            raise ValueError("Invalid FName number")
        base = self.name(index)
        return f"{base}_{number - 1}" if number else base

    def describe(self, obj):
        name = self.object_name(obj)
        cls = self.pointer(obj + 0x50)
        return {"address": hex(obj), "name": name, "class": self.object_name(cls)}

    def class_chain(self, cls, kind="Class"):
        if kind not in {"Class", "ScriptStruct", "Function"}:
            raise ValueError("Unsupported reflection owner kind")
        chain = []
        while cls:
            if cls in chain or len(chain) >= 32 or self.describe(cls)["class"] != kind:
                raise ValueError("Invalid/cyclic UClass hierarchy")
            chain.append(cls)
            cls = self.pointer(cls + 0x78)
        return chain

    def properties(self, cls, kind="Class"):
        key = (cls, kind)
        if key in self.schemas:
            return self.schemas[key]
        chain = self.class_chain(cls, kind)
        result, visited = [], set()
        for owner in chain:
            prop = self.pointer(owner + 0xB0)
            local_visited = set()
            while prop:
                if prop in local_visited or len(visited) >= 4096:
                    raise ValueError("Cyclic/oversized property list")
                local_visited.add(prop)
                if prop in visited:
                    break  # Inherited PropertyLink tails can legitimately overlap.
                visited.add(prop)
                desc = self.describe(prop)
                actual_owner = self.pointer(prop + 0x40)
                if not desc["class"].endswith("Property") or actual_owner not in chain:
                    raise ValueError("Property metadata owner/type mismatch")
                dimension, size = struct.unpack("<ii", self.require(prop + 0x68, 8))
                offset = struct.unpack("<i", self.require(prop + 0x8C, 4))[0]
                if not 0 <= offset < 0x10000 or not 0 < size <= 4096 or not 0 < dimension <= 1024:
                    raise ValueError("Invalid reflected property layout")
                result.append({"name": desc["name"], "type": desc["class"],
                               "metadata": hex(prop),
                               "owner": self.object_name(actual_owner), "offset": offset,
                               "size": size, "dimension": dimension})
                prop = self.pointer(prop + 0x90)
        self.schemas[key] = result
        return result

    def object_field(self, obj, name):
        fields = [p for p in self.properties(self.pointer(obj + 0x50))
                  if p["name"] == name and p["type"] == "ObjectProperty"
                  and p["size"] == 8 and p["dimension"] == 1]
        offsets = {p["offset"] for p in fields}
        if len(offsets) != 1:
            raise ValueError(f"Missing/ambiguous ObjectProperty: {name}")
        value = self.pointer(obj + offsets.pop())
        if value not in self.objects or self.object_name(value).startswith("Default__"):
            raise ValueError(f"Invalid live {name} pointer")
        return value

    def identity(self, controller):
        desc = self.describe(controller)
        if desc["name"].startswith("Default__") or not any(
            self.object_name(c) == "WillowPlayerController"
            for c in self.class_chain(self.pointer(controller + 0x50))
        ):
            raise ValueError("Not a live WillowPlayerController")
        pawn = self.object_field(controller, "Pawn")
        if self.object_field(pawn, "Controller") != controller:
            raise ValueError("Pawn/controller ownership mismatch")
        weapon = self.object_field(pawn, "Weapon")
        if self.object_field(weapon, "Owner") != pawn:
            raise ValueError("Weapon/pawn ownership mismatch")
        if not any(self.object_name(c) == "WillowWeapon" for c in
                   self.class_chain(self.pointer(weapon + 0x50))):
            raise ValueError("Equipped object is not a WillowWeapon")
        return controller, pawn, weapon

    def sample_weapon(self, weapon):
        result = []
        for prop in self.properties(self.pointer(weapon + 0x50)):
            if not OPTIC.search(prop["name"]):
                continue
            entry = dict(prop)
            if prop["dimension"] == 1 and prop["type"] in {
                "FloatProperty", "ByteProperty", "IntProperty", "ObjectProperty"
            }:
                expected = {"FloatProperty": 4, "ByteProperty": 1,
                            "IntProperty": 4, "ObjectProperty": 8}[prop["type"]]
                if prop["size"] == expected:
                    data = self.require(weapon + prop["offset"], expected)
                    entry["raw_hex"] = data.hex()
                    if prop["type"] == "FloatProperty":
                        value = struct.unpack("<f", data)[0]
                        entry["value"] = value if math.isfinite(value) else None
                    elif prop["type"] == "ObjectProperty":
                        value = struct.unpack("<Q", data)[0]
                        entry["value"] = self.describe(value) if value in self.objects else None
                    else:
                        entry["value"] = int.from_bytes(data, "little", signed=expected == 4)
            # Bool bitmasks, nested structs/arrays and capture ABIs are NOT guessed.
            result.append(entry)
        return result


class WindowsReader:
    def __init__(self, pid, expected_exe):
        import ctypes
        from ctypes import wintypes as w
        self.ctypes = ctypes
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        self.api.OpenProcess.restype = w.HANDLE
        self.api.CloseHandle.argtypes = [w.HANDLE]
        self.api.CloseHandle.restype = w.BOOL
        self.api.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                               ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        self.api.ReadProcessMemory.restype = w.BOOL
        self.api.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        self.api.QueryFullProcessImageNameW.restype = w.BOOL
        self.handle = self.api.OpenProcess(0x0010 | 0x1000, False, pid)  # VM_READ + limited query only.
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "OpenProcess(read-only) failed")
        try:
            path, size = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
            if not self.api.QueryFullProcessImageNameW(self.handle, 0, path, ctypes.byref(size)):
                raise OSError(ctypes.get_last_error(), "Cannot validate process executable")
            if Path(path.value).resolve() != expected_exe.resolve() or expected_exe.name.lower() != "borderlandsgoty.exe":
                raise ValueError("PID executable does not match the game beside the selected log")
        except BaseException:
            self.close()
            raise

    def read(self, address, size):
        if address < 0x10000 or not 0 < size <= 16_000_000:
            return None
        buffer, count = self.ctypes.create_string_buffer(size), self.ctypes.c_size_t()
        ok = self.api.ReadProcessMemory(self.handle, address, buffer, size, self.ctypes.byref(count))
        return buffer.raw if ok and count.value == size else None

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


def live_inventory(reader, arrays, controller=None, limit=128):
    if not {"GNames", "GObjects"} <= arrays.keys():
        raise ValueError("Selected log lacks validated GNames/GObjects candidates")
    if not 1 <= limit <= 1024:
        raise ValueError("Invalid candidate limit")
    reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
    candidates, rejected, functions, schema_objects = [], [], [], []
    matched_functions = matched_schemas = unreadable_objects = 0
    for obj in sorted(reflection.objects):
        try:
            name = reflection.object_name(obj)
            if name.startswith("Default__"):
                continue
            if controller == obj or (controller is None and name.startswith("WillowPlayerController")):
                try:
                    candidates.append(reflection.identity(obj))
                except ValueError as error:
                    rejected.append({"address": hex(obj), "reason": str(error)})
            if not (OPTIC.search(name) or SCHEMA.search(name) or "capture" in name.lower()):
                continue
            desc = reflection.describe(obj)
            if desc["class"] == "Function":
                matched_functions += 1
                if len(functions) < limit:
                    desc["owner"] = reflection.object_name(reflection.pointer(obj + 0x40))
                    functions.append(desc)
            elif desc["class"] in {"Class", "ScriptStruct"} and SCHEMA.search(name):
                matched_schemas += 1
                if len(schema_objects) < limit:
                    try:
                        props = [p for p in reflection.properties(obj, desc["class"])
                                 if SCHEMA_FIELD.search(p["name"])]
                        desc["relevant_properties"] = props[:limit]
                        desc["property_matches"] = len(props)
                    except ValueError as error:
                        desc["schema_error"] = str(error)
                    schema_objects.append(desc)
        except (ValueError, UnicodeError):
            unreadable_objects += 1
    result = {"validated_identity_candidates": [[hex(x) for x in c] for c in candidates],
              "rejected_controller_candidates": rejected[:limit],
              "function_name_candidates_not_called": functions,
              "schema_object_candidates": schema_objects,
              "function_matches": matched_functions, "schema_matches": matched_schemas,
              "unreadable_or_unvalidated_objects": unreadable_objects,
              "candidate_limit": limit, "sampled_weapon": None,
              "limitations": ["Read-only non-atomic memory sampling; GC may change unrelated objects.",
                              "Function/schema names alone do not establish a callable capture ABI.",
                              "Nested sight-part data, optic pose/material and scene-capture rendering remain unresolved."]}
    if len(candidates) != 1:
        result["selection_error"] = "Need exactly one validated identity; use --controller if multiple."
        return result
    identity = candidates[0]
    weapon = identity[2]
    sampled = {"object": reflection.describe(weapon), "optic_properties": reflection.sample_weapon(weapon)}
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity changed during sampling; discard and retry")
    result["sampled_weapon"] = sampled
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--pid", type=int, help="Explicit already-running game PID; omission is offline only")
    parser.add_argument("--controller", type=lambda s: int(s, 0), help="Optional exact live controller address")
    parser.add_argument("--output", type=Path, help="New JSON file; existing files are never overwritten")
    args = parser.parse_args(argv)
    if args.controller is not None and args.pid is None:
        parser.error("--controller requires --pid")
    if args.pid is not None and args.pid <= 0:
        parser.error("--pid must be positive")
    if args.output and (args.output.exists() or not args.output.parent.is_dir()):
        parser.error("--output must be a new file in an existing directory")
    raw = args.log.read_bytes()
    report = {"kind": "bl1-scope-investigation", "mode": "offline-log",
              "log_path": str(args.log.resolve()), "log_sha256": hashlib.sha256(raw).hexdigest(),
              "log": log_inventory(raw.decode("utf-8", errors="replace"))}
    if args.pid is not None:
        reader = WindowsReader(args.pid, args.log.parent / "BorderlandsGOTY.exe")
        try:
            report["mode"] = "live-read-only"
            report["pid"] = args.pid
            report["live"] = live_inventory(reader, report["log"]["array_addresses_from_log"], args.controller)
        finally:
            reader.close()
    encoded = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
    print(encoded)


if __name__ == "__main__":
    main()
