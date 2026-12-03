#pragma once
#include "../player/TrackingSpace.hpp"
#include <cmath>
#include <cstdint>

namespace bl1gotyvr::input {
// Measure only wrist-to-palm travel from one solved palette. Do NOT replace
// the known-visible model rotation, infer a palmar normal or move its owner.
inline bool BuildGrenadePalmTravel(const player::Vec3& wrist,
    const player::Vec3& indexBase, const player::Vec3& pinkyBase, float scale,
    player::Vec3& travel) {
    auto finite = [](const player::Vec3& v) {
        return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
    };
    if (!finite(wrist) || !finite(indexBase) || !finite(pinkyBase) ||
        !std::isfinite(scale) || scale <= 0) return false;
    const auto knuckles = (indexBase + pinkyBase) * .5f;
    const auto alongPalm = knuckles - wrist;
    const auto width = (indexBase - pinkyBase).length() / scale;
    const auto length = alongPalm.length() / scale;
    if (width < .02f || width > .14f || length < .02f || length > .18f) return false;
    travel = alongPalm * .65f;
    return finite(travel);
}

inline bool AdjustGrenadePositionAlongPalm(const player::Vec3& visibleCenter,
    const player::Vec3& targetWrist, const player::Vec3& palmTravel, float scale,
    player::Vec3& adjusted) {
    adjusted = visibleCenter; // On failure retain the user-confirmed visible position.
    auto finite = [](const player::Vec3& v) {
        return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
    };
    if (!finite(visibleCenter) || !finite(targetWrist) || !finite(palmTravel) ||
        !std::isfinite(scale) || scale <= 0) return false;
    const float length = palmTravel.length();
    if (length / scale < .013f || length / scale > .1171f) return false;
    const auto direction = palmTravel * (1.f / length);
    const auto oldOffset = visibleCenter - targetWrist;
    const float oldAlong = oldOffset.x*direction.x + oldOffset.y*direction.y + oldOffset.z*direction.z;
    const float distance = length - oldAlong;
    if (!std::isfinite(distance) || std::fabs(distance) > .12f * scale) return false;
    // Change ONLY the coordinate toward the knuckles; preserve the visible
    // offset in both perpendicular directions. Never add the failed 2.5 cm
    // normal offset or substitute an absolute skeletal-component world origin.
    const auto result = visibleCenter + direction * distance;
    if (!finite(result)) return false;
    adjusted = result;
    return true;
}

// Serialize the corrected center with the SAME frozen rotation as the visible
// baseline. The getter includes the baseline offset, so do not add it twice.
inline bool BuildGrenadeHandPose(const player::Vec3& palmCenter, player::Vec3 forward,
    player::Vec3 up, float scale, player::Vec3& center, int32_t rotation[3]) {
    auto finite = [](const player::Vec3& value) {
        return std::isfinite(value.x) && std::isfinite(value.y) && std::isfinite(value.z);
    };
    auto dot = [](const player::Vec3& a, const player::Vec3& b) { return a.x*b.x + a.y*b.y + a.z*b.z; };
    auto cross = [](const player::Vec3& a, const player::Vec3& b) {
        return player::Vec3{a.y*b.z-a.z*b.y, a.z*b.x-a.x*b.z, a.x*b.y-a.y*b.x};
    };
    if (!rotation || !finite(palmCenter) || !finite(forward) || !finite(up) ||
        !std::isfinite(scale) || scale <= 0 || forward.lengthSq() < .5f || up.lengthSq() < .5f) return false;
    forward = forward.normalized();
    auto right = cross(up, forward);
    if (right.lengthSq() < .1f) return false;
    right = right.normalized();
    up = cross(forward, right).normalized();
    const float yaw = std::atan2(forward.y, forward.x);
    const float pitch = std::atan2(forward.z, std::hypot(forward.x, forward.y));
    const player::Vec3 referenceRight{-std::sin(yaw), std::cos(yaw), 0};
    const auto referenceUp = cross(forward, referenceRight);
    const float roll = std::atan2(-dot(right, referenceUp), dot(right, referenceRight));
    constexpr double unis = 65536.0 / 6.2831853071795864769;
    rotation[0] = static_cast<int32_t>(std::lround(pitch * unis));
    rotation[1] = static_cast<int32_t>(std::lround(yaw * unis));
    rotation[2] = static_cast<int32_t>(std::lround(roll * unis));
    center = palmCenter;
    return finite(center);
}
}
