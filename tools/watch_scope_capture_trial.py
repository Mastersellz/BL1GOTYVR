"""Observe an explicitly user-started SDK trial through logs + VM_READ only.

Never starts a trial, writes game memory, invokes native/COM methods, controls a
process or publishes VR imagery. Resource windows are opaque bounded evidence,
not verified C++ layouts, textures, pixels or renderer execution.
"""

import argparse
import ast
from collections import deque
import hashlib
import json
from pathlib import Path
import struct
import time

from inspect_ue3_scopes import Reflection, WindowsReader, log_inventory
from inspect_ue3_scope_details import object_path, unique_property
from inspect_ue3_capture_native import Budget, Layout, module_identity, snapshot_graph


def parse_status(line):
    markers = ("[ScopeCaptureProbe] ", "[ScopeComponentDiagnostic] ")
    for marker in markers:
        if marker not in line:
            continue
        text = line.split(marker, 1)[1].strip()
        if len(text) > 32768 or not text.startswith("{"):
            return None
        try:
            result = json.loads(text)
        except (ValueError, RecursionError):
            try:
                result = ast.literal_eval(text)
            except (ValueError, SyntaxError, RecursionError):
                return None
        return result if isinstance(result, dict) and "allocation_attempted" in result else None
    return None


def latest_status(raw):
    for line in reversed(raw.decode("utf-8", errors="replace").splitlines()[-500:]):
        state = parse_status(line)
        if state is not None:
            return state
    return None


def field(reflection, obj, name, kind, size):
    prop = unique_property(reflection.properties(reflection.pointer(obj + 0x50)), name, kind)
    if prop["size"] != size or not 0 <= prop["offset"] <= 8192:
        raise ValueError("Unsupported reflected field extent")
    return prop, reflection.require(obj + prop["offset"], size)


def pointer_field(reflection, obj, name, kind="ObjectProperty"):
    prop, raw = field(reflection, obj, name, kind, 8)
    return prop, struct.unpack("<Q", raw)[0]


def heap_pointer(value):
    return type(value) is int and 0x10000 <= value < 0x800000000000 and value % 8 == 0


def opaque_windows(read, address, module_base, module_size):
    queue, seen, records = deque([(address, 0, None, None)]), set(), []
    while queue and len(records) < 12:
        current, depth, parent, offset = queue.popleft()
        if current in seen or not heap_pointer(current) or module_base <= current < module_base + module_size:
            continue
        seen.add(current)
        raw = read(current, 256)
        if raw is None or len(raw) != 256:
            continue
        again = read(current, 256)
        records.append({"address": hex(current), "depth": depth,
                        "parent": hex(parent) if parent else None, "parent_offset": offset,
                        "bytes": 256, "raw_hex": raw.hex(), "same_on_second_read": again == raw})
        if depth < 2:
            for index, (candidate,) in enumerate(struct.iter_unpack("<Q", raw)):
                if heap_pointer(candidate) and not module_base <= candidate < module_base + module_size:
                    queue.append((candidate, depth + 1, current, index * 8))
    return {"windows": records, "maximum_bytes_retained": 3072,
            "limitations": ["Two-hop pointer-shaped candidates only, capped at twelve 256-byte windows.",
                             "Memory after an allocation boundary may belong to adjacent data; no complete object extent/type is asserted.",
                             "No candidate is called, cast to COM or treated as a D3D texture. Volatile/non-atomic bytes remain explicit."]}


def capture(reader, layout, module, arrays, state):
    audit = state.get("audit", {})
    component = int(audit["component_address"], 16)
    target = int(audit["target_address"], 16)
    owner = int(audit["owner_address"], 16)
    cookie = audit["component_name"]
    if not isinstance(cookie, str) or not cookie.startswith("BL1VRScopeComponentProbe_"):
        raise ValueError("Not a diagnostic-owned component identity")
    reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
    component_desc, target_desc = object_path(reflection, component), object_path(reflection, target)
    if (component_desc["name"] != cookie or target_desc["name"] != audit["target_name"] or
            object_path(reflection, reflection.pointer(component + 0x50))["path"] != "Engine.SceneCapture2DComponent" or
            object_path(reflection, reflection.pointer(target + 0x50))["path"] != "Engine.TextureRenderTarget2D"):
        raise ValueError("Current UObject identities do not match the trial log")
    if (pointer_field(reflection, component, "Outer")[1] != owner or
            pointer_field(reflection, component, "Owner")[1] != owner or
            pointer_field(reflection, component, "TextureTarget")[1] != target):
        raise ValueError("Capture component is not currently attached to the logged owner/target")
    controller = pointer_field(reflection, owner, "Controller")[1]
    identity = reflection.identity(controller)
    if identity[1] != owner:
        raise ValueError("Owner is not the currently validated equipped pawn")
    width = struct.unpack("<i", field(reflection, target, "SizeX", "IntProperty", 4)[1])[0]
    height = struct.unpack("<i", field(reflection, target, "SizeY", "IntProperty", 4)[1])[0]
    if (width, height) != (256, 256):
        raise ValueError("Target dimensions do not match the explicit diagnostic")
    resource_prop, resource = pointer_field(reflection, target, "Resource", "StructProperty")
    if resource == 0:
        return None
    if not heap_pointer(resource):
        raise ValueError("Opaque native resource address is not a bounded pointer candidate")
    graph = opaque_windows(reader.read, resource, module["base"], module["size"])
    scene_prop, scene = pointer_field(reflection, component, "Scene", "StructProperty")
    scene_result = {"address": hex(scene), "status": "not_observed"}
    if heap_pointer(scene):
        scene_raw = reader.read(scene, 128)
        if scene_raw is not None and len(scene_raw) == 128:
            vtable = struct.unpack_from("<Q", scene_raw)[0]
            # Vtable data must be inside this verified image, outside executable
            # sections. No table pointer/function is invoked.
            rva = vtable - module["base"]
            if any(lo <= rva and rva + 0x48 <= hi for lo, hi in layout.readonly_data_ranges):
                roots = []
                for slot in (0x38, 0x40):
                    raw = reader.read(vtable + slot, 8)
                    if raw is not None and len(raw) == 8:
                        roots.append({"label": f"active_capture_Scene_vtable+{slot:#x}",
                                      "address": hex(struct.unpack("<Q", raw)[0]), "slot": slot})
                scene_result = {"address": hex(scene), "raw_window_hex": scene_raw.hex(), "vtable": hex(vtable),
                                "graph": snapshot_graph(reader.read, layout, roots,
                                                        Budget(max_functions=16, max_total_bytes=65536, max_depth=1)) if roots else None}
    if (reflection.identity(controller) != identity or
            pointer_field(reflection, component, "Owner")[1] != owner or
            pointer_field(reflection, component, "TextureTarget")[1] != target or
            pointer_field(reflection, target, "Resource", "StructProperty")[1] != resource):
        raise ValueError("Trial identity/resource changed during the bounded sample")
    return {"component": component_desc, "target": target_desc, "owner": object_path(reflection, owner),
            "equipped_identity": [hex(value) for value in identity], "dimensions": [width, height],
            "resource_property": resource_prop, "opaque_resource_address": hex(resource),
            "resource_pointer_windows": graph, "scene_property": scene_prop, "active_scene_dispatch": scene_result,
            "gpu_pixels_verified": False, "gpu_retirement_verified": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--log", type=Path, required=True, help="Current BL1GOTYVR.log")
    parser.add_argument("--sdk-log", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=180.)
    args = parser.parse_args(argv)
    if args.pid <= 0 or not 1 <= args.timeout <= 300 or args.output.exists() or not args.output.parent.is_dir():
        parser.error("Need explicit positive PID, bounded timeout and a new output path")
    exe = args.log.parent / "BorderlandsGOTY.exe"
    arrays = log_inventory(args.log.read_text(encoding="utf-8", errors="replace"))["array_addresses_from_log"]
    reader, layout = WindowsReader(args.pid, exe), None
    result = {"mode": "live-read-only-user-started-scope-trial-observer", "pid": args.pid,
              "trial_started_by_this_tool": False, "game_memory_written": False,
              "gpu_pixels_verified": False, "gpu_retirement_verified": False,
              "limitations": ["Only a manually started SDK trial is observed. This tool does not trigger creation.",
                              "Log and memory reads are non-atomic; pointer windows and decoded code are not rendering/execution proof."]}
    try:
        module = module_identity(reader, args.pid, exe)
        layout = Layout.from_file(exe, module["base"], module["size"], reader.read)
        result["module"] = {**module, "base": hex(module["base"])}
        deadline, last_error = time.monotonic() + args.timeout, None
        while time.monotonic() < deadline:
            with args.sdk_log.open("rb") as stream:
                stream.seek(0, 2)
                stream.seek(max(0, stream.tell() - 1_000_000))
                raw = stream.read(1_000_000)
            state = latest_status(raw)
            if state and state.get("fault"):
                result.update(status="trial_reported_failure", observed_status=state)
                break
            if state and state.get("allocation_attempted") and not state.get("has_owned_resources"):
                result.update(status="trial_ended_before_resource_sample", observed_status=state)
                break
            if state and state.get("has_owned_resources") and state.get("audit", {}).get("target_address"):
                try:
                    evidence = capture(reader, layout, module, arrays, state)
                    if evidence is not None:
                        if module_identity(reader, args.pid, exe) != module:
                            raise ValueError("Process/module identity changed")
                        result.update(status="bounded_resource_evidence_saved_not_pixels", observed_status=state,
                                      evidence=evidence, sdk_log_window_sha256=hashlib.sha256(raw).hexdigest())
                        break
                except (ValueError, OSError, KeyError) as error:
                    last_error = str(error)
            time.sleep(.1)
        else:
            result.update(status="timeout_no_verified_resource_sample", last_sample_error=last_error)
    except Exception as error:
        result.update(status="observer_failed_not_success", error=str(error))
    finally:
        if layout is not None:
            layout.close()
        reader.close()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "status": result["status"], "error": result.get("error"),
                      "observed_status": result.get("observed_status")}, indent=2))


if __name__ == "__main__":
    main()
