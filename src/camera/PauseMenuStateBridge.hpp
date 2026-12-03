#pragma once
#include <Windows.h>
#include <cstdint>

namespace bl1gotyvr::camera {
struct SdkPauseMenuStatus {
    uint64_t updatedMs = 0;
    bool fresh = false, active = false;
};
constexpr bool SdkPauseMenuHeartbeatMatches(uint64_t controller, uint64_t pawn,
        uint64_t observedController, uint64_t observedPawn, uint64_t now, uint64_t stamp) {
    return controller >= 0x10000 && pawn >= 0x10000 && controller == observedController &&
        pawn == observedPawn && stamp && now >= stamp && now - stamp <= 1000;
}
// Data only. The official SDK queries the actual pause movie on the game thread.
// Render/input threads never invoke a UE function through this bridge.
SdkPauseMenuStatus ReadSdkPauseMenuStatus(uint64_t controller, uint64_t pawn);
}
extern "C" __declspec(dllexport) int32_t __cdecl BL1VRPauseMenuHeartbeat(
    uint64_t controller, uint64_t pawn, uint32_t active);
