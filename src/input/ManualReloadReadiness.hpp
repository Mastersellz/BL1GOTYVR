#pragma once
#include "MagazinePose.hpp"

namespace bl1gotyvr::input {
enum class ReloadPoseStatus { Unavailable, InvalidBone, OwnershipLost, Ready, OwnedSequence };
struct ManualReloadReadiness {
    MagazinePoseKey key;
    uint64_t observedMs=0, poseMs=0;
    ReloadPoseStatus status=ReloadPoseStatus::Unavailable;
};
inline bool UsableReloadPieceMatrix(const float matrix[16]) {
    if(!UsableMagazineMatrix(matrix)) return false;
    if(std::fabs(matrix[3])>.001f || std::fabs(matrix[7])>.001f || std::fabs(matrix[11])>.001f) return false;
    player::Vec3 inverseOrigin;
    return player::InversePosePoint(matrix,{matrix[12],matrix[13],matrix[14]},inverseOrigin);
}
inline bool ReloadPoseFresh(const ManualReloadReadiness& state,uint64_t now) {
    return state.key.Valid() && state.observedMs && state.poseMs &&
        now>=state.observedMs && now-state.observedMs<=500 &&
        now>=state.poseMs && now-state.poseMs<=500 &&
        (state.status==ReloadPoseStatus::Ready || state.status==ReloadPoseStatus::OwnedSequence);
}
inline ManualReloadReadiness ObserveReloadPose(const ManualReloadReadiness& previous,
    const MagazinePoseKey& key,bool readOk,bool boneUsable,bool ownsSequence,
    uint64_t poseMs,uint64_t now) {
    ManualReloadReadiness result{key,now,poseMs,ReloadPoseStatus::Unavailable};
    if(!readOk || !key.Valid() || !poseMs || !now || now<poseMs || now-poseMs>500) return result;
    if(ownsSequence) {
        // A dropped/carried magazine may be intentionally hidden by the
        // existing override. Retain ONLY the same previously proven piece;
        // never promote an unknown/invalid piece through a non-idle phase.
        result.status=ReloadPoseFresh(previous,now) && previous.key==key
            ? ReloadPoseStatus::OwnedSequence : ReloadPoseStatus::OwnershipLost;
    } else {
        result.status=boneUsable ? ReloadPoseStatus::Ready : ReloadPoseStatus::InvalidBone;
    }
    return result;
}
inline bool ManualReloadPoseAvailable(const ManualReloadReadiness& state,
    uintptr_t weapon,uintptr_t mesh,int bone,int count,uint64_t now) {
    return ReloadPoseFresh(state,now) && state.key.weapon==weapon &&
        state.key.mesh==mesh && state.key.bone==bone && state.key.count==count;
}
inline const char* ReloadPoseStatusName(ReloadPoseStatus status) {
    switch(status) {
    case ReloadPoseStatus::InvalidBone: return "invalid-bone-matrix";
    case ReloadPoseStatus::OwnershipLost: return "sequence-piece-changed-or-expired";
    case ReloadPoseStatus::Ready: return "ready";
    case ReloadPoseStatus::OwnedSequence: return "owned-sequence";
    default: return "pose-unavailable-or-stale";
    }
}
} // namespace bl1gotyvr::input
