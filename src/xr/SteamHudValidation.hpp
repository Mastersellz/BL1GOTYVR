#pragma once
#include <cmath>

namespace bl1gotyvr::xr {

// The sparse 16-pixel probe can miss the HUD completely. Once SteamVR's
// pre-HUD capture has been established, an otherwise healthy near-identical
// world/final sample is not evidence that the world disappeared. This is not
// permission to establish trust, retain black captures, or change VDXR policy.
inline bool RetainSteamHudSnapshot(bool steamRuntime, bool previouslyValidated,
                                   float worldAverage, float finalAverage,
                                   float differenceAverage, unsigned changedSamples) {
    if (!steamRuntime || !previouslyValidated || changedSamples != 0) return false;
    return std::isfinite(worldAverage) && std::isfinite(finalAverage) &&
        std::isfinite(differenceAverage) &&
        worldAverage >= 0.015f && worldAverage <= 1.0f &&
        finalAverage >= 0.015f && finalAverage <= 1.0f &&
        differenceAverage >= 0.0f && differenceAverage <= 0.08f;
}

} // namespace bl1gotyvr::xr
