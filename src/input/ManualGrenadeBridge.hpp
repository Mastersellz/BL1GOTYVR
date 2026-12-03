#pragma once
#include <Windows.h>
#include <cstdint>

namespace bl1gotyvr::input {
enum class GrenadeCommandMode : uint32_t { Cancel = 0, Held = 1, Throw = 2 };
enum class GrenadeAck : uint32_t { None = 0, PreviewReady = 1, Rejected = 2, Thrown = 3 };
struct GrenadeCommand {
    uint32_t abi = 1, bytes = sizeof(GrenadeCommand);
    uint64_t token = 0, controller = 0, pawn = 0, weapon = 0, updatedMs = 0;
    uint32_t mode = 0, reserved = 0;
    float position[3] = {};
    int32_t rotation[3] = {};
    float velocity[3] = {};
};
static_assert(sizeof(GrenadeCommand) == 96);
struct GrenadeRenderPhase {
    uint32_t abi = 1, bytes = sizeof(GrenadeRenderPhase);
    uint64_t pairSerial = 0, updatedMs = 0;
    uint32_t eye = 0, active = 0;
};
static_assert(sizeof(GrenadeRenderPhase) == 32);
// Geometry ABI 2: valid=1 conservative bound, valid=2 verified render profile.
// SDK publishes only geometry of its OWN cosmetic component. No UObject calls
// from animation/input/render threads; existing 96/32-byte ABIs stay unchanged.
struct GrenadeGripGeometry {
    uint32_t abi = 2, bytes = sizeof(GrenadeGripGeometry);
    uint64_t token = 0, controller = 0, pawn = 0, weapon = 0, updatedMs = 0;
    float halfExtents[3] = {};
    uint32_t valid = 0;
};
static_assert(sizeof(GrenadeGripGeometry) == 64);
bool ReadHeldGrenadeGripGeometry(uint64_t controller, uint64_t pawn, uint64_t weapon,
                                GrenadeGripGeometry& geometry);
// Render scheduler publishes numbers only. SDK mutates its cosmetic component
// on PlayerTick before eye zero; never between the two eyes of a pair.
void SetManualGrenadeRenderPhase(uint64_t pairSerial, int eye, bool active);
// Data only. UnrealSDK consumes on local PlayerTick; input/Present threads
// never create actors, invoke UE3 or spend ammunition.
bool ManualGrenadeBackendReady(uint64_t controller, uint64_t pawn, uint64_t weapon);
bool IsManualGrenadePreviewHeld(uint64_t controller, uint64_t pawn, uint64_t weapon);
struct GrenadeBackendStatus {
    uint64_t controller = 0, pawn = 0, weapon = 0, updatedMs = 0;
    bool ready = false;
};
GrenadeBackendStatus ReadManualGrenadeBackendStatus();
uint64_t BeginManualGrenade();
void PublishManualGrenade(const GrenadeCommand& command);
void CancelManualGrenade();
GrenadeAck ManualGrenadeAcknowledgment(uint64_t token);
}
extern "C" {
__declspec(dllexport) int32_t __cdecl BL1VRGrenadeRead(bl1gotyvr::input::GrenadeCommand* output, uint32_t bytes);
__declspec(dllexport) int32_t __cdecl BL1VRGrenadeRenderPhase(bl1gotyvr::input::GrenadeRenderPhase* output, uint32_t bytes);
__declspec(dllexport) int32_t __cdecl BL1VRGrenadeHeartbeat(uint64_t controller, uint64_t pawn, uint64_t weapon, uint32_t ready);
__declspec(dllexport) int32_t __cdecl BL1VRGrenadeAck(uint64_t token, uint32_t result);
__declspec(dllexport) int32_t __cdecl BL1VRGrenadeGripGeometry(const bl1gotyvr::input::GrenadeGripGeometry* geometry, uint32_t bytes);
}
