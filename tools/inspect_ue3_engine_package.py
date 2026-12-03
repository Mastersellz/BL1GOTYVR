"""Read-only offline UE3 594/58 package table/default-property inspector.

Does not load UnrealSDK, open a game process or execute package bytecode.
LZO support is supplied explicitly by the caller's Python environment. Format
reference: UEViewer Unreal/UnrealPackage/UnPackage3.cpp; this is a bounded
independent reader, not a general UE3 loader. Unsupported layouts fail closed.
"""

import argparse
import hashlib
import json
import math
import struct
from pathlib import Path


MAGIC = 0x9E2A83C1
MAX_IMAGE = 64_000_000
ENGINE_SHA256 = "2b2a276745e636d1f69a0ae887f64c5de8c522b1805a2c9be7e4b9ab91292b35"
FOCUS = ("Actor", "CameraActor", "SceneCaptureActor", "SceneCapture2DActor",
         "SceneCaptureComponent", "SceneCapture2DComponent")
FUNCTIONS = {"SceneCapture2DComponent.SetView", "SceneCapture2DComponent.SetCaptureParameters",
             "SceneCaptureComponent.SetFrameRate", "SceneCaptureComponent.NeedsUpdate"}


class Cursor:
    def __init__(self, data, offset=0, end=None):
        self.data, self.offset = data, offset
        self.end = len(data) if end is None else end
        if not 0 <= self.offset <= self.end <= len(data):
            raise ValueError("Invalid data extent")

    def take(self, size):
        if not 0 <= size <= self.end - self.offset:
            raise ValueError("Truncated/out-of-bounds data")
        result = self.data[self.offset:self.offset + size]
        self.offset += size
        return result

    def unpack(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def i32(self):
        return self.unpack("<i")[0]

    def u32(self):
        return self.unpack("<I")[0]

    def string(self):
        count = self.i32()
        if not 0 < abs(count) <= 4096:
            raise ValueError("Unsupported FString length")
        if count < 0:
            raw = self.take(-count * 2)
            if raw[-2:] != b"\0\0":
                raise ValueError("Unterminated wide FString")
            return raw[:-2].decode("utf-16-le")
        raw = self.take(count)
        if raw[-1:] != b"\0":
            raise ValueError("Unterminated FString")
        return raw[:-1].decode("ascii")


def decompress_image(raw, decompress):
    header = Cursor(raw)
    if header.u32() != MAGIC or header.unpack("<HH") != (594, 58):
        raise ValueError("Only UE3 version 594/licensee 58 is supported")
    header_size = header.i32()
    group = header.string()
    flags = header.u32()
    tables = header.unpack("<6i")
    depends = header.i32()
    unknown = header.i32()
    guid = header.take(16).hex()
    generations = header.i32()
    if not 1 <= generations <= 32:
        raise ValueError("Unsupported generation count")
    generation_data = [header.unpack("<3i") for _ in range(generations)]
    engine, cooker, compression, count = header.unpack("<4I")
    if compression != 2 or not 1 <= count <= 128:
        raise ValueError("Only bounded LZO chunked packages are supported")
    chunks = [header.unpack("<4I") for _ in range(count)]
    first = chunks[0][0]
    end = chunks[-1][0] + chunks[-1][1]
    if not header.offset <= chunks[0][2] or not 0 < first < end <= MAX_IMAGE:
        raise ValueError("Invalid compressed image extent")
    result = bytearray(raw[:first])
    previous_compressed_end = chunks[0][2]
    for offset, size, compressed_offset, compressed_size in chunks:
        if (offset != len(result) or compressed_offset != previous_compressed_end or
                size <= 0 or compressed_size < 16 or offset + size > end):
            raise ValueError("Non-contiguous or invalid chunk map")
        chunk = Cursor(raw, compressed_offset, compressed_offset + compressed_size)
        tag, block_size, compressed_total, uncompressed_total = chunk.unpack("<4I")
        if tag != MAGIC or not 1 <= block_size <= 1_048_576 or uncompressed_total != size:
            raise ValueError("Unsupported chunk header")
        block_count = math.ceil(size / block_size)
        if not 1 <= block_count <= 1024:
            raise ValueError("Chunk block count exceeds bounded reader budget")
        blocks = [chunk.unpack("<2I") for _ in range(block_count)]
        if sum(c for c, _ in blocks) != compressed_total or sum(u for _, u in blocks) != size:
            raise ValueError("Chunk block totals disagree")
        for compressed, uncompressed in blocks:
            if not 0 < compressed <= block_size * 2 or not 0 < uncompressed <= block_size:
                raise ValueError("Invalid LZO block extent")
            block = decompress(chunk.take(compressed), uncompressed)
            if len(block) != uncompressed:
                raise ValueError("Decompressor returned wrong block size")
            result.extend(block)
        if chunk.offset != chunk.end or len(result) != offset + size:
            raise ValueError("Unexpected compressed chunk tail")
        previous_compressed_end = chunk.end
    if previous_compressed_end != len(raw) or not first <= header_size <= len(result):
        raise ValueError("Unsupported package tail/header size")
    return bytes(result), {"version": 594, "licensee_version": 58, "headers_size": header_size,
                           "group": group, "package_flags": hex(flags), "tables": tables,
                           "depends_offset": depends, "summary_unknown": unknown, "guid_raw_hex": guid,
                           "generations": generation_data, "engine": engine, "cooker": cooker,
                           "compression": compression, "chunks": chunks}


class Package:
    def __init__(self, image, summary):
        self.image, self.summary = image, summary
        nc, no, ec, eo, ic, io = summary["tables"]
        if not all(0 < n <= 100_000 for n in (nc, ec, ic)):
            raise ValueError("Unsupported table count")
        if not 0 <= no < io < eo < summary["depends_offset"] <= len(image):
            raise ValueError("Unsupported table order")
        names = Cursor(image, no, io)
        self.names = []
        for _ in range(nc):
            self.names.append(names.string())
            names.take(8)
        if names.offset != names.end:
            raise ValueError("Unexpected name-table tail")
        imports = Cursor(image, io, eo)
        self.imports = []
        for _ in range(ic):
            cp, cn = self.fname(imports), self.fname(imports)
            outer = imports.i32()
            name = self.fname(imports)
            self.imports.append({"name": name, "outer": outer, "class_package": cp, "class_name": cn})
        if imports.offset != imports.end:
            raise ValueError("Unexpected import-table tail")
        exports = Cursor(image, eo, summary["depends_offset"])
        self.exports = []
        for _ in range(ec):
            begin = exports.offset
            cls, parent, outer = exports.unpack("<3i")
            name, archetype = self.fname(exports), exports.i32()
            flags = exports.unpack("<Q")[0]
            size, offset, export_flags, net_count = exports.unpack("<4i")
            if not 0 <= net_count <= 1024 or size < 0 or offset < 0 or offset + size > len(image):
                raise ValueError("Invalid export payload/count")
            exports.take(net_count * 4 + 16 + 4)
            self.exports.append({"name": name, "class_index": cls, "super_index": parent,
                                 "outer": outer, "archetype": archetype, "object_flags": hex(flags),
                                 "serial_size": size, "serial_offset": offset, "export_flags": export_flags,
                                 "table_offset": begin, "table_bytes": exports.offset - begin})
        if exports.offset != exports.end:
            raise ValueError("Unexpected export-table tail")

    def fname(self, cursor):
        index, number = cursor.unpack("<2i")
        if not 0 <= index < len(self.names) or number < 0:
            raise ValueError("Invalid package FName")
        return self.names[index] + (f"_{number - 1}" if number else "")

    def entry(self, index):
        if index > 0 and index <= len(self.exports):
            return self.exports[index - 1]
        if index < 0 and -index <= len(self.imports):
            return self.imports[-index - 1]
        raise ValueError("Invalid package object index")

    def path(self, index):
        names, seen = [], set()
        while index:
            if index in seen or len(seen) >= 32:
                raise ValueError("Invalid package Outer chain")
            seen.add(index)
            entry = self.entry(index)
            names.append(entry["name"])
            index = entry["outer"]
        return ".".join(reversed(names))

    def default_properties(self, entry):
        cursor = Cursor(self.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
        net_index = cursor.i32()
        properties, seen = [], set()
        for _ in range(4096):
            begin = cursor.offset
            name = self.fname(cursor)
            if name == "None":
                return {"net_index": net_index, "properties": properties,
                        "properties_end": cursor.offset, "remaining_serial_bytes": cursor.end - cursor.offset}
            kind, size, array_index = self.fname(cursor), cursor.i32(), cursor.i32()
            if size < 0 or array_index < 0:
                raise ValueError("Invalid property tag extent")
            if (name, array_index) in seen:
                raise ValueError("Duplicate default property/index")
            seen.add((name, array_index))
            prop = {"name": name, "type": kind, "size": size, "array_index": array_index,
                    "tag_offset": begin}
            if kind == "StructProperty":
                prop["structure"] = self.fname(cursor)
            if kind == "ByteProperty":
                prop["enum"] = self.fname(cursor)
            if kind == "BoolProperty":
                value = cursor.u32()
                if size != 0 or value not in (0, 1):
                    raise ValueError("Unsupported serialized bool tag")
                prop["value"] = bool(value)
            raw = cursor.take(size)
            prop["raw_hex"] = raw.hex()
            if kind == "IntProperty" and size == 4:
                prop["value"] = struct.unpack("<i", raw)[0]
            elif kind == "ByteProperty" and size == 8:
                prop["value"] = self.fname(Cursor(raw))
            elif kind == "ByteProperty" and size == 1:
                prop["value"] = raw[0]
            elif kind == "FloatProperty" and size == 4:
                value = struct.unpack("<f", raw)[0]
                if not math.isfinite(value):
                    raise ValueError("Nonfinite default property")
                prop["value"] = value
            elif kind in {"ObjectProperty", "ComponentProperty"} and size == 4:
                value = struct.unpack("<i", raw)[0]
                prop["object_index"] = value
                prop["value"] = self.path(value) if value else None
            properties.append(prop)
        raise ValueError("Oversized property list")

    def class_prefix(self, entry, index):
        """GOTY Enhanced merged UStruct/UState layout, only on pinned Engine.u.

        Validate owner/super/function cross-links, not merely plausible flag bits.
        No bytecode is interpreted; the remaining UClass tail stays unparsed.
        """
        cursor = Cursor(self.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
        net, next_field, parent, script_text, children, cpp_text, line, text_pos, vm_size, disk_size = cursor.unpack("<10i")
        if (not -1 <= net <= 1_000_000 or entry["class_index"] != 0 or parent != entry["super_index"] or
                not 0 <= disk_size <= vm_size <= 1_048_576):
            raise ValueError("Unvalidated GOTY UClass prefix")
        for ref in (next_field, script_text, children, cpp_text):
            if ref:
                self.entry(ref)
        if children and self.entry(children)["outer"] != index:
            raise ValueError("Class child ownership mismatch")
        script_offset = cursor.offset
        script_raw = cursor.take(disk_size)
        probe = cursor.u32()
        label = cursor.unpack("<H")[0]
        state_flags = cursor.u32()
        count = cursor.i32()
        if not 0 <= count <= 4096:
            raise ValueError("Invalid function map size")
        functions = []
        for _ in range(count):
            name, reference = self.fname(cursor), cursor.i32()
            function = self.entry(reference)
            if (function["outer"] != index or function["name"] != name or
                    self.entry(function["class_index"])["name"] != "Function"):
                raise ValueError("Function map cross-link mismatch")
            functions.append({"name": name, "export_index": reference})
        flags_offset, flags = cursor.offset, cursor.u32()
        within = cursor.i32()
        if self.path(within) != "Core.Object" or not flags & 0x80:
            raise ValueError("Unexpected native class/Within metadata")
        return {"net_index": net, "class_flags": hex(flags), "abstract_bit": bool(flags & 1),
                "class_flags_offset": flags_offset, "within": self.path(within),
                "script_vm_size": vm_size, "script_disk_size": disk_size,
                "script_offset": script_offset, "script_sha256": hashlib.sha256(script_raw).hexdigest(),
                "probe_mask": hex(probe), "state_flags": hex(state_flags), "label_offset": label,
                "functions": functions, "unparsed_class_tail_bytes": cursor.end - cursor.offset}

    def focused_report(self):
        result = []
        for index, entry in enumerate(self.exports, 1):
            if entry["outer"] != 0 or entry["name"] not in {*FOCUS, *("Default__" + name for name in FOCUS)}:
                continue
            record = {**entry, "export_index": index, "path": self.path(index),
                      "class_path": self.path(entry["class_index"]) if entry["class_index"] else "Core.Class",
                      "super_path": self.path(entry["super_index"]) if entry["super_index"] else None}
            if entry["name"].startswith("Default__"):
                record["serialized_defaults"] = self.default_properties(entry)
                record["archetype_path"] = self.path(entry["archetype"]) if entry["archetype"] else None
            else:
                record["class_prefix"] = self.class_prefix(entry, index)
            result.append(record)
        return result

    def function_record(self, entry, index):
        if self.path(entry["class_index"]) != "Core.Function":
            raise ValueError("Not a serialized function")
        cursor = Cursor(self.image, entry["serial_offset"], entry["serial_offset"] + entry["serial_size"])
        net_index = cursor.i32()
        if self.fname(cursor) != "None":
            raise ValueError("Unexpected function default-property prefix")
        next_field, parent, script_text, children, cpp_text, line, text_pos, vm_size, disk_size = cursor.unpack("<9i")
        if parent != entry["super_index"] or not 0 <= disk_size <= vm_size <= 1_048_576:
            raise ValueError("Unvalidated function struct prefix")
        code = cursor.take(disk_size)
        native_token, precedence, flags = cursor.unpack("<HBI")
        if flags & 0x40 or self.fname(cursor) != entry["name"] or cursor.offset != cursor.end:
            raise ValueError("Unsupported function suffix/friendly name")
        parameters, seen = [], set()
        while children:
            if children in seen or len(seen) >= 64:
                raise ValueError("Invalid function child chain")
            seen.add(children)
            prop = self.entry(children)
            kind = self.entry(prop["class_index"])["name"]
            if prop["outer"] != index or kind not in {"StructProperty", "ObjectProperty", "FloatProperty", "BoolProperty"}:
                raise ValueError("Unsupported function child ownership/type")
            raw = self.image[prop["serial_offset"]:prop["serial_offset"] + prop["serial_size"]]
            descriptor = Cursor(raw)
            descriptor.i32()
            if self.fname(descriptor) != "None":
                raise ValueError("Unexpected property default prefix")
            children, dimension, property_flags = descriptor.unpack("<iiQ")
            expected = 52 if kind in {"StructProperty", "ObjectProperty"} else 48
            if len(raw) != expected or dimension != 1 or not property_flags & 0x80:
                raise ValueError("Unsupported parameter descriptor")
            record = {"name": prop["name"], "type": kind, "flags": hex(property_flags),
                      "optional": bool(property_flags & 0x10), "out": bool(property_flags & 0x100),
                      "return": bool(property_flags & 0x400), "descriptor_raw_hex": raw.hex()}
            if expected == 52:
                reference = struct.unpack_from("<i", raw, 48)[0]
                record["type_reference"] = self.path(reference)
            parameters.append(record)
        return {"path": self.path(index), "export_index": index, "net_index": net_index,
                "serial_offset": entry["serial_offset"], "serial_size": entry["serial_size"],
                "function_flags": hex(flags), "native": bool(flags & 0x400), "native_token": native_token,
                "operator_precedence": precedence, "script_vm_size": vm_size,
                "script_disk_size": disk_size, "script_hex_not_executed": code.hex(),
                "parameters_child_chain_order_not_call_order": parameters}

    def focused_functions(self):
        result = []
        for index, entry in enumerate(self.exports, 1):
            if entry["name"] not in {name.rsplit(".", 1)[-1] for name in FUNCTIONS}:
                continue
            if self.path(index) in FUNCTIONS:
                result.append(self.function_record(entry, index))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be new in an existing directory")
    raw = args.package.read_bytes()
    if len(raw) > MAX_IMAGE:
        parser.error("Package exceeds bounded reader size")
    if hashlib.sha256(raw).hexdigest() != ENGINE_SHA256:
        parser.error("Only the investigated GOTY Enhanced Engine.u SHA256 is supported")
    import lzokay
    image, summary = decompress_image(raw, lzokay.decompress)
    package = Package(image, summary)
    result = {"mode": "offline-ue3-package-defaults", "package_path": str(args.package.resolve()),
              "package_sha256": hashlib.sha256(raw).hexdigest(), "package_bytes": len(raw),
              "reconstructed_sha256": hashlib.sha256(image).hexdigest(), "summary": summary,
              "selected_exports": package.focused_report(),
              "focused_functions": package.focused_functions(),
              "limitations": ["Serialized defaults and table hierarchy, not executed class behavior.",
                              "Only a cross-linked, build-pinned ClassFlags prefix is parsed; native callbacks and safe rendering/lifecycle are unverified.",
                              "Missing serialized tags are not automatically false or inherited values."]}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "selected": [{"name": e["name"], "super": e["super_path"],
                                    "properties": len(e.get("serialized_defaults", {}).get("properties", []))}
                                   for e in result["selected_exports"]]}, indent=2))


if __name__ == "__main__":
    main()
