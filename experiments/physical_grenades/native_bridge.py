"""Typed data-only bridge to the ALREADY loaded main DLL; never loads a mod."""
import ctypes as c
from ctypes import wintypes as w

GRIP_GEOMETRY_ABI = 2
MANUAL_ONLY_RELOAD_CONTRACT = 1


class Command(c.Structure):
    _fields_ = [("abi", c.c_uint32), ("bytes", c.c_uint32), ("token", c.c_uint64),
                ("controller", c.c_uint64), ("pawn", c.c_uint64), ("weapon", c.c_uint64),
                ("updatedMs", c.c_uint64), ("mode", c.c_uint32), ("reserved", c.c_uint32),
                 ("position", c.c_float * 3), ("rotation", c.c_int32 * 3), ("velocity", c.c_float * 3)]


class RenderPhase(c.Structure):
    _fields_ = [("abi", c.c_uint32), ("bytes", c.c_uint32), ("pairSerial", c.c_uint64),
                 ("updatedMs", c.c_uint64), ("eye", c.c_uint32), ("active", c.c_uint32)]


class GripGeometry(c.Structure):
    _fields_ = [("abi", c.c_uint32), ("bytes", c.c_uint32), ("token", c.c_uint64),
                ("controller", c.c_uint64), ("pawn", c.c_uint64), ("weapon", c.c_uint64),
                ("updatedMs", c.c_uint64), ("halfExtents", c.c_float * 3), ("valid", c.c_uint32)]


class NativeBridge:
    def __init__(self):
        if c.sizeof(Command) != 96 or c.sizeof(RenderPhase) != 32 or c.sizeof(GripGeometry) != 64:
            raise RuntimeError("Unsupported grenade bridge layout")
        api = c.WinDLL("kernel32", use_last_error=True)
        api.GetModuleHandleW.argtypes, api.GetModuleHandleW.restype = [w.LPCWSTR], w.HMODULE
        api.GetProcAddress.argtypes, api.GetProcAddress.restype = [w.HMODULE, c.c_char_p], c.c_void_p
        module = api.GetModuleHandleW("BL1GOTYVR.dll")
        if not module:
            raise RuntimeError("Main VR DLL not already loaded")
        def exported(name, *types):
            address = api.GetProcAddress(module, name.encode("ascii"))
            if not address:
                raise RuntimeError(f"Main DLL lacks required bridge export: {name}")
            return c.CFUNCTYPE(c.c_int32, *types)(address)
        # A legacy launcher-only export has the same ABI but different policy.
        # Refuse the old DLL explicitly; metadata alone cannot establish pairing.
        if exported("BL1VRManualOnlyReloadContract")() != MANUAL_ONLY_RELOAD_CONTRACT:
            raise RuntimeError("Native/SDK manual-only reload contract mismatch")
        self._read = exported("BL1VRGrenadeRead", c.POINTER(Command), c.c_uint32)
        self._phase = exported("BL1VRGrenadeRenderPhase", c.POINTER(RenderPhase), c.c_uint32)
        self._heartbeat = exported("BL1VRGrenadeHeartbeat", c.c_uint64, c.c_uint64, c.c_uint64, c.c_uint32)
        self._ack = exported("BL1VRGrenadeAck", c.c_uint64, c.c_uint32)
        self._reload_heartbeat = exported("BL1VRLauncherReloadHeartbeat", c.c_uint64, c.c_uint32)
        self._block_reload = exported("BL1VRShouldBlockLauncherReload", c.c_uint64)
        self._pause_menu = exported("BL1VRPauseMenuHeartbeat", c.c_uint64, c.c_uint64, c.c_uint32)
        self._grip_geometry = exported("BL1VRGrenadeGripGeometry", c.POINTER(GripGeometry), c.c_uint32)

    def read(self):
        value = Command()
        if not self._read(c.byref(value), c.sizeof(value)) or value.abi != 1 or value.bytes != 96:
            raise RuntimeError("Unsupported native grenade command ABI")
        return value

    def phase(self):
        value = RenderPhase()
        if (not self._phase(c.byref(value), c.sizeof(value)) or value.abi != 1 or value.bytes != 32 or
                value.active not in (0, 1) or value.eye not in (0, 1) or (value.active and not value.pairSerial)):
            raise RuntimeError("Unsupported grenade stereo-phase ABI")
        return value

    def heartbeat(self, identity, ready):
        if not self._heartbeat(*identity, int(bool(ready))):
            raise RuntimeError("Native heartbeat rejected")

    def grip_geometry(self, token, identity, half_extents=None, render_profile=False):
        value = GripGeometry()
        value.abi, value.bytes, value.token = GRIP_GEOMETRY_ABI, c.sizeof(value), int(token)
        value.controller, value.pawn, value.weapon = (int(part) for part in identity)
        value.valid = (2 if render_profile else 1) if half_extents is not None else 0
        if half_extents is not None:
            value.halfExtents[:] = tuple(float(part) for part in half_extents)
        if not self._grip_geometry(c.byref(value), c.sizeof(value)):
            raise RuntimeError("Native grenade grip geometry rejected")

    def ack(self, token, result):
        if not self._ack(token, result):
            raise RuntimeError("Native grenade acknowledgment rejected")

    def reload_heartbeat(self, weapon, ready):
        if not self._reload_heartbeat(weapon, int(bool(ready))):
            raise RuntimeError("Native launcher reload heartbeat rejected")

    def block_reload(self, weapon):
        return bool(self._block_reload(weapon))

    def pause_menu_heartbeat(self, identity, active):
        if not self._pause_menu(*identity, int(bool(active))):
            raise RuntimeError("Native pause movie state rejected")
