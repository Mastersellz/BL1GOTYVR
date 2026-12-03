"""Deploy only the explicitly opt-in native pixel diagnostic, NOT scopes.

Requires the exact accepted main/manifest/proxy, a closed game, an export-checked
candidate and a new report. Backs up baseline files/logs first. Never restores or
changes INI/proxy/SDK, and never launches or stops any process.
"""

import argparse
import ctypes as c
from ctypes import wintypes as w
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import uuid

BASELINE = {"BL1GOTYVR.dll": "668521bd2298db41e1b50e7c04c823674836de0b1d3df7057b1474959b003452",
            "BL1GOTYVR-build-info.json": "a36005f7efefdf0fb3f392deafa2076ca502f25a520ce0121a46365dbac1f6a4",
            "dxgi.dll": "88344fdd9fb23f3fca416627e0fd2d24b019be2dba0d7f6b3c0d281a77ac4e35"}
PROTECTED = (*BASELINE, "BL1GOTYVR.ini")
EXPORTS = {b"BL1VRScopePixelArm", b"BL1VRScopePixelStatus", b"BL1VRScopePixelCopy"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_game_closed():
    class Process(c.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                    ("th32DefaultHeapID", c.c_size_t), ("th32ModuleID", w.DWORD), ("cntThreads", w.DWORD),
                    ("th32ParentProcessID", w.DWORD), ("pcPriClassBase", w.LONG), ("dwFlags", w.DWORD),
                    ("szExeFile", w.WCHAR * 260)]
    api = c.WinDLL("kernel32", use_last_error=True)
    api.CreateToolhelp32Snapshot.argtypes, api.CreateToolhelp32Snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    api.Process32FirstW.argtypes, api.Process32FirstW.restype = [w.HANDLE, c.POINTER(Process)], w.BOOL
    api.Process32NextW.argtypes, api.Process32NextW.restype = [w.HANDLE, c.POINTER(Process)], w.BOOL
    api.CloseHandle.argtypes, api.CloseHandle.restype = [w.HANDLE], w.BOOL
    snapshot = api.CreateToolhelp32Snapshot(2, 0)
    if snapshot == c.c_void_p(-1).value:
        raise OSError(c.get_last_error(), "Cannot verify that the game is closed")
    try:
        item = Process()
        item.dwSize = c.sizeof(item)
        if not api.Process32FirstW(snapshot, c.byref(item)):
            raise OSError(c.get_last_error(), "Cannot inspect process inventory")
        count = 0
        while True:
            count += 1
            if count > 65536:
                raise ValueError("Process inventory exceeded bound")
            if item.szExeFile.casefold() == "borderlandsgoty.exe":
                raise ValueError("Game is open; user must close it manually before deployment")
            if not api.Process32NextW(snapshot, c.byref(item)):
                if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES, not an unreadable partial inventory.
                    raise OSError(c.get_last_error(), "Cannot complete process inventory")
                break
    finally:
        api.CloseHandle(snapshot)


def verify_candidate(build):
    import pefile
    dll = build / "Release" / "BL1GOTYVR.dll"
    info = json.loads((build / "build-info.json").read_text(encoding="utf-8"))
    if (re.fullmatch(r"[0-9a-f]{64}", info.get("sourceSha256", "")) is None or
            info.get("sourceId") != info["sourceSha256"][:12] or info.get("architecture") != "x64"):
        raise ValueError("Unverified candidate build identity")
    image = pefile.PE(str(dll))
    try:
        names = {symbol.name for symbol in image.DIRECTORY_ENTRY_EXPORT.symbols}
        if image.FILE_HEADER.Machine != 0x8664 or not EXPORTS <= names:
            raise ValueError("Candidate lacks the isolated native diagnostic ABI")
    finally:
        image.close()
    return dll, info


def baseline_from_report(path, expected_sha256):
    if digest(path) != expected_sha256:
        raise ValueError("Previous deployment report digest mismatch")
    previous = json.loads(path.read_text(encoding="utf-8"))
    if (previous.get("kind") != "opt-in-native-scope-pixel-diagnostic-deployment-NOT-physical-scopes" or
            not previous.get("candidate_identity_verified") or previous.get("physical_scopes_deployed") is not False or
            previous.get("after", {}).get("dxgi.dll") != BASELINE["dxgi.dll"]):
        raise ValueError("Not a verified previous diagnostic deployment")
    return {name: previous["after"][name] for name in BASELINE}


def deploy(build, binaries, report_path, check_closed=require_game_closed, verify=verify_candidate,
           approved_baseline=None):
    if (binaries.name != "Win64" or binaries.parent.name != "Binaries" or
            not binaries.is_dir() or report_path.exists() or not report_path.parent.is_dir()):
        raise ValueError("Need explicit game Binaries/Win64 and new report path")
    check_closed()
    before = {name: digest(binaries / name) for name in PROTECTED}
    expected_baseline = BASELINE if approved_baseline is None else approved_baseline
    if (set(expected_baseline) != set(BASELINE) or expected_baseline["dxgi.dll"] != BASELINE["dxgi.dll"] or
            any(before[name] != expected for name, expected in expected_baseline.items())):
        raise ValueError("Installed main/manifest/proxy is not the explicitly accepted baseline; no files replaced")
    dll, info = verify(build)
    candidate_sha = digest(dll)
    manifest = {**info, "scopePixelDiagnostic": {
        "kind": "opt-in-gpu-pixel-diagnostic-NOT-physical-scopes", "defaultEnabled": False,
        "nativeAbi": 1, "requiresExplicitSdkPixelAction": True,
        "vrSubmissionEnabled": False, "sceneContentVerified": False, "gpuRetirementVerified": False}}
    payload = (json.dumps(manifest, indent=2) + "\n").encode()
    nonce = uuid.uuid4().hex
    backup = binaries / ("vr-backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") +
                         "-scope-pixel-" + info["sourceId"] + "-" + nonce[:8])
    backup.mkdir()
    for name in PROTECTED:
        shutil.copy2(binaries / name, backup / name)
    for name in ("BL1GOTYVR.log", "Plugins/unrealsdk.log"):
        source = binaries / name
        if source.is_file():
            destination = backup / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    if any(digest(backup / name) != before[name] for name in PROTECTED):
        raise ValueError("Baseline changed while being backed up; retained backup, no installation")
    staging_dll = binaries / (".scope-pixel-" + nonce + ".dll")
    staging_manifest = binaries / (".scope-pixel-" + nonce + ".json")
    shutil.copy2(dll, staging_dll)
    with staging_manifest.open("xb") as stream:
        stream.write(payload)
    if digest(staging_dll) != candidate_sha:
        raise ValueError("Candidate staging digest mismatch")
    check_closed()
    if {name: digest(binaries / name) for name in PROTECTED} != before:
        raise ValueError("Installed files changed concurrently; no replacement")
    staging_dll.replace(binaries / "BL1GOTYVR.dll")
    try:
        staging_manifest.replace(binaries / "BL1GOTYVR-build-info.json")
    except OSError:
        # Undo only our own replacement when its identity is still exact. Never
        # revert a concurrently modified external file or any INI/proxy/log.
        if digest(binaries / "BL1GOTYVR.dll") == candidate_sha:
            shutil.copy2(backup / "BL1GOTYVR.dll", staging_dll)
            staging_dll.replace(binaries / "BL1GOTYVR.dll")
        raise
    after = {name: digest(binaries / name) for name in PROTECTED}
    report = {"kind": "opt-in-native-scope-pixel-diagnostic-deployment-NOT-physical-scopes",
              "timestamp_utc": datetime.now(timezone.utc).isoformat(), "source_id": info["sourceId"],
              "source_sha256": info["sourceSha256"], "backup": str(backup.resolve()),
              "before": before, "after": after, "default_enabled": False,
              "proxy_and_complete_ini_unchanged": all(before[name] == after[name] for name in ("dxgi.dll", "BL1GOTYVR.ini")),
              "candidate_identity_verified": after["BL1GOTYVR.dll"] == candidate_sha and
                  after["BL1GOTYVR-build-info.json"] == hashlib.sha256(payload).hexdigest(),
              "game_process_started_or_stopped": False, "capture_trial_executed": False,
              "physical_scopes_deployed": False, "gpu_pixels_verified": False,
              "rollback": "Game closed: restore ONLY BL1GOTYVR.dll and BL1GOTYVR-build-info.json from this backup. Do not restore historical INI/proxy/logs."}
    with report_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    if not report["proxy_and_complete_ini_unchanged"] or not report["candidate_identity_verified"]:
        raise ValueError("Deployment identity/concurrent protected-file change; inspect retained report, do not auto-restore")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--game-bin", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--install-opt-in-diagnostic", action="store_true", required=True)
    parser.add_argument("--previous-deployment-report", type=Path)
    parser.add_argument("--previous-report-sha256")
    args = parser.parse_args(argv)
    if bool(args.previous_deployment_report) != bool(args.previous_report_sha256):
        parser.error("Upgrade requires both previous report and exact report SHA256")
    baseline = (baseline_from_report(args.previous_deployment_report, args.previous_report_sha256)
                if args.previous_deployment_report else None)
    print(json.dumps(deploy(args.build, args.game_bin, args.report, approved_baseline=baseline), indent=2))


if __name__ == "__main__":
    main()
