"""Console-only SDK diagnostic entry. Import and installation never allocate.

The installed package calls bootstrap() once. Actual allocation requires the
explicit user console command `bl1_scope_capture run`, then a valid PlayerTick.
"""

import importlib
import json

COMMAND = "bl1_scope_capture"


class DiagnosticCommands:
    def __init__(self, sdk, probe):
        self.sdk, self.probe = sdk, probe

    def install(self):
        if self.sdk.commands.has_command(COMMAND):
            raise RuntimeError("Scope diagnostic command already exists; refusing replacement")
        if not self.sdk.commands.add_command(COMMAND, self.dispatch):
            raise RuntimeError("Could not register the scope diagnostic command")
        self.sdk.logging.info("[ScopeComponentDiagnostic] Loaded OFF. This is NOT physical scopes. "
                              "Commands: bl1_scope_capture preflight | run | pixels | stop | status. "
                              "run explicitly permits one 256x256 / requested 10 fps allocation trial; "
                              "stop is queued after 30 seconds on eligible PlayerTick. No VR image is submitted.")

    def dispatch(self, line, cmd_len):
        argument = line[cmd_len:].strip().casefold()
        try:
            if argument == "preflight":
                self.probe.install()
                self.probe.request_preflight()
            elif argument == "run":
                if self.probe.status().get("allocation_attempted", False):
                    raise RuntimeError("Single-use trial already consumed; do not retry in this process")
                self.probe.install()
                self.probe.request_start(allow_engine_creation=True)
                self.sdk.logging.info("[ScopeComponentDiagnostic] Explicit single-use engine allocation trial queued. "
                                       "This does not enable physical scopes or change the principal camera.")
            elif argument == "pixels":
                self.probe.request_pixel_trial()
                self.sdk.logging.info("[ScopePixelDiagnostic] Explicit lifecycle + numeric GPU identity/readback trial queued. "
                                      "No VR image is submitted. Saved pixels still require content validation.")
            elif argument == "stop":
                self.probe.request_stop()
            elif argument not in ("", "status", "help"):
                raise ValueError("Use preflight, run, pixels, stop or status; no code/expression arguments are accepted")
            self.sdk.logging.info("[ScopeComponentDiagnostic] " + json.dumps(self.probe.status(), allow_nan=False))
        except Exception as error:
            self.sdk.logging.error(f"[ScopeComponentDiagnostic] Request rejected: {error}")


def bootstrap():
    sdk = importlib.import_module("unrealsdk")
    if __package__:
        module = importlib.import_module(".sdk_component_capture_probe", __package__)
    else:
        module = importlib.import_module("sdk_component_capture_probe")
    result = DiagnosticCommands(sdk, module.make_probe())
    result.install()
    return result
