#pragma once

#include "LauncherMagazineBranch.hpp"
#include <cstddef>

namespace bl1gotyvr::input {

// Live reflection established Engine.AnimNode.BoneAtom: Rotation +0, Translation
// +16, Scale +28, inner-array ElementSize 32. Data-only math; live role/control
// proof and transactional pair I/O remain the runtime caller's responsibility.
struct LauncherBoneAtom {
    float rotation[4] = {};
    float position[3] = {};
    float scale = 0;
};
static_assert(sizeof(LauncherBoneAtom) == 32 && offsetof(LauncherBoneAtom, scale) == 28);

struct LauncherNativeBranchView {
    LauncherBranchIdentity identity;
    uintptr_t localData = 0;
    LauncherBoneAtom atoms[6] = {};
    float componentFrames[6][16] = {};
};

enum class LauncherReferencePosePolicy {
    MatchingLocalGeometry,
    // Runtime reader has proven the local first-person mag_scale control at
    // zero scale/full strength and same-asset, same-part reference roles. A
    // completed vanilla animation may leave the hidden branch off-screen;
    // use the real reference branch, not that hidden animation's translation.
    ValidatedHiddenControlCanonical
};

inline bool LauncherAtomMatrix(const LauncherBoneAtom& atom, float (&out)[16]) {
    for (float v : atom.rotation) if (!std::isfinite(v)) return false;
    for (float v : atom.position) if (!std::isfinite(v) || std::fabs(v)>100000.f) return false;
    if (!std::isfinite(atom.scale) || atom.scale<0 || atom.scale>100.f) return false;
    const auto& q=atom.rotation;
    const float norm=q[0]*q[0]+q[1]*q[1]+q[2]*q[2]+q[3]*q[3];
    if (std::fabs(norm-1.f)>.0001f) return false;
    const float x=q[0],y=q[1],z=q[2],w=q[3],s=atom.scale;
    const float frame[16] = {
        (1-2*(y*y+z*z))*s, 2*(x*y+z*w)*s, 2*(x*z-y*w)*s, 0,
        2*(x*y-z*w)*s, (1-2*(x*x+z*z))*s, 2*(y*z+x*w)*s, 0,
        2*(x*z+y*w)*s, 2*(y*z-x*w)*s, (1-2*(x*x+y*y))*s, 0,
        atom.position[0],atom.position[1],atom.position[2],1};
    std::memcpy(out,frame,sizeof(frame));
    return true;
}

inline bool LauncherNativeFrameMatches(const float (&actual)[16], const float (&expected)[16]) {
    for (int i=0;i<16;++i) {
        const float tolerance=i>=12 && i<15 ? .001f : .0001f;
        if (!std::isfinite(actual[i]) || !std::isfinite(expected[i]) ||
                std::fabs(actual[i]-expected[i])>tolerance) return false;
    }
    return true;
}

inline bool LauncherLocalBranchGeometryMatches(const LauncherBoneAtom& a, const LauncherBoneAtom& b) {
    // q and -q encode the same rotation. This compares geometry, NOT scale:
    // scale zero on the hidden first-person mag is precisely the observed case.
    float dot=0;
    for (int i=0;i<4;++i) dot+=a.rotation[i]*b.rotation[i];
    const float sign=dot<0 ? -1.f : 1.f;
    for (int i=0;i<4;++i)
        if (std::fabs(a.rotation[i]-sign*b.rotation[i])>.0001f) return false;
    for (int i=0;i<3;++i)
        if (std::fabs(a.position[i]-b.position[i])>.001f) return false;
    return true;
}

inline bool LauncherReferenceHasOriginalSeatGeometry(const LauncherNativeBranchView& reference) {
    // Generated from original RefSkeleton entries 4/5, identical in gestalt and
    // mag1-mag5: package SHA256 514d7ee0958d60562e412889e15a2f1610abd99ac831149bf2d66750d3e160aa.
    // This pins quaternion/translation ONLY. The serialized record has no
    // measured scale: scales must still come from the proven native reference.
    const LauncherBoneAtom bind[] = {
        {{-1.62920685e-7f,-4.37113954e-8f,4.37113812e-8f,1.f},
            {6.68911707e-6f,-13.2012482f,29.0887833f},0},
        {{-4.37113954e-8f,-4.37113883e-8f,4.37113847e-8f,1.f},
            {-3.97681999f,9.53674316e-7f,-3.03267479f},0}};
    return LauncherLocalBranchGeometryMatches(reference.atoms[4],bind[0]) &&
        LauncherLocalBranchGeometryMatches(reference.atoms[5],bind[1]);
}

// Recover a CANDIDATE physical branch from a usable native reference belonging
// to the SAME local weapon, selected part and skeletal asset. Source and target
// component/palette/local arrays must be distinct. Source scale is measured,
// never replaced by unit scale and never copied from body/barrel/door geometry.
//
// Caller must independently prove first/third-person roles by live reflection,
// rig schema, scale-control identity, freshness and native synchronization. This
// pure planner cannot authorize capture availability or a target write.
inline bool PlanLauncherBranchFromNativeReference(const LauncherNativeBranchView& target,
        const LauncherNativeBranchView& reference, const LauncherBranchBone (&schema)[6],
        LauncherBranchPlan& out,
        LauncherReferencePosePolicy policy=LauncherReferencePosePolicy::MatchingLocalGeometry) {
    out={};
    const auto& a=target.identity;
    const auto& b=reference.identity;
    if (!a.Valid() || !b.Valid() || !LauncherBranchSchemaMatches(schema) ||
            a.pose.weapon!=b.pose.weapon || a.pose.mesh!=b.pose.mesh ||
            a.magazinePart!=b.magazinePart || a.selectionGeneration!=b.selectionGeneration ||
            a.pose.component==b.pose.component || a.pose.poseData==b.pose.poseData ||
            target.localData<0x10000 || reference.localData<0x10000 ||
            target.localData==reference.localData || target.localData==a.pose.poseData ||
            target.localData==b.pose.poseData || reference.localData==a.pose.poseData ||
            reference.localData==b.pose.poseData ||
            !UsableLauncherBranchFrame(target.componentFrames[0]) ||
            !UsableLauncherBranchFrame(reference.componentFrames[0]) ||
            !UsableLauncherBranchFrame(reference.componentFrames[4]) ||
            !UsableLauncherBranchFrame(reference.componentFrames[5])) return false;
    if (target.atoms[4].scale!=0 || !(reference.atoms[4].scale>0) ||
            !(reference.atoms[5].scale>0) ||
            std::fabs(target.atoms[5].scale-reference.atoms[5].scale)>.000001f) return false;
    float local[2][6][16] = {};
    for (int which=0;which<2;++which) {
        const auto& view=which==0 ? target : reference;
        for (int bone : {0,4,5})
            if (!LauncherAtomMatrix(view.atoms[bone],local[which][bone])) return false;
        // Corroborate the actual quaternion/scale convention against resident
        // component matrices before deriving a valid branch from another one.
        if (!LauncherNativeFrameMatches(view.componentFrames[0],local[which][0])) return false;
        float mag[16],handle[16];
        MultiplyLauncherBranchFrames(local[which][4],view.componentFrames[0],mag);
        MultiplyLauncherBranchFrames(local[which][5],mag,handle);
        if (!LauncherNativeFrameMatches(view.componentFrames[4],mag) ||
                !LauncherNativeFrameMatches(view.componentFrames[5],handle)) return false;
    }
    if (policy==LauncherReferencePosePolicy::MatchingLocalGeometry &&
            (!LauncherLocalBranchGeometryMatches(target.atoms[4],reference.atoms[4]) ||
             !LauncherLocalBranchGeometryMatches(target.atoms[5],reference.atoms[5]))) return false;
    LauncherBranchPlan plan;
    plan.identity=a;
    for (int i=0;i<2;++i) {
        float relativeToBody[16] = {};
        if (!MagazineWorldToComponent(reference.componentFrames[0],reference.componentFrames[4+i],relativeToBody))
            return false;
        MultiplyLauncherBranchFrames(relativeToBody,target.componentFrames[0],plan.componentFrames[i]);
        if (!UsableLauncherBranchFrame(plan.componentFrames[i])) return false;
    }
    plan.valid=true;
    out=plan;
    return true;
}

} // namespace bl1gotyvr::input
