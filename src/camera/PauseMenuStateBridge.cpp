#include "PauseMenuStateBridge.hpp"

namespace {
SRWLOCK stateLock = SRWLOCK_INIT;
uint64_t ownerController = 0, ownerPawn = 0, updatedMs = 0;
bool menuActive = false;
}

namespace bl1gotyvr::camera {
SdkPauseMenuStatus ReadSdkPauseMenuStatus(uint64_t controller, uint64_t pawn) {
    AcquireSRWLockShared(&stateLock);
    const uint64_t now = GetTickCount64(); // Same locked snapshot as the heartbeat; never sample before a newer writer.
    const bool fresh = SdkPauseMenuHeartbeatMatches(controller, pawn,
        ownerController, ownerPawn, now, updatedMs);
    const SdkPauseMenuStatus result{updatedMs, fresh, fresh && menuActive};
    ReleaseSRWLockShared(&stateLock);
    return result;
}
}

extern "C" int32_t __cdecl BL1VRPauseMenuHeartbeat(uint64_t controller, uint64_t pawn, uint32_t active) {
    if (active > 1 || ((controller < 0x10000 || pawn < 0x10000) &&
        (controller != 0 || pawn != 0 || active != 0))) return 0;
    AcquireSRWLockExclusive(&stateLock);
    ownerController = controller;
    ownerPawn = pawn;
    menuActive = active != 0;
    updatedMs = GetTickCount64();
    ReleaseSRWLockExclusive(&stateLock);
    return 1;
}
