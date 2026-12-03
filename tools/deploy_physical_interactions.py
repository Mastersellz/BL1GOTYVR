"""Package/deploy the experimental manual reload + grenade candidate safely.

No process launch/termination. Exact current baseline, closed game, fresh SDK
destination and report required. Never replaces INI, proxy, other SDK modules
or logs. Native/SDK runtime behavior is explicitly NOT certified by deployment.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import uuid
import ast

from deploy_scope_pixel_diagnostic import digest, require_game_closed, verify_candidate

MODULE = "bl1_physical_grenades"
LEGACY_FILES = {"__init__.py", "native_bridge.py", "sdk_grenades.py", "pyproject.toml", "README.md"}
PREVIEW_FILES = LEGACY_FILES | {"sdk_pause_menu.py"}
FILES = PREVIEW_FILES | {"sdk_grenade_launch.py"}
PACKAGE_MANIFEST = "physical-grenades-package.json"
BASELINE = {
    "BL1GOTYVR.dll": "a7d47f903fbd98cdee1d7454365ebbcf4f88ed2f55ff099a74ab6484ea574d6e",
    "BL1GOTYVR-build-info.json": "5dc115a6449b74fafbe0d83e851d909c4f117fa9bbadd389acea3fd8ac4a69e7",
    "dxgi.dll": "88344fdd9fb23f3fca416627e0fd2d24b019be2dba0d7f6b3c0d281a77ac4e35",
    "BL1GOTYVR.ini": "d3d8828e53cae76820793e85a6aeac081004b8d3e36241a08ea94a60dc8e6f36",
}


def package_digest(files):
    return hashlib.sha256("".join(f"{name}\0{sha}\n" for name, sha in sorted(files.items())).encode()).hexdigest()


def grip_abi(source):
    # Read a literal declaration only. Never import or execute a packaged SDK.
    if b"BL1VRGrenadeGripGeometry" not in source:
        return None
    for node in ast.parse(source).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="GRIP_GEOMETRY_ABI" for t in node.targets):
            if isinstance(node.value,ast.Constant) and type(node.value.value) is int and node.value.value in (1,2):
                return node.value.value
            raise ValueError("Unsupported declared grip geometry ABI")
    return 1  # Prior ABI-1 bridge packages used a hardcoded literal.


def manual_only_contract(source):
    """Read the SDK requirement without importing or running packaged code."""
    declarations = [node for node in ast.parse(source).body if isinstance(node, ast.Assign) and
                    any(isinstance(target, ast.Name) and target.id == "MANUAL_ONLY_RELOAD_CONTRACT"
                        for target in node.targets)]
    if not declarations:
        if b"BL1VRManualOnlyReloadContract" in source:
            raise ValueError("Missing declared manual-only reload contract")
        return None  # Historical packages remain verifiable for pinned backups.
    if (len(declarations) != 1 or not isinstance(declarations[0].value, ast.Constant) or
            type(declarations[0].value.value) is not int or declarations[0].value.value != 1 or
            b"BL1VRManualOnlyReloadContract" not in source):
        raise ValueError("Unsupported declared manual-only reload contract")
    return 1


def verify_manual_only_pairing(sdk, info):
    required = sdk.get("native_manual_only_reload_contract")
    native = info.get("nativeManualOnlyReloadContract")
    if required is None and native is None:
        return  # Legacy-to-legacy only; cannot pair either with manual-only v1.
    if type(required) is not int or type(native) is not int or required != 1 or native != required:
        raise ValueError("Native/SDK manual-only reload contract mismatch; no files replaced")


def verify_package(path):
    manifest = json.loads((path / PACKAGE_MANIFEST).read_text(encoding="utf-8"))
    launching = manifest.get("physical_throw_contract") == 1
    expected_files = FILES if launching else PREVIEW_FILES if manifest.get("native_pause_menu_state_abi") == 1 else LEGACY_FILES
    if launching and (manifest.get("real_projectile_launch_enabled") is not True or
                      manifest.get("diagnostic_mode") != "physical-throw-spawn-at-hand" or
                      manifest.get("native_motion_release_abi") != 1):
        raise ValueError("Physical throw package contract/metadata mismatch")
    if not launching and manifest.get("real_projectile_launch_enabled") is True:
        raise ValueError("Undeclared physical throw package")
    if (manifest.get("module") != MODULE or manifest.get("kind") != "experimental-physical-grenades-SDK" or
            manifest.get("runtime_verified") is not False or set(manifest.get("files", {})) != expected_files or
            {item.name for item in path.iterdir() if item.name != "__pycache__"} != expected_files | {PACKAGE_MANIFEST}):
        raise ValueError("Not the exact experimental grenade SDK package")
    cache = path / "__pycache__"
    if cache.exists() and (cache.is_symlink() or not cache.is_dir()):
        raise ValueError("Unexpected SDK bytecode-cache path")
    for name, sha in manifest["files"].items():
        file = path / name
        if file.is_symlink() or not file.is_file() or digest(file) != sha:
            raise ValueError("SDK package file identity mismatch")
        if name.endswith(".py"):
            compile(file.read_bytes(), str(file), "exec")
    if manifest.get("source_sha256") != package_digest(manifest["files"]):
        raise ValueError("SDK package aggregate identity mismatch")
    required_grip = grip_abi((path / "native_bridge.py").read_bytes())
    if required_grip is not None and manifest.get("native_grip_geometry_abi") != required_grip:
        raise ValueError(f"SDK requires declared grenade grip geometry ABI {required_grip}")
    required_manual = manual_only_contract((path / "native_bridge.py").read_bytes())
    declared_manual = manifest.get("native_manual_only_reload_contract")
    if (required_manual != declared_manual or
            (declared_manual is not None and type(declared_manual) is not int)):
        raise ValueError("SDK requires matching declared manual-only reload contract")
    return manifest


def build_package(source, output):
    if output.exists() or not output.parent.is_dir():
        raise ValueError("SDK package output must be a new directory")
    payload = {name: (source / name).read_bytes() for name in FILES}
    for name, data in payload.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
    required_manual = manual_only_contract(payload["native_bridge.py"])
    output.mkdir()
    for name, data in payload.items():
        with (output / name).open("xb") as stream:
            stream.write(data)
    files = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
    manifest = {"module": MODULE, "kind": "experimental-physical-grenades-SDK", "files": files,
                "source_sha256": package_digest(files), "runtime_verified": False,
                 "startup_allocates_engine_objects": False, "authority": "local-host-only",
                  "native_stereo_phase_abi": 1,
                   "native_launcher_reload_guard_abi": 1,
                   "native_pause_menu_state_abi": 1,
                 "physical_throw_contract": 1, "native_motion_release_abi": 1,
                  "diagnostic_mode": "physical-throw-spawn-at-hand", "real_projectile_launch_enabled": True}
    required_grip = grip_abi(payload["native_bridge.py"])
    if required_grip is not None:
        manifest["native_grip_geometry_abi"] = required_grip
    if required_manual is not None:
        manifest["native_manual_only_reload_contract"] = required_manual
    (output / PACKAGE_MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return verify_package(output)


def verify_native(build):
    dll, info = verify_candidate(build)  # Also retain the paused scope diagnostic ABI, OFF.
    if info.get("sourceId") == "7603df552d6b" or str(info.get("candidateKind", "")).startswith("work-in-progress"):
        raise ValueError("Rejected or incomplete manual-only candidate; deployment forbidden")
    # A matching JSON alone did not detect a stale incremental VRMod object.
    # Check the actual ID printed by the native startup log before replacing files.
    if info["sourceId"].encode("ascii") + b"\0" not in dll.read_bytes():
        raise ValueError("Native embedded source ID differs from candidate manifest; rebuild before deployment")
    import pefile
    image = pefile.PE(str(dll))
    try:
        names = {symbol.name for symbol in image.DIRECTORY_ENTRY_EXPORT.symbols}
        if not {b"BL1VRGrenadeRead", b"BL1VRGrenadeHeartbeat", b"BL1VRGrenadeAck"} <= names:
            raise ValueError("Candidate lacks physical grenade ABI 1")
        if info.get("nativeGrenadeStereoPhaseAbi") == 1 and b"BL1VRGrenadeRenderPhase" not in names:
            raise ValueError("Candidate declares but lacks grenade stereo-phase ABI 1")
        if info.get("nativeLauncherReloadGuardAbi") == 1 and not {b"BL1VRLauncherReloadHeartbeat", b"BL1VRShouldBlockLauncherReload"} <= names:
            raise ValueError("Candidate declares but lacks launcher reload guard ABI 1")
        contract = info.get("nativeManualOnlyReloadContract")
        if contract is not None and (type(contract) is not int or contract != 1 or
                                    b"BL1VRManualOnlyReloadContract" not in names):
            raise ValueError("Candidate lacks declared manual-only reload contract 1")
        if info.get("nativePauseMenuStateAbi") == 1 and b"BL1VRPauseMenuHeartbeat" not in names:
            raise ValueError("Candidate declares but lacks pause movie state ABI 1")
        if info.get("nativeGrenadeGripGeometryAbi") in (1,2) and b"BL1VRGrenadeGripGeometry" not in names:
            raise ValueError("Candidate declares but lacks grenade grip geometry ABI 1")
    finally:
        image.close()
    return dll, info


def upgrade_from_report(path, sha):
    if digest(path) != sha:
        raise ValueError("Previous deployment report digest mismatch")
    previous = json.loads(path.read_text(encoding="utf-8"))
    if (previous.get("kind") != "experimental-physical-interactions-deployment" or
            previous.get("candidate_identity_verified") is not True or
            previous.get("proxy_and_complete_ini_unchanged") is not True or
            set(previous.get("after", {})) != set(BASELINE) or
            previous["after"]["dxgi.dll"] != BASELINE["dxgi.dll"] or
            not isinstance(previous.get("sdk_source_sha256"), str) or len(previous["sdk_source_sha256"]) != 64):
        raise ValueError("Not a verified previous physical interactions deployment")
    return previous


def deploy(build, package, binaries, report, check_closed=require_game_closed, verify=verify_native,
           approved_baseline=None, replace_sdk_source=None, approved_proxy_sha256=None):
    sdk_root = binaries.parent.parent / "sdk_mods"
    destination = sdk_root / MODULE
    if (binaries.name != "Win64" or binaries.parent.name != "Binaries" or not sdk_root.is_dir() or
            (destination.exists() and replace_sdk_source is None) or destination.is_symlink() or report.exists() or not report.parent.is_dir()):
        raise ValueError("Need explicit game Win64, absent or explicitly pinned SDK destination and new report")
    check_closed()
    before = {name: digest(binaries / name) for name in BASELINE}
    expected = BASELINE if approved_baseline is None else approved_baseline
    # A newer proxy may already be user-approved. Its exact digest must be
    # explicitly supplied with an approved checkpoint, never discovered/trusted
    # from the live installation. The proxy itself is NEVER replaced here.
    if approved_proxy_sha256 is not None and (approved_baseline is None or
            len(approved_proxy_sha256) != 64 or any(c not in "0123456789abcdef" for c in approved_proxy_sha256)):
        raise ValueError("Explicit proxy pin requires an approved baseline and SHA256")
    expected_proxy = BASELINE["dxgi.dll"] if approved_proxy_sha256 is None else approved_proxy_sha256
    compared = set(BASELINE) if approved_baseline is None else set(BASELINE) - {"BL1GOTYVR.ini"}
    if (set(expected) != set(BASELINE) or expected["dxgi.dll"] != expected_proxy or
            any(before[name] != expected[name] for name in compared)):
        raise ValueError("Installed baseline differs from checkpoint; no files replaced")
    old_sdk = None
    if replace_sdk_source is not None:
        old_sdk = verify_package(destination)
        if old_sdk["source_sha256"] != replace_sdk_source:
            raise ValueError("Installed grenade SDK differs from explicitly pinned source")
    sdk = verify_package(package)
    dll, info = verify(build)
    verify_manual_only_pairing(sdk, info)
    if sdk.get("native_stereo_phase_abi") == 1 and info.get("nativeGrenadeStereoPhaseAbi") != 1:
        raise ValueError("SDK requires native grenade stereo-phase ABI 1; no files replaced")
    if sdk.get("native_launcher_reload_guard_abi") == 1 and info.get("nativeLauncherReloadGuardAbi") != 1:
        raise ValueError("SDK requires native launcher reload guard ABI 1; no files replaced")
    if sdk.get("native_pause_menu_state_abi") == 1 and info.get("nativePauseMenuStateAbi") != 1:
        raise ValueError("SDK requires native pause movie state ABI 1; no files replaced")
    if sdk.get("native_motion_release_abi") == 1 and info.get("nativeGrenadeMotionReleaseAbi") != 1:
        raise ValueError("SDK requires native motion-release ABI 1; no files replaced")
    if sdk.get("native_grip_geometry_abi") is not None and info.get("nativeGrenadeGripGeometryAbi") != sdk["native_grip_geometry_abi"]:
        raise ValueError("SDK requires matching native grenade grip geometry ABI; no files replaced")
    candidate = digest(dll)
    replace_native = candidate != before["BL1GOTYVR.dll"]
    previous_manifest = json.loads((binaries / "BL1GOTYVR-build-info.json").read_text(encoding="utf-8"))
    manifest = {**info, "scopePixelDiagnostic": previous_manifest["scopePixelDiagnostic"],
                "physicalInteractions": {"kind": "experimental-manual-reload-and-grenades",
                    "nativeGrenadeAbi": 1, "sdkSourceSha256": sdk["source_sha256"],
                    "runtimeVerified": False, "gripAndMagazineGeometryCalibrated": False,
                     "grenadeAuthority": "local-host-only",
                      **({"nativeStereoPhaseAbi": 1} if sdk.get("native_stereo_phase_abi") == 1 else {}),
                      **({"nativePauseMenuStateAbi": 1} if sdk.get("native_pause_menu_state_abi") == 1 else {}),
                      **({"nativeGripGeometryAbi": sdk["native_grip_geometry_abi"]} if "native_grip_geometry_abi" in sdk else {}),
                     **({"grenadeDiagnosticMode": sdk["diagnostic_mode"],
                         "realProjectileLaunchEnabled": sdk["real_projectile_launch_enabled"],
                         **({"physicalThrowContract": 1} if sdk.get("physical_throw_contract") == 1 else {})}
                         if "real_projectile_launch_enabled" in sdk else {})}}
    if sdk.get("native_motion_release_abi") == 1:
        manifest["physicalInteractions"]["nativeMotionReleaseAbi"] = 1
    if sdk.get("native_manual_only_reload_contract") == 1:
        manifest["physicalInteractions"]["nativeManualOnlyReloadContract"] = 1
    previous_range = previous_manifest.get("physicalInteractions", {}).get("grenadeRangeAssistance")
    if (previous_range is not None and old_sdk is not None and
            old_sdk["files"].get("sdk_grenade_launch.py") == sdk["files"].get("sdk_grenade_launch.py")):
        manifest["physicalInteractions"]["grenadeRangeAssistance"] = {
            **previous_range, "nativeDllUnchanged": not replace_native, "runtimeVerified": False}
    payload = (json.dumps(manifest, indent=2) + "\n").encode()
    nonce = uuid.uuid4().hex
    backup = binaries / ("vr-backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-physical-" + info["sourceId"] + "-" + nonce[:8])
    backup.mkdir()
    for name in (*BASELINE, "BL1GOTYVR.log", "Plugins/unrealsdk.log"):
        source = binaries / name
        if source.is_file():
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    if {name: digest(backup / name) for name in BASELINE} != before:
        raise ValueError("Baseline changed during backup; no installation")
    staged_sdk = sdk_root / ("." + MODULE + "-staging-" + nonce)
    staged_dll = binaries / (".physical-" + nonce + ".dll")
    staged_info = binaries / (".physical-" + nonce + ".json")
    sdk_backup = sdk_root / ("." + MODULE + "-backup-" + replace_sdk_source[:12] + "-" + nonce) if old_sdk else None
    shutil.copytree(package, staged_sdk)
    verify_package(staged_sdk)
    if replace_native:
        shutil.copy2(dll, staged_dll)
    with staged_info.open("xb") as stream:
        stream.write(payload)
    if replace_native and digest(staged_dll) != candidate:
        raise ValueError("Staged native candidate identity differs")
    check_closed()
    if ({name: digest(binaries / name) for name in BASELINE} != before or
            (old_sdk is None and destination.exists()) or
            (old_sdk is not None and verify_package(destination) != old_sdk)):
        raise ValueError("Concurrent file change; no replacement")
    if sdk_backup is not None:
        destination.rename(sdk_backup)
    try:
        staged_sdk.rename(destination)
    except OSError:
        if sdk_backup is not None and not destination.exists():
            sdk_backup.rename(destination)
        raise
    native_replaced = False
    try:
        if replace_native:
            staged_dll.replace(binaries / "BL1GOTYVR.dll")
            native_replaced = True
        staged_info.replace(binaries / "BL1GOTYVR-build-info.json")
    except OSError:
        # Restore ONLY replacements we made, and only while identity still exact.
        if native_replaced and digest(binaries / "BL1GOTYVR.dll") == candidate:
            shutil.copy2(backup / "BL1GOTYVR.dll", staged_dll)
            staged_dll.replace(binaries / "BL1GOTYVR.dll")
        if verify_package(destination) == sdk:
            destination.rename(sdk_root / ("." + MODULE + "-incomplete-" + nonce))
            if sdk_backup is not None:
                sdk_backup.rename(destination)
        raise
    after = {name: digest(binaries / name) for name in BASELINE}
    installed_sdk = verify_package(destination)
    result = {"kind": "experimental-physical-interactions-deployment", "timestamp_utc": datetime.now(timezone.utc).isoformat(),
              "source_id": info["sourceId"], "source_sha256": info["sourceSha256"], "sdk_source_sha256": installed_sdk["source_sha256"],
              "before": before, "after": after, "backup": str(backup.resolve()), "sdk_destination": str(destination.resolve()),
              "sdk_backup": str(sdk_backup.resolve()) if sdk_backup else None,
              "previous_sdk_source_sha256": old_sdk["source_sha256"] if old_sdk else None,
              "native_dll_unchanged": after["BL1GOTYVR.dll"] == before["BL1GOTYVR.dll"],
              "proxy_and_complete_ini_unchanged": all(before[name] == after[name] for name in ("dxgi.dll", "BL1GOTYVR.ini")),
              "candidate_identity_verified": after["BL1GOTYVR.dll"] == candidate and after["BL1GOTYVR-build-info.json"] == hashlib.sha256(payload).hexdigest(),
              "runtime_verified": False, "game_started_or_stopped": False, "physical_scopes_deployed": False,
              "rollback": "Game closed and identities verified: preserve current SDK under a leading-dot name, restore previous SDK from sdk_backup (when present) and ONLY DLL/build-info from backup. Never restore historical INI/proxy/logs/profiles."}
    with report.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    if not result["proxy_and_complete_ini_unchanged"] or not result["candidate_identity_verified"]:
        raise ValueError("Deployment/concurrent file change: inspect retained report, no auto-restore")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    build = sub.add_parser("package")
    build.add_argument("--source", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    install = sub.add_parser("install")
    for name in ("build", "package", "game-bin", "report"):
        install.add_argument("--" + name, type=Path, required=True)
    install.add_argument("--install-experimental-candidate", action="store_true", required=True)
    install.add_argument("--previous-deployment-report", type=Path)
    install.add_argument("--previous-report-sha256")
    args = parser.parse_args()
    previous = None
    if args.action == "install":
        if bool(args.previous_deployment_report) != bool(args.previous_report_sha256):
            parser.error("Upgrade requires both previous report and exact report SHA256")
        if args.previous_deployment_report:
            previous = upgrade_from_report(args.previous_deployment_report, args.previous_report_sha256)
    result = (build_package(args.source, args.output) if args.action == "package" else
              deploy(args.build, args.package, args.game_bin, args.report,
                     approved_baseline=previous["after"] if previous else None,
                     replace_sdk_source=previous["sdk_source_sha256"] if previous else None))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
