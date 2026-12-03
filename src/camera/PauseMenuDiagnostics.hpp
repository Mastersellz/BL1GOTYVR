#pragma once
#include <cstdint>

namespace bl1gotyvr::camera {
struct GamePauseObservation {
    bool found = false, worldRead = false, pauserRead = false;
    uintptr_t controller = 0, world = 0, pauser = 0;
    int worldInfoOffset = -1, pauserOffset = -1;
    bool sdkMenu = false, sdkFresh = false;
    uint64_t sdkUpdatedMs = 0;
    bool WorldPaused() const { return pauserRead && pauser >= 0x10000; }
    bool IsPaused() const { return WorldPaused() || (sdkFresh && sdkMenu); }
};

namespace detail {
// Logging policy only. It must never select a camera, submit a frame or hold pause.
struct PauseMenuTraceWindow {
    uint64_t start = 0, last = 0;
    uint32_t count = 0;
    bool armed = false;
    bool Active(uint64_t now) const { return armed && now >= start && now - start <= 2000; }
    bool Sample(uint64_t now, bool trigger, bool event) {
        if (trigger) { start = last = now; count = 0; armed = true; }
        if (!Active(now) || count >= 64) return false;
        if (count < 6 || event || (now >= last && now - last >= 100)) {
            ++count;
            last = now;
            return true;
        }
        return false;
    }
};
}

struct PauseMenuTraceContext {
    const char* route = "unknown";
    int ticket = -1, eye = -1, submitted = -1; // -1 = not attempted/not consumed.
    uint64_t pair = 0, frame = 0;
    bool theater = false;
    uint32_t recovery = 0, missing = 0;
};
// Passive observer: reads ESC/cached B and records bounded Draw/Present samples.
// No key interception, extra action sync, engine calls or render-state changes.
void TracePauseMenuRender(bool present, const GamePauseObservation& observation,
                          const PauseMenuTraceContext& context);
GamePauseObservation GetGamePauseObservation();
}
