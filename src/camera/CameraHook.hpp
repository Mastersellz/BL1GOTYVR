#pragma once
#include <cstdint>
#include <openxr/openxr.h>
#include "PauseMenuDiagnostics.hpp"

namespace bl1gotyvr { namespace camera {

struct UE3Globals;

struct CompletedNativeMultiviewFrame {
    uint64_t generation = 0;
    uint64_t pairSerial = 0;
    int eye = -1;
    XrView renderedViews[2] = {};
};

void StartScanner();
bool InstallViewportDrawHook(uintptr_t target);
bool IsCameraFound();
bool CanApplyVrTurn();
bool IsVrTurnBlocked();
// Positive reflected world pause OR fresh, identity-bound SDK pause-movie state.
// Unavailable metadata/reads alone are never pause.
bool IsGamePaused();

namespace detail {
template <typename ReadPointer>
GamePauseObservation ReadGamePauseObservation(bool found, uintptr_t controller, int worldInfoOffset,
                                               int pauserOffset, ReadPointer readPointer) {
    GamePauseObservation result;
    result.found = found;
    result.controller = controller;
    result.worldInfoOffset = worldInfoOffset;
    result.pauserOffset = pauserOffset;
    if (!found || controller < 0x10000 || worldInfoOffset < 0x58 ||
        pauserOffset < 0x58 || controller > UINTPTR_MAX - uintptr_t(worldInfoOffset))
        return result;
    result.worldRead = readPointer(controller + uintptr_t(worldInfoOffset), result.world);
    if (result.worldRead && result.world >= 0x10000 && result.world <= UINTPTR_MAX - uintptr_t(pauserOffset))
        result.pauserRead = readPointer(result.world + uintptr_t(pauserOffset), result.pauser);
    return result;
}
template <typename ReadPointer>
bool ReadGamePaused(bool found, uintptr_t controller, int worldInfoOffset,
                     int pauserOffset, ReadPointer readPointer) {
    return ReadGamePauseObservation(found, controller, worldInfoOffset, pauserOffset, readPointer).IsPaused();
}
} // namespace detail
bool IsVehicleCameraActive();
bool IsDownedFirstPersonActive();
bool PrepareMotionPairPostAnimation(); // Validated arms hook, viewport/game thread only.
bool IsTransientFirstPersonActionActive();
bool GetRelativeHeadYaw(float& yawRadians);
bool IsNativeMultiviewActive();
bool ConsumeCompletedNativeMultiviewFrame(CompletedNativeMultiviewFrame& frame);
bool ConsumeRenderPoseAcknowledgement(uint64_t pairSerial, int eye);
bool GetPrincipalRenderExtent(uint32_t& width, uint32_t& height);
void DiscardCompletedNativeMultiviewFrame();
void SuspendNativeMultiview();
float* GetCameraLocation();   // float[3]
bool GetPoseReference(float position[3], float rotation[4]);
void SuppressRecoilTick(bool firing);
int32_t* GetCameraRotation(); // int[3] in Unis
UE3Globals GetUE3GlobalsSnapshot();
void RequestRecenter();  // Request camera recenter (integer yaw system)
void RequestVisibilityInventoryRefresh();
void RequestPlayerIdentityRefresh();

}} // namespace bl1gotyvr::camera
