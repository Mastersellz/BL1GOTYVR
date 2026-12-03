"""Explicit opt-in GPU readback bridge. No COM candidate is called/dereferenced.

The native renderer must match the candidate against a genuine observed resource
before copying anything. No DLL is loaded and no hook/capture starts on import.
"""

import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import zlib

EXE_SHA256 = "57c5dc7b2636097a8aa9bd63749be91062941926bc04935310972cda02a9ef56"
RESOURCE_VPTR_RVA = 0x1a68c48
WRAPPER_VPTR_RVA = 0x1e07e90
SIDE = 256
PIXEL_BYTES = SIDE * SIDE * 4


class NativeStatus(c.Structure):
    _fields_ = [("abi", c.c_uint32), ("bytes", c.c_uint32), ("state", c.c_uint32), ("result", c.c_int32),
                ("candidate", c.c_uint64), ("matched", c.c_uint64), ("format", c.c_uint32),
                ("readbackCompleted", c.c_uint32), ("pixelBytes", c.c_uint32), ("rgbMin", c.c_uint32),
                ("rgbMax", c.c_uint32), ("matchKind", c.c_uint32), ("matchedAt", c.c_uint64), ("completedAt", c.c_uint64)]


def pointer_candidate(value, alignment=4):
    return type(value) is int and 0x10000 <= value < 0x800000000000 and value % alignment == 0


def native_candidate(read, resource, target_address, image_base):
    if not pointer_candidate(resource) or not pointer_candidate(target_address):
        raise ValueError("Unvalidated resource/target address")
    raw = read(resource, 192)
    if len(raw) != 192 or struct.unpack_from("<Q", raw)[0] != image_base + RESOURCE_VPTR_RVA:
        raise ValueError("Unrecognized target resource dispatch identity")
    if struct.unpack_from("<Q", raw, 0xa0)[0] != target_address:
        raise ValueError("Resource owner backpointer does not match the owned target")
    handle = struct.unpack_from("<Q", raw, 0xa8)[0]
    if handle == 0:
        return None  # Render initialization may not have produced a handle yet.
    if not pointer_candidate(handle) or handle < 0x10014:
        raise ValueError("Unvalidated native handle")
    wrapper = handle - 0x14
    data = read(wrapper, 0x120)
    if len(data) != 0x120 or struct.unpack_from("<Q", data)[0] != image_base + WRAPPER_VPTR_RVA:
        raise ValueError("Unrecognized instruction-derived texture wrapper")
    if (struct.unpack_from("<II", data, 0x108) != (SIDE, SIDE) or
            struct.unpack_from("<I", data, 0x11c)[0] != 2):
        raise ValueError("Native wrapper dimensions/engine pixel format differ")
    candidate = struct.unpack_from("<Q", data, 0x1c)[0]
    if not pointer_candidate(candidate, 8):
        raise ValueError("Native output candidate is unavailable")
    if (read(resource, 8) != raw[:8] or read(resource + 0xa0, 16) != raw[0xa0:0xb0] or
            read(wrapper, 8) != data[:8] or read(wrapper + 0x1c, 8) != data[0x1c:0x24] or
            read(wrapper + 0x108, 8) != data[0x108:0x110] or read(wrapper + 0x11c, 4) != data[0x11c:0x120]):
        raise ValueError("Native resource identity changed during sampling")
    return candidate


def encode_png(rgba):
    if len(rgba) != PIXEL_BYTES:
        raise ValueError("Need exactly one bounded RGBA frame")
    def chunk(name, payload):
        return struct.pack(">I", len(payload)) + name + payload + struct.pack(">I", zlib.crc32(name + payload))
    rows = b"".join(b"\0" + rgba[y * SIDE * 4:(y + 1) * SIDE * 4] for y in range(SIDE))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", SIDE, SIDE, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class LoadedNative:
    def __init__(self):
        if c.sizeof(NativeStatus) != 72:
            raise RuntimeError("Unsupported native status ABI")
        self.api = api = c.WinDLL("kernel32", use_last_error=True)
        api.GetModuleHandleW.argtypes, api.GetModuleHandleW.restype = [w.LPCWSTR], w.HMODULE
        api.GetModuleFileNameW.argtypes, api.GetModuleFileNameW.restype = [w.HMODULE, w.LPWSTR, w.DWORD], w.DWORD
        api.GetProcAddress.argtypes, api.GetProcAddress.restype = [w.HMODULE, c.c_char_p], c.c_void_p
        api.GetCurrentProcess.argtypes, api.GetCurrentProcess.restype = [], w.HANDLE
        api.ReadProcessMemory.argtypes = [w.HANDLE, c.c_void_p, c.c_void_p, c.c_size_t, c.POINTER(c.c_size_t)]
        api.ReadProcessMemory.restype = w.BOOL
        self.process = api.GetCurrentProcess()
        exe_module, native_module = api.GetModuleHandleW(None), api.GetModuleHandleW("BL1GOTYVR.dll")
        if not exe_module or not native_module:
            raise RuntimeError("Native pixel diagnostic DLL is not already loaded; no library will be loaded by this bridge")
        self.image_base = int(exe_module)
        def path(module):
            text = c.create_unicode_buffer(32768)
            count = api.GetModuleFileNameW(module, text, len(text))
            if not 0 < count < len(text):
                raise RuntimeError("Cannot bind loaded module path")
            return Path(text.value).resolve()
        exe, dll = path(exe_module), path(native_module)
        if (exe.name.casefold() != "borderlandsgoty.exe" or dll.name.casefold() != "bl1gotyvr.dll" or
                dll.parent != exe.parent or hashlib.sha256(exe.read_bytes()).hexdigest() != EXE_SHA256):
            raise RuntimeError("Loaded executable/native-module identity is unsupported")
        self.dll_sha256 = hashlib.sha256(dll.read_bytes()).hexdigest()
        def exported(name, restype, *args):
            address = api.GetProcAddress(native_module, name.encode("ascii"))
            if not address:
                raise RuntimeError("Installed main has no pixel diagnostic exports; use the separately tested diagnostic candidate")
            return c.CFUNCTYPE(restype, *args)(address)
        self.arm = exported("BL1VRScopePixelArm", c.c_int32, c.c_uint64, c.c_uint32)
        self._status = exported("BL1VRScopePixelStatus", c.c_int32, c.POINTER(NativeStatus), c.c_uint32)
        self._pixels = exported("BL1VRScopePixelCopy", c.c_int32, c.POINTER(c.c_uint8), c.c_uint32)
        state = self.status()
        if state["state"] != 0:
            raise RuntimeError("Native single-use pixel trial already consumed")

    def read(self, address, size):
        if not pointer_candidate(address, 1) or not 1 <= size <= 4096:
            raise ValueError("Unbounded read rejected")
        buffer, count = c.create_string_buffer(size), c.c_size_t()
        if not self.api.ReadProcessMemory(self.process, address, buffer, size, c.byref(count)) or count.value != size:
            raise ValueError("Native handle bytes unavailable")
        return buffer.raw

    def status(self):
        data = NativeStatus()
        if not self._status(c.byref(data), c.sizeof(data)) or data.abi != 1 or data.bytes != 72:
            raise RuntimeError("Native status ABI unavailable")
        return {name: getattr(data, name) for name, kind in NativeStatus._fields_}

    def pixels(self):
        data = (c.c_uint8 * PIXEL_BYTES)()
        if not self._pixels(data, len(data)):
            raise RuntimeError("Native CPU readback not ready")
        return bytes(data)


class PixelBridge:
    def __init__(self, native, output, log):
        if not output.is_dir():
            raise RuntimeError("Explicit diagnostic output directory is unavailable")
        self.native, self.output, self.log = native, output, log
        self.attempted, self.finished = False, False

    def tick(self, target_address, resource, audit):
        if self.finished:
            return
        try:
            if not self.attempted:
                if not resource:
                    return
                candidate = native_candidate(self.native.read, resource, target_address, self.native.image_base)
                if candidate is None:
                    return
                self.attempted = True
                if not self.native.arm(candidate, 1):
                    raise RuntimeError("Native renderer rejected explicit single-use readback")
                audit["gpu_candidate_not_called_as_COM"] = hex(candidate)
                self.log("[ScopePixelDiagnostic] Armed numeric identity matcher. No VR submission; scene pixels not verified.")
            state = self.native.status()
            audit["gpu_readback_state"] = state["state"]
            if state["state"] in (5, 6):
                raise RuntimeError(f"Native readback ended: state={state['state']}, HRESULT={state['result']}")
            if state["state"] != 4:
                return
            if (state["readbackCompleted"] != 1 or state["pixelBytes"] != PIXEL_BYTES or
                    state["candidate"] != state["matched"] or state["candidate"] != int(audit["gpu_candidate_not_called_as_COM"], 16)):
                raise RuntimeError("Native readback metadata does not match the selected candidate")
            cookie = audit["component_name"]
            if re.fullmatch(r"BL1VRScopeComponentProbe_[0-9a-f]{32}", cookie) is None:
                raise RuntimeError("Invalid owned capture cookie")
            name = f"bl1-scope-gpu-{os.getpid()}-{cookie.rsplit('_', 1)[1]}"
            image_path, report_path = self.output / (name + ".png"), self.output / (name + ".json")
            image = encode_png(self.native.pixels())
            report = {"kind": "scope-diagnostic-readback-not-physical-optics", "native_status": state,
                      "dll_sha256": self.native.dll_sha256, "component_name": cookie,
                      "image": str(image_path), "image_sha256": hashlib.sha256(image).hexdigest(),
                      "gpu_readback_completed": True, "scene_content_verified": False,
                      "gpu_retirement_verified": False, "vr_submission_enabled": False}
            with image_path.open("xb") as stream:
                stream.write(image)
            with report_path.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2, allow_nan=False)
                stream.write("\n")
            audit["gpu_readback_png"] = str(image_path)
            audit["gpu_readback_report"] = str(report_path)
            audit["gpu_readback_completed_not_scene_verified"] = True
            self.finished = True
            self.log("[ScopePixelDiagnostic] " + json.dumps(report, allow_nan=False))
        except Exception as error:
            # Never retry native arming or affect engine-owned detach/GC policy.
            self.finished = True
            audit["gpu_readback_error"] = str(error)
            self.log(f"[ScopePixelDiagnostic] Readback unavailable: {error}")


def make_bridge(sdk):
    return PixelBridge(LoadedNative(), Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode", sdk.logging.info)
