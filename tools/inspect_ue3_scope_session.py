"""Collect scope, socket and capture-API schemas together using VM_READ only.

No SDK hooks, engine calls, camera creation, process start/stop or game writes.
Run against a PID the user has already opened. Outputs must be new files.
"""

import argparse
import hashlib
import json
from pathlib import Path

from inspect_ue3_scopes import Reflection, WindowsReader, live_inventory, log_inventory
from inspect_ue3_scope_details import investigate
from inspect_ue3_capture_api import collect
from inspect_ue3_capture_native import collect_live


def collect_session(reader, arrays):
    inventory = live_inventory(reader, arrays)
    identities = inventory["validated_identity_candidates"]
    if len(identities) != 1:
        raise ValueError("Need exactly one validated equipped identity; no detailed reads attempted")
    identity = tuple(int(value, 16) for value in identities[0])
    reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
    details = investigate(reflection, identity, inventory)
    api = collect(reflection, identity)
    if reflection.identity(identity[0]) != identity:
        raise ValueError("Equipped identity changed before the combined result was saved")
    return inventory, details, api


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--native", action="store_true",
                        help="Also VM_READ bounded capture native wrappers/direct callees; never calls them")
    args = parser.parse_args(argv)
    if args.pid <= 0:
        parser.error("PID must be positive")
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Output must be a new file in an existing directory")
    raw = args.log.read_bytes()
    historical = log_inventory(raw.decode("utf-8", errors="replace"))
    reader = WindowsReader(args.pid, args.log.parent / "BorderlandsGOTY.exe")
    native = None
    try:
        inventory, details, api = collect_session(reader, historical["array_addresses_from_log"])
        if args.native:
            arrays = historical["array_addresses_from_log"]
            reflection = Reflection(reader.read, arrays["GNames"], arrays["GObjects"])
            identity = tuple(int(value, 16) for value in details["identity"])
            native = collect_live(reader, reflection, identity, api, args.pid,
                                  args.log.parent / "BorderlandsGOTY.exe")
    finally:
        reader.close()
    result = {"mode": "live-read-only", "pid": args.pid, "combined_scope_session": True,
              "log_path": str(args.log.resolve()), "log_sha256": hashlib.sha256(raw).hexdigest(),
              "log": historical, "live": inventory, "details": details, "capture_api": api}
    if native is not None:
        result["native_capture"] = native
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "identity": details["identity"],
                      "scope_and_socket_read_completed": True,
                      "native_functions_captured": sum(e["status"] == "captured" for e in native["functions"]) if native else 0,
                      "apis": [{key: entry[key] for key in ("requested", "status")} for entry in api["apis"]]}, indent=2))


if __name__ == "__main__":
    main()
