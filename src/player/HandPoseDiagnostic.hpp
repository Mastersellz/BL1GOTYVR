#pragma once

#include "PoseFrame.hpp"
#include <algorithm>
#include <cstdint>

namespace bl1gotyvr::player {

// CPU memory observation only. No pose correction or renderer/GPU assertions.
inline float HandBasisErrorDegrees(const float a[16], const float aFrame[16],
                                  const float b[16], const float bFrame[16]) {
    float worst = 1.0f;
    for (int axis = 0; axis < 3; ++axis) {
        auto direction = [axis](const float* m, const float* frame) {
            const Vec3 v{m[axis*4], m[axis*4+1], m[axis*4+2]};
            return Vec3{v.x*frame[0] + v.y*frame[4] + v.z*frame[8],
                        v.x*frame[1] + v.y*frame[5] + v.z*frame[9],
                        v.x*frame[2] + v.y*frame[6] + v.z*frame[10]}.normalized();
        };
        const Vec3 x = direction(a, aFrame), y = direction(b, bFrame);
        worst = (std::min)(worst, x.x*y.x + x.y*y.y + x.z*y.z);
    }
    return std::acos(std::clamp(worst, -1.0f, 1.0f)) * 57.2957795f;
}

struct HandTraceBudget {
    uint64_t pair = 0;
    uintptr_t component = 0;
    Vec3 previousPosition;
    Quat previousRotation;
    bool selected = false;
    unsigned movingPairs = 0;

    bool Observe(uintptr_t currentComponent, uint64_t currentPair,
                 const Vec3& position, const Quat& rotation) {
        if (currentComponent == component && currentPair == pair) return selected;
        const float dot = previousRotation.x*rotation.x + previousRotation.y*rotation.y +
            previousRotation.z*rotation.z + previousRotation.w*rotation.w;
        // Ignore quaternion sign flips and small tracking noise when selecting
        // the detailed burst. Periodic rows still cover slow/idle motion.
        const bool moving = component == currentComponent && pair != 0 &&
            ((position - previousPosition).lengthSq() > 0.25f || std::fabs(dot) < 0.9999619f);
        selected = currentPair <= 3 || currentPair % 300 == 0;
        if (moving && movingPairs < 48) { ++movingPairs; selected = true; }
        component = currentComponent;
        pair = currentPair;
        previousPosition = position;
        previousRotation = rotation;
        return selected;
    }
};

} // namespace bl1gotyvr::player
