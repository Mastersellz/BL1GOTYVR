# Borderlands GOTY Enhanced VR

Native OpenXR VR mod for **Borderlands: Game of the Year Enhanced** on Windows.
It adds stereoscopic rendering, headset 6DoF, motion-controller aiming, native
gamepad input, a VR HUD, and configurable render settings without modifying the
game executable.

> [!IMPORTANT]
> This project targets **Borderlands GOTY Enhanced (2019), Win64/D3D11**. It is
> not compatible with the original 2009 release.

## Current Status

### 0.5.7.6 / physical-interactions SDK 0.4.3

The user confirmed the launcher fix and stable-world centering work in the headset.
The tested installed source snapshot is `fb264e408903`; see
[release provenance](docs/releases/0.5.7.6.json). This is user-reported acceptance,
not exhaustive certification of every runtime or tracking-loss scenario.

- Automatic upright world center from the first tracked gameplay pose, retaining
  natural **6DoF**. No delayed recenter on weapon availability or vehicle changes.
- Known OpenXR LOCAL-origin changes are compensated consistently for eyes,
  hands, aim and composition layers. Manual recenter remains optional.
- Direct LT manual magazine interactions, same-mag return without refill, and
  fresh-mag insertion with acknowledged seating before refill.
- Launcher magazine and handle move together; native idle appearance is preserved.
- Physical left-hand grenades with the existing 3x throw assistance and host-only
  authority. No vanilla reload fallback in configured manual mode.

Details: [world centering](docs/stable-world-center-0.5.7.6.md),
[launcher repair](docs/launcher-native-idle-0.5.7.5.md).

The main gameplay path is working and headset-tested:

- OpenXR output through SteamVR/Steam Link and VDXR/Virtual Desktop
- Geometric stereo rendering
- Stable rotational and positional 6DoF
- Resolution-independent projection and compositor FOV matching
- Quest Touch controller input through an XInput bridge
- Controller-directed weapon and ballistic aim
- VR crosshair and HUD handling
- Configurable square render resolutions from 1536x1536 to 4096x4096
- Automatic loading through a `dxgi.dll` proxy

First-person arm IK, body hiding, alternative capture sources, and native
same-frame multiview remain experimental. `SameFrameStereo=1` expands the
principal UE3 view family to two views and submits both halves in one OpenXR
frame; synchronized alternate-eye rendering remains the per-frame fallback.

## Requirements

- Windows 10 or 11, 64-bit
- Borderlands GOTY Enhanced
- A working OpenXR runtime
- An OpenXR-compatible headset; development and validation target Quest 3
- Visual Studio with the Desktop development with C++ workload, for source builds
- CMake 3.24 or newer, for source builds

Dependencies are fetched automatically by CMake:

- OpenXR SDK 1.1.58
- MinHook 1.3.4
- Dear ImGui 1.91.8

## Installation

Close the game manually and back up the current DLL/manifest before installing.
Copy these files from a matching Release build beside `BorderlandsGOTY.exe`:

```text
BorderlandsGOTYEnhanced\Binaries\Win64\
|- BorderlandsGOTY.exe
|- BL1GOTYVR.dll
|- BL1GOTYVR-build-info.json
|- dxgi.dll
`- BL1GOTYVRConfig.exe   (optional)
```

The DXGI proxy forwards calls to the real system DXGI library and loads
`BL1GOTYVR.dll` before the game creates its first graphics factory.

The generated `build/build-info.json` is installed as
`BL1GOTYVR-build-info.json`. Keep it paired with its DLL.

For the default manual reload and physical grenade features, install a compatible
UnrealSDK/mod manager for BL1 Enhanced and copy
`experiments/physical_grenades/` to
`BorderlandsGOTYEnhanced/sdk_mods/bl1_physical_grenades/`. Use the SDK **0.4.3**
sources from this revision with the matching native DLL; do not mix an older
module with the manual-only native contract. SDK dependencies such as `mods_base`
are supplied by the game's SDK/mod-manager installation, not imported by the
standalone regression tests.

Only one `dxgi.dll` proxy can occupy the game directory. Do not blindly overwrite
an existing proxy, INI, profiles, captures or other SDK modules. Resolve proxy
compatibility explicitly and preserve your configuration. To disable automatic loading,
remove this mod's `dxgi.dll`; the game executable is never patched.

Select and start the desired OpenXR runtime before launching the game. The mod
respects `XR_RUNTIME_JSON` when supplied; otherwise it uses the system
`ActiveRuntime` selection, including SteamVR and VDXR.

## Configuration

Run `BL1GOTYVRConfig.exe` from the game directory. It creates
`BL1GOTYVR.ini` beside the DLL. Most optical and tracking options reload when
settings are saved; changing the render resolution requires restarting the
game.

Recommended starting presets:

| Preset | Game resolution | OpenXR scale |
|---|---:|---:|
| Low | 1536x1536 | 0.75 |
| Medium | 2048x2048 | 1.00 |
| High | 2560x2560 | 1.25 |
| Ultra | 3072x3072 | 1.40 |
| Mega Ultra | 4096x4096 | 1.50 |

Start with **Medium** and increase the resolution only if GPU headroom allows.
The configurator also attempts to update `ResX` and `ResY` in the game's
`WillowEngine.ini`.

See [docs/CONFIGURATION.md](docs/CONFIGURATION.md) for all settings, live
reload behavior, diagnostic keys, and desktop pose simulation.

## Controls

The mod exposes the VR controllers to the game as an XInput controller. Game
bindings therefore continue to determine the final action assigned to each
button.

| Quest control | Default behavior |
|---|---|
| Left thumbstick | Move |
| Right thumbstick | Smooth or snap turn |
| Right trigger | Fire |
| Left trigger | Contextual weapon/magazine grip or right-hip grenade pickup |
| A | Jump |
| B | Close/back (`Escape`) |
| X | Contextual use; not manual magazine release/reload |
| Left grip | Left shoulder action |
| Right grip | Right shoulder action |
| Y tap | Cycle weapon |
| Y hold | Echo/menu back action |
| Y hold + left thumbstick | D-pad/weapon slot selection |
| R3 click | Toggle crouch |
| Left thumbstick in menus/terminals | Navigate up/down |
| Physical controller swing | Native melee attack |
| Left menu button | Reserved by the VR runtime |
| L3 + R3, held for 1 second | Optional explicit recenter; not needed for normal startup |

The right controller pose drives weapon direction and the guarded ballistic aim
override so the VR marker and shot trace remain aligned.

## Building

From a Visual Studio developer command prompt:

```powershell
cmake -S . -B build -A x64
cmake --build build --config Release
```

Or run:

```bat
build.bat
```

`build.bat` discovers Visual Studio/Build Tools through CMake, stops on errors,
and accepts an optional output directory (`build.bat build-check`). Run a CMake
version that supports your installed Visual Studio generator.

Release outputs are generated under `build\Release\`:

- `BL1GOTYVR.dll`: main mod
- `dxgi.dll`: automatic loader proxy
- `BL1GOTYVRConfig.exe`: configuration utility
- `injector.exe`: optional development loader

The target must remain **x64** because `BorderlandsGOTY.exe` is a 64-bit
process.

The DLL logs its version, Git revision and source fingerprint at startup.
`build/build-info.json` records the full project-source fingerprint and toolchain;
local source edits are included even when the Git revision is unchanged. This
identifies the source snapshot, not a guarantee of bit-identical DLLs or unchanged
external dependency checkouts.

### Regression tests

Use a separate build directory so the previous Release binaries remain available:

```powershell
cmake -S . -B build-check -A x64 -DBL1GOTYVR_BUILD_CORE_TESTS=ON -DBL1GOTYVR_BUILD_RENDER_TESTS=OFF
cmake --build build-check --config Release
ctest --test-dir build-check -C Release --output-on-failure
```

The validated configuration runs **95 CTest cases**, **134 SDK simulations** and
**233 Python tooling tests**. For Python tooling, install the offline dependencies
and run:

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -p "test_*.py"
python -m unittest discover -s experiments/physical_grenades -p "test_*.py"
```

The extracted-native-source Python tests also require a compatible `clang++` or
`g++` compiler (on PATH or selected with `CXX`); they do not launch the game.
Baselines and fixtures are included in `tests/`, so no local game-working-copy
folders are required. Set `BL1GOTYVR_BUILD_RENDER_TESTS=ON` separately to enable
the additional D3D11 WARP tests; these are not included in the 95-case count.

Core tests cover stereo-mode reloads, configuration validation and atomic saves,
file-write failures, snap/smooth turning and queued yaw safety, and the
IK/room-scale self-tests. HUD tests run on D3D11 WARP.
These tests do not launch/inject the game or modify its INI files and do not
replace headset validation. See [docs/STABILIZATION.md](docs/STABILIZATION.md).

## Diagnostics

Runtime diagnostics are written to `BL1GOTYVR.log` beside the game executable.
Useful development keys include:

| Key | Action |
|---|---|
| F6 | Toggle desktop pose simulation |
| F8 | Cycle capture source |
| F9 | Diagnostic notice; projection correction stays enabled |
| F10 | Toggle tuning overlay; also advances tracked target in diagnostic capture mode |
| F11 | Toggle capture/pose latency compensation |

These keys are intended for troubleshooting. The default capture and projection
settings are the validated path.

## Architecture

The mod combines several interception layers:

- DXGI proxy loading and D3D11 swap-chain hooks
- UE3 camera and `FSceneView` discovery
- Per-eye camera pose and projection injection
- Pair-paced eye capture and OpenXR composition
- Runtime-specific swapchain format handling
- XInput interception for native controller integration
- HUD extraction or integrated projection, depending on the runtime

The final OpenXR projection layer submits the exact pose and centered vertical
FOV used to render each captured eye. Keeping the rendered rays and compositor
metadata identical is required to prevent world movement during head rotation.

## Known Limitations

- Same-frame re-entry into `GameViewportClient::Draw` is disabled because it
  corrupts the UE3 heap in this game build.
- First-person arm IK and body visibility changes are experimental and guarded.
- Another mod using `dxgi.dll` requires proxy chaining or an alternative loader.
- Game updates may invalidate signatures or reflected UE3 offsets.

## Uninstall

Remove the following files from `Binaries\Win64`:

```text
BL1GOTYVR.dll
dxgi.dll
BL1GOTYVRConfig.exe
BL1GOTYVR.ini
BL1GOTYVR.log
```

If another mod previously supplied `dxgi.dll`, restore that file afterward.

## Disclaimer

This is an unofficial fan project. Borderlands and related trademarks are the
property of their respective owners. Use the mod at your own risk.
