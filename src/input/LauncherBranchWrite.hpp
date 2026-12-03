#pragma once

#include "LauncherMagazineBranch.hpp"
#include <cstddef>
#include <limits>

namespace bl1gotyvr::input {

// Caller-proven live binding, not a self-authorizing permission token. The
// runtime reader must validate roles/rig/control/part/freshness and
// serialize callbacks at the post-animation write point before using this API.
struct LauncherBranchWriteGate {
    LauncherBranchIdentity target;
    LauncherBranchIdentity reference;
    uintptr_t targetLocalData=0, referenceLocalData=0;
    uintptr_t animationTree=0, scaleControl=0;
    uint64_t poseEpoch=0;
    bool operator==(const LauncherBranchWriteGate&) const = default;
    bool Valid() const {
        if (!target.Valid() || !reference.Valid() || !poseEpoch ||
                animationTree<0x10000 || scaleControl<0x10000 ||
                target.pose.weapon!=reference.pose.weapon || target.pose.mesh!=reference.pose.mesh ||
                target.magazinePart!=reference.magazinePart ||
                target.selectionGeneration!=reference.selectionGeneration ||
                target.pose.component==reference.pose.component ||
                targetLocalData<0x10000 || referenceLocalData<0x10000 ||
                target.pose.poseData>(std::numeric_limits<uintptr_t>::max)()-6*64) return false;
        const uintptr_t arrays[]={target.pose.poseData,reference.pose.poseData,targetLocalData,referenceLocalData};
        for (int i=0;i<4;++i) for (int j=i+1;j<4;++j) if (arrays[i]==arrays[j]) return false;
        return true;
    }
};

struct LauncherBranchPair { float frames[2][16]={}; };
static_assert(sizeof(LauncherBranchPair)==128);
struct LauncherBranchWriteResult { bool ok=false; size_t bytes=0; };
enum class LauncherBranchWriteStatus {
    Invalid, OwnershipChanged, SnapshotChanged, ReadFailed, UnchangedAfterFailure,
    RolledBack, FailureNotRestored, Committed
};
enum class LauncherBranchWritePurpose { PhysicalPiece, NativeHiddenRestore };
struct LauncherBranchWriteReceipt {
    LauncherBranchWriteGate gate;
    LauncherBranchWriteStatus status=LauncherBranchWriteStatus::Invalid;
    bool CommittedFor(const LauncherBranchWriteGate& current) const {
        return status==LauncherBranchWriteStatus::Committed && current.Valid() && gate==current;
    }
};

inline bool FiniteLauncherResidentPair(const LauncherBranchPair& pair) {
    // The rollback snapshot may be the legitimate native hidden (zero-scale)
    // pair. It is never promoted to an available/desired physical magazine.
    for (const auto& frame:pair.frames) {
        for (float v:frame) if (!std::isfinite(v)) return false;
        if (std::fabs(frame[3])>.0001f || std::fabs(frame[7])>.0001f ||
                std::fabs(frame[11])>.0001f || std::fabs(frame[15]-1.f)>.0001f) return false;
    }
    return true;
}

// Data-only I/O adapter; the runtime supplies validated self-process callbacks.
// Callbacks: readGate(out)->bool; readPair(targetAddress,out)->bool;
// writePair(targetAddress,pair)->{ok,bytes}. A write callback always receives
// ONE complete 128-byte range covering only adjacent b_mag(4)/b_handle(5).
// No engine atomicity is implied by one native write operation or readback.
template<class ReadGate,class ReadPair,class WritePair>
LauncherBranchWriteReceipt WriteLauncherBranchPair(const LauncherBranchWriteGate& expected,
        const LauncherBranchPlan& plan, ReadGate&& readGate, ReadPair&& readPair, WritePair&& writePair,
        LauncherBranchWritePurpose purpose=LauncherBranchWritePurpose::PhysicalPiece) {
    LauncherBranchWriteReceipt receipt{expected};
    if (!expected.Valid() || !plan.valid || !(plan.identity==expected.target)) return receipt;
    if (purpose==LauncherBranchWritePurpose::PhysicalPiece) {
        if (!UsableLauncherBranchFrame(plan.componentFrames[0]) ||
                !UsableLauncherBranchFrame(plan.componentFrames[1])) return receipt;
    } else {
        // Explicit native-control restoration only, never an available piece.
        // Both bases must actually be collapsed and share the parent's origin.
        LauncherBranchPair hidden;std::memcpy(hidden.frames,plan.componentFrames,sizeof(hidden));
        if (!FiniteLauncherResidentPair(hidden)) return receipt;
        for (const auto& frame:hidden.frames) for (int row=0;row<3;++row)
            for (int column=0;column<3;++column) if (frame[row*4+column]!=0) return receipt;
        for(int axis=12;axis<15;++axis) if (hidden.frames[0][axis]!=hidden.frames[1][axis]) return receipt;
    }
    const uintptr_t address=expected.target.pose.poseData+4*64;
    auto owns=[&]() {
        LauncherBranchWriteGate current;
        return readGate(current) && current.Valid() && current==expected;
    };
    auto fail=[&](LauncherBranchWriteStatus status) { receipt.status=status; return receipt; };
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    LauncherBranchPair before,check,desired;
    std::memcpy(desired.frames,plan.componentFrames,sizeof(desired));
    if (!readPair(address,before) || !FiniteLauncherResidentPair(before))
        return fail(LauncherBranchWriteStatus::ReadFailed);
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    if (!readPair(address,check)) return fail(LauncherBranchWriteStatus::ReadFailed);
    if (std::memcmp(&before,&check,sizeof(before))!=0)
        return fail(LauncherBranchWriteStatus::SnapshotChanged);
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    const auto written=writePair(address,desired);
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    LauncherBranchPair actual;
    if (!readPair(address,actual)) return fail(LauncherBranchWriteStatus::FailureNotRestored);
    if (written.ok && written.bytes==sizeof(desired) &&
            std::memcmp(&actual,&desired,sizeof(actual))==0) {
        if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
        return fail(LauncherBranchWriteStatus::Committed);
    }
    if (std::memcmp(&actual,&before,sizeof(actual))==0)
        return fail(LauncherBranchWriteStatus::UnchangedAfterFailure);
    // Roll back only an exactly attributable reported prefix of OUR write.
    // Never overwrite an unfamiliar/new animation update or a new owner.
    if (written.bytes>sizeof(desired)) return fail(LauncherBranchWriteStatus::FailureNotRestored);
    LauncherBranchPair attributable=before;
    std::memcpy(&attributable,&desired,written.bytes);
    if (std::memcmp(&actual,&attributable,sizeof(actual))!=0)
        return fail(LauncherBranchWriteStatus::FailureNotRestored);
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    if (!readPair(address,check) || std::memcmp(&check,&actual,sizeof(actual))!=0)
        return fail(LauncherBranchWriteStatus::FailureNotRestored);
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    const auto restored=writePair(address,before);
    if (!owns()) return fail(LauncherBranchWriteStatus::OwnershipChanged);
    if (restored.ok && restored.bytes==sizeof(before) && readPair(address,check) &&
            std::memcmp(&check,&before,sizeof(before))==0 && owns())
        return fail(LauncherBranchWriteStatus::RolledBack);
    return fail(LauncherBranchWriteStatus::FailureNotRestored);
}

} // namespace bl1gotyvr::input
