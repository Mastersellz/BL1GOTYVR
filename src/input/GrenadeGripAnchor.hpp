#pragma once
#include "../player/TwoBoneIK.hpp"
#include <cmath>
#include <cstdint>

namespace bl1gotyvr::input {
struct GrenadeGripAnchorKey {
    uint64_t controller=0,pawn=0,weapon=0,component=0,mesh=0,pose=0,token=0;
    bool operator==(const GrenadeGripAnchorKey&) const = default;
};
struct GrenadeGripAnchor {
    GrenadeGripAnchorKey key;
    player::Vec3 localOffset;
    float scale=0.f;
    uint64_t updatedMs=0;
    bool valid=false;
};
inline bool GripAnchorFinite(player::Vec3 p) {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z);
}
inline bool GripAnchorRotation(player::Quat q) {
    const float n=q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w;
    return std::isfinite(n) && std::fabs(n-1.f)<.001f;
}
inline bool GripAnchorKeyValid(const GrenadeGripAnchorKey& key) {
    return key.controller>=0x10000 && key.pawn>=0x10000 && key.component>=0x10000 &&
        key.mesh>=0x10000 && key.pose>=0x10000 && key.token;
}
inline bool CaptureGrenadeGripAnchor(const GrenadeGripAnchorKey& key,
    player::Vec3 solvedWorldOffset,player::Quat targetRotation,float scale,uint64_t now,
    GrenadeGripAnchor& output) {
    output={};
    if(!GripAnchorKeyValid(key) || !now || !std::isfinite(scale) || scale<=0 ||
       !GripAnchorFinite(solvedWorldOffset) || !GripAnchorRotation(targetRotation) ||
       !std::isfinite(solvedWorldOffset.length()) || solvedWorldOffset.length()>.28f*scale) return false;
    output.key=key; output.scale=scale; output.updatedMs=now;
    output.localOffset=player::RotateByQuat(targetRotation.conjugate(),solvedWorldOffset);
    output.valid=GripAnchorFinite(output.localOffset);
    return output.valid;
}
// A generation mismatch must not reinterpret an OLD WORLD-AXIS offset as a new
// one, nor silently discard a solved grip. Transport only its local geometry
// with the current frozen target rotation, for the same fresh held identity.
// This never uses a skeletal component's absolute world origin as the anchor.
inline bool TransportGrenadeGripAnchor(const GrenadeGripAnchor& anchor,
    const GrenadeGripAnchorKey& key,player::Quat currentTargetRotation,float currentScale,
    uint64_t now,player::Vec3& worldOffset) {
    if(!anchor.valid || !GripAnchorKeyValid(key) || !(anchor.key==key) ||
       !anchor.updatedMs || now<anchor.updatedMs || now-anchor.updatedMs>500 ||
       !std::isfinite(currentScale) || currentScale<=0 || currentScale!=anchor.scale ||
       !GripAnchorRotation(currentTargetRotation) || !GripAnchorFinite(anchor.localOffset)) return false;
    const auto result=player::RotateByQuat(currentTargetRotation,anchor.localOffset);
    if(!GripAnchorFinite(result) || !std::isfinite(result.length()) || result.length()>.28001f*currentScale) return false;
    worldOffset=result;
    return true;
}
} // namespace bl1gotyvr::input
