"""Prepare an isolated ultimo-based candidate. Never builds, deploys or runs a game.

Both input trees are read-only. The destination must not exist. Preserve the
accepted LT sequencer, cosmetic grenade SDK, pause/HUD and existing native ABI;
recover ultimo's controller sampling and native hand-render path, not its old
X-gated input or incompatible SDK interface.
"""
import argparse
import hashlib
import json
from pathlib import Path


REFERENCE_SHA = "6deb09f2aec203a76c7434a610b8f281be15dcfa946843cda8ffda522d859f7d"
RELOAD_SHA = "34be860dea3a0e9c70fe8eb4fc216208e9dd8a01f7a260abbda8388670a1860b"
BASE_FILES = ("src/input/XRInput.cpp", "src/input/XRInput.hpp", "src/xr/MotionPairTiming.hpp")
PROOF_FILES = BASE_FILES + ("src/player/ArmIKSystem.cpp", "src/player/TwoBoneIK.cpp",
    "src/player/PoseFrame.hpp", "src/input/AimHook.cpp", "src/xr/FrameLoop.cpp")


def text(path):
    return path.read_text(encoding="utf-8-sig")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Expected exactly one port anchor: {old[:100]!r}")
    return source.replace(old, new, 1)


def section(source, start, end):
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError(f"Ambiguous source section: {start!r}, {end!r}")
    first, last = source.index(start), source.index(end)
    if last <= first:
        raise ValueError("Reversed source section")
    return source[first:last]


def identity_files(root):
    files = {"CMakeLists.txt", "build.bat"}
    for folder, extensions in (("src", {".cpp", ".hpp", ".h", ".asm", ".def"}),
                               ("configurator", {".cpp", ".hpp"}),
                               ("injector", {".cpp"}), ("cmake", {".in"})):
        files.update(p.relative_to(root).as_posix() for p in (root / folder).rglob("*")
                     if p.is_file() and p.suffix in extensions)
    return sorted(files)


def snapshot(root):
    return {name: sha(text(root / name).encode()) for name in identity_files(root)}


def fingerprint(files):
    return sha("".join(f"{name}:{digest}\n" for name, digest in sorted(files.items())).encode())


def port_arms(base, current):
    base = replace_once(base, '#include "../input/InputHook.hpp"',
        '#include "../input/InputHook.hpp"\n#include "../input/GrenadeHandPose.hpp"')
    base = replace_once(base, "    uint64_t cachedPoseGeneration = 0;",
        "    uint64_t cachedPoseGeneration = 0;\n    uint64_t cachedTargetGeneration = 0;\n"
        "    bool grenadeTravelValid = false;\n    Vec3 grenadePalmTravel;")
    getters = section(current, "bool ArmIKSystem::GetRenderHandFrame(",
                      "bool ArmIKSystem::GetLeftGripCenterWorld(")
    base = replace_once(base, "bool ArmIKSystem::GetLeftGripCenterWorld(",
                        getters + "bool ArmIKSystem::GetLeftGripCenterWorld(")
    geometry = section(current, "    m_rig->cachedTargetGeneration = targetGeneration;",
                       "    memcpy(m_rig->cachedLocalToWorld, localToWorld,")
    base = replace_once(base, "    memcpy(m_rig->cachedLocalToWorld, localToWorld,",
                        geometry + "    memcpy(m_rig->cachedLocalToWorld, localToWorld,")
    # Accepted SDK contract hashes this block; changes versus ultimo are indent only.
    start, end = "static void ApplySensorFingerPose(uintptr_t component) {", "bool ArmIKSystem::Apply("
    old, new = section(base, start, end), section(current, start, end)
    if "".join(old.split()) != "".join(new.split()):
        raise ValueError("Sensor fingers changed semantically; selective port requires review")
    return replace_once(base, old, new)


def port_ticket(base, current):
    start, end = "bool FrameLoop::AcquireRenderTicket(", "bool FrameLoop::StageMotionRenderTicket("
    ticket = section(base, start, end)
    # Existing Steam metadata stays diagnostic-only; no second xrLocateSpace.
    ticket = replace_once(ticket, "    const bool currentPoseValid = openXR.GetPoseSnapshot(",
        "    SteamPoseStamp steamPoseStamp = {};\n    const bool currentPoseValid = openXR.GetPoseSnapshot(")
    ticket = replace_once(ticket, "        currentHeadPosition, currentHeadRotation, currentViews);",
        "        currentHeadPosition, currentHeadRotation, currentViews,\n"
        "        openXR.IsSteamRuntime() ? &steamPoseStamp : nullptr);")
    ticket = replace_once(ticket, "        m_activePair.views[1] = currentViews[1];",
        "        m_activePair.views[1] = currentViews[1];\n        m_activePair.steamPoseStamp = steamPoseStamp;")
    ticket = replace_once(ticket, "    ticket.eye = m_nextRenderEye;",
        "    ticket.eye = m_nextRenderEye;\n    input::SetManualGrenadeRenderPhase(ticket.pairSerial, ticket.eye, true);")
    return replace_once(current, section(current, start, end), ticket)


def prepare(reference, current, output):
    reference, current, output = (p.resolve() for p in (reference, current, output))
    if (output.exists() or any(output.is_relative_to(p) or p.is_relative_to(output)
                               for p in (reference, current))):
        raise ValueError("Destination must be new and outside both input trees")
    before_reference, before_current = snapshot(reference), snapshot(current)
    if fingerprint(before_reference) != REFERENCE_SHA:
        raise ValueError("ultimo no longer matches the reviewed reference")
    # Start from ultimo. Explicitly port current feature/ABI files, but never
    # copy its render-time controller relocation or hand-render constructor hook.
    payload = {name: text(reference / name) for name in before_reference}
    for name in before_current:
        if name not in BASE_FILES and name not in ("src/player/ArmIKSystem.cpp", "src/player/ArmIKSystem.hpp"):
            payload[name] = text(current / name)
    payload["src/player/ArmIKSystem.cpp"] = port_arms(
        text(reference / "src/player/ArmIKSystem.cpp"), text(current / "src/player/ArmIKSystem.cpp"))
    header = text(reference / "src/player/ArmIKSystem.hpp")
    header = replace_once(header, "    void SetRenderContext(",
        "    bool GetRenderHandFrame(int hand, TrackingSpaceFrame& frame,\n"
        "        float position[3], float forward[3], float up[3]) const;\n"
        "    bool GetRenderGrenadePositionFrame(TrackingSpaceFrame& frame,\n"
        "        float center[3], float forward[3], float up[3], bool& positionAdjusted) const;\n"
        "    void SetRenderContext(")
    payload["src/player/ArmIKSystem.hpp"] = header
    payload["src/xr/FrameLoop.cpp"] = port_ticket(text(reference / "src/xr/FrameLoop.cpp"),
                                                text(current / "src/xr/FrameLoop.cpp"))
    payload["src/xr/FrameLoop.hpp"] = replace_once(payload["src/xr/FrameLoop.hpp"],
        "    bool HasPreparedMotionPair(uint64_t pair, uint64_t target, uintptr_t pawn, uintptr_t weapon) const;\n", "")
    # Keep confirmed pause behavior, remove the failed CPU tracing intervention.
    camera = payload["src/camera/CameraHook.cpp"]
    camera = "".join(line for line in camera.splitlines(keepends=True)
        if "TraceRenderHands(" not in line and "auto& handDiagnostics =" not in line)
    viewport = section(camera, "bool IsViewportGameThread() {", "bool PrepareMotionPairPostAnimation() {")
    payload["src/camera/CameraHook.cpp"] = replace_once(camera, viewport, "")
    payload["src/camera/CameraHook.hpp"] = replace_once(payload["src/camera/CameraHook.hpp"],
        "bool IsViewportGameThread();\n", "")
    # The diagnostic math header remains for its existing unit tests, with no
    # runtime users. The actual hook pipeline contract must instead prove absence.
    for folder in ("tests", "tools"):
        for path in (current / folder).rglob("*"):
            if path.is_file() and path.suffix in {".cpp", ".hpp", ".cmake", ".py"} and "__pycache__" not in path.parts:
                payload[path.relative_to(current).as_posix()] = text(path)
    payload.pop("tests/HandRenderDataPipeline.cmake", None)
    payload["tests/MotionPairTests.cpp"] = text(reference / "tests/MotionPairTests.cpp")
    for name in PROOF_FILES:
        payload["tests/ultimo_reference/" + name] = text(reference / name)
    for path in (current / "experiments/physical_grenades").iterdir():
        if path.is_file() and path.suffix in {".py", ".toml", ".md"}:
            payload[path.relative_to(current).as_posix()] = text(path)
    # Offline fixture sources required by the retained packaging regression
    # tests. Merely copying these does not import/register/install a scope mod.
    for name in ("sdk_capture_probe.py", "sdk_component_capture_probe.py", "scope_diagnostic_entry.py",
                 "scope_diagnostic_menu.py", "scope_pixel_bridge.py"):
        path = "experiments/scopes/" + name
        payload[path] = text(current / path)
    cmake = payload["CMakeLists.txt"]
    cmake = replace_once(cmake, "foreach(case IN ITEMS acquire stage snapshot)", "foreach(case IN ITEMS acquire stage)")
    cmake = replace_once(cmake, "NAME hand_render_data_pipeline", "NAME ultimo_interactions_pipeline")
    cmake = replace_once(cmake, "/tests/HandRenderDataPipeline.cmake", "/tests/UltimoInteractionsPipeline.cmake")
    payload["CMakeLists.txt"] = cmake
    build_info = json.loads(payload["cmake/build-info.json.in"])
    build_info.update(candidateKind="ultimo-lt-cosmetic-grenades", referenceSourceSha256=REFERENCE_SHA,
                      handRenderConstructorHook=False, renderControllerRelocation=False)
    payload["cmake/build-info.json.in"] = json.dumps(build_info, indent=2) + "\n"
    reload = section(payload["src/input/InputHook.cpp"], "bool InputHook::UpdateShotgunReloadSequence(",
                     "bool InputHook::IsMagCarried()")
    # Match the historical CMake contract, whose end anchor is "\nbool ...".
    if not reload.endswith("\n") or sha(reload[:-1].encode()) != RELOAD_SHA:
        raise ValueError("Accepted LT reload sequencer identity changed")
    for name, source in payload.items():
        if name.startswith("src/") and any(token in source for token in
            ("GetRenderSnapshot(", "TraceRenderHands(", "InstallHandRenderDataHook(", "HasPreparedMotionPair(")):
            raise ValueError(f"Failed render intervention survived in {name}")
    if snapshot(reference) != before_reference or snapshot(current) != before_current:
        raise ValueError("Source changed during preparation")
    payload["README.md"] = (
        "# ultimo + LT + granada cosmética\n\n"
        "Copia de prueba: recarga directa LT sin X; granada visible desde la cadera derecha.\n"
        "NO lanza proyectiles ni consume granadas. Conserva pausa, HUD y ABI SDK actuales.\n"
        "Tracking de mandos y ruta nativa de manos recuperados de ultimo.\n"
        "Sin realineación temporal, hook pre-copia ni trazas CPU de manos.\n"
        "Diagnósticos de mirillas existentes conservados OFF por compatibilidad ABI.\n"
        "No instalada ni validada visualmente; NO se afirma corregido el temblor.\n"
        "No copiar dxgi.dll, INI ni perfiles de otra versión.\n")
    output.mkdir(parents=True)
    for name, source in payload.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(source)
    report = {"kind": "ultimo-selective-interactions-source", "reference": str(reference),
              "referenceSourceSha256": REFERENCE_SHA, "current": str(current),
              "currentSourceSha256Normalized": fingerprint(before_current),
              "output": str(output), "runtimeVerified": False, "installed": False,
              "realProjectileLaunchEnabled": False,
              "files": {name: sha(source.encode()) for name, source in sorted(payload.items())}}
    (output / "preparation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = prepare(args.reference, args.current, args.output)
    print(json.dumps({key: value for key, value in report.items() if key != "files"}, indent=2))


if __name__ == "__main__":
    main()
