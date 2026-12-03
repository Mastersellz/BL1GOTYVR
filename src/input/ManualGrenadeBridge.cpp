#include "ManualGrenadeBridge.hpp"
#include <cmath>

namespace bl1gotyvr::input {
namespace {
SRWLOCK lock = SRWLOCK_INIT;
GrenadeCommand command;
GrenadeRenderPhase renderPhase;
GrenadeGripGeometry gripGeometry;
uint64_t sequence = 0, backendController = 0, backendPawn = 0, backendWeapon = 0, heartbeatAt = 0;
uint64_t ackToken = 0;
GrenadeAck acknowledgment = GrenadeAck::None;
bool ready = false;
}
void SetManualGrenadeRenderPhase(uint64_t pairSerial, int eye, bool active) {
    AcquireSRWLockExclusive(&lock);
    renderPhase = {};
    if (active && pairSerial && (eye == 0 || eye == 1)) {
        renderPhase.pairSerial = pairSerial;
        renderPhase.eye = static_cast<uint32_t>(eye);
        renderPhase.active = 1;
    }
    renderPhase.updatedMs = GetTickCount64();
    ReleaseSRWLockExclusive(&lock);
}
bool ManualGrenadeBackendReady(uint64_t controller, uint64_t pawn, uint64_t weapon) {
    const uint64_t now = GetTickCount64();
    AcquireSRWLockShared(&lock);
    const bool available = ready && pawn >= 0x10000 && controller >= 0x10000 &&
        controller == backendController && pawn == backendPawn && weapon == backendWeapon &&
        heartbeatAt && now >= heartbeatAt && now - heartbeatAt <= 500;
    ReleaseSRWLockShared(&lock);
    return available;
}
GrenadeBackendStatus ReadManualGrenadeBackendStatus() {
    AcquireSRWLockShared(&lock);
    const GrenadeBackendStatus result{backendController, backendPawn, backendWeapon, heartbeatAt, ready};
    ReleaseSRWLockShared(&lock);
    return result;
}
bool IsManualGrenadePreviewHeld(uint64_t controller, uint64_t pawn, uint64_t weapon) {
    const uint64_t now = GetTickCount64();
    AcquireSRWLockShared(&lock);
    const bool held = ready && controller >= 0x10000 && pawn >= 0x10000 &&
        controller == backendController && pawn == backendPawn && weapon == backendWeapon &&
        command.controller == controller && command.pawn == pawn && command.weapon == weapon &&
        command.mode == static_cast<uint32_t>(GrenadeCommandMode::Held) &&
        command.token != 0 && command.token == sequence && ackToken == command.token &&
        acknowledgment == GrenadeAck::PreviewReady &&
        heartbeatAt && now >= heartbeatAt && now - heartbeatAt <= 500 &&
        command.updatedMs && now >= command.updatedMs && now - command.updatedMs <= 750;
    ReleaseSRWLockShared(&lock);
    return held;
}
bool ReadHeldGrenadeGripGeometry(uint64_t controller, uint64_t pawn, uint64_t weapon,
                                GrenadeGripGeometry& geometry) {
    const uint64_t now = GetTickCount64();
    AcquireSRWLockShared(&lock);
    const bool valid = ready && controller >= 0x10000 && pawn >= 0x10000 &&
        controller == backendController && pawn == backendPawn && weapon == backendWeapon &&
        command.controller == controller && command.pawn == pawn && command.weapon == weapon &&
        command.mode == static_cast<uint32_t>(GrenadeCommandMode::Held) &&
        command.token && command.token == sequence && ackToken == command.token &&
        acknowledgment == GrenadeAck::PreviewReady &&
        heartbeatAt && now >= heartbeatAt && now-heartbeatAt <= 500 &&
        command.updatedMs && now >= command.updatedMs && now-command.updatedMs <= 750 &&
        (gripGeometry.valid == 1 || gripGeometry.valid == 2) && gripGeometry.token == command.token &&
        gripGeometry.controller == controller && gripGeometry.pawn == pawn && gripGeometry.weapon == weapon &&
        gripGeometry.updatedMs && now >= gripGeometry.updatedMs && now-gripGeometry.updatedMs <= 500;
    geometry = valid ? gripGeometry : GrenadeGripGeometry{};
    ReleaseSRWLockShared(&lock);
    return valid;
}
uint64_t BeginManualGrenade() {
    AcquireSRWLockExclusive(&lock);
    const uint64_t token = ++sequence;
    acknowledgment = GrenadeAck::None;
    gripGeometry = {};
    ackToken = token;
    ReleaseSRWLockExclusive(&lock);
    return token;
}
void PublishManualGrenade(const GrenadeCommand& value) {
    if (value.abi != 1 || value.bytes != sizeof(value) || !value.token || value.mode > 2 ||
        value.controller < 0x10000 || value.pawn < 0x10000) return;
    for (unsigned axis = 0; axis < 3; ++axis)
        if (!std::isfinite(value.position[axis]) || !std::isfinite(value.velocity[axis]) ||
            std::fabs(value.position[axis]) > 10000000.f || std::fabs(value.velocity[axis]) > 10000.f) return;
    AcquireSRWLockExclusive(&lock);
    if (value.token == sequence) {
        command = value;
        command.updatedMs = GetTickCount64();
    }
    ReleaseSRWLockExclusive(&lock);
}
void CancelManualGrenade() {
    AcquireSRWLockExclusive(&lock);
    command.mode = static_cast<uint32_t>(GrenadeCommandMode::Cancel);
    gripGeometry = {};
    command.updatedMs = GetTickCount64();
    ReleaseSRWLockExclusive(&lock);
}
GrenadeAck ManualGrenadeAcknowledgment(uint64_t token) {
    AcquireSRWLockShared(&lock);
    const auto result = ackToken == token ? acknowledgment : GrenadeAck::None;
    ReleaseSRWLockShared(&lock);
    return result;
}
}
extern "C" int32_t __cdecl BL1VRGrenadeRead(bl1gotyvr::input::GrenadeCommand* output, uint32_t bytes) {
    using namespace bl1gotyvr::input;
    if (!output || bytes != sizeof(*output)) return 0;
    AcquireSRWLockShared(&lock);
    *output = command;
    ReleaseSRWLockShared(&lock);
    const auto now = GetTickCount64();
    if (output->mode && (!output->updatedMs || now < output->updatedMs || now - output->updatedMs > 750))
        output->mode = static_cast<uint32_t>(GrenadeCommandMode::Cancel);
    return 1;
}
extern "C" int32_t __cdecl BL1VRGrenadeRenderPhase(bl1gotyvr::input::GrenadeRenderPhase* output, uint32_t bytes) {
    using namespace bl1gotyvr::input;
    if (!output || bytes != sizeof(*output)) return 0;
    AcquireSRWLockShared(&lock);
    *output = renderPhase;
    ReleaseSRWLockShared(&lock);
    return 1;
}
extern "C" int32_t __cdecl BL1VRGrenadeHeartbeat(uint64_t controller, uint64_t pawn, uint64_t weapon, uint32_t available) {
    using namespace bl1gotyvr::input;
    if (available > 1 || (available && (controller < 0x10000 || pawn < 0x10000))) return 0;
    AcquireSRWLockExclusive(&lock);
    if (!available || controller != backendController || pawn != backendPawn || weapon != backendWeapon)
        gripGeometry = {};
    backendController = controller;
    backendPawn = pawn;
    backendWeapon = weapon;
    heartbeatAt = GetTickCount64();
    ready = available != 0;
    ReleaseSRWLockExclusive(&lock);
    return 1;
}
extern "C" int32_t __cdecl BL1VRGrenadeAck(uint64_t token, uint32_t result) {
    using namespace bl1gotyvr::input;
    if (!token || result < 1 || result > 3) return 0;
    AcquireSRWLockExclusive(&lock);
    const bool matches = ackToken == token;
    if (matches) acknowledgment = static_cast<GrenadeAck>(result);
    ReleaseSRWLockExclusive(&lock);
    return matches ? 1 : 0;
}
extern "C" int32_t __cdecl BL1VRGrenadeGripGeometry(const bl1gotyvr::input::GrenadeGripGeometry* value, uint32_t bytes) {
    using namespace bl1gotyvr::input;
    if (!value || bytes != sizeof(*value) || value->abi != 2 || value->bytes != sizeof(*value) ||
        !value->token || value->valid > 2 || value->controller < 0x10000 || value->pawn < 0x10000) return 0;
    if (value->valid) for (float extent : value->halfExtents)
        if (!std::isfinite(extent) || extent < .05f || extent > 50.f) return 0;
    AcquireSRWLockExclusive(&lock);
    const bool matches = value->token == sequence && value->controller == command.controller &&
        value->pawn == command.pawn && value->weapon == command.weapon && value->token == command.token;
    if (matches) {
        gripGeometry = *value;
        gripGeometry.updatedMs = GetTickCount64();
    }
    ReleaseSRWLockExclusive(&lock);
    return matches ? 1 : 0;
}
