#include "LauncherMagazineRuntime.hpp"
#include <Windows.h>
#include <cstring>

namespace bl1gotyvr::input {
namespace {
constexpr LauncherBranchBone kSchema[]={{"b_body",0},{"b_barrel",0},{"b_door1",0},
    {"b_door2",0},{"b_mag",0},{"b_handle",4}};
bool NativeRead(uintptr_t address,void* out,size_t size) {
    SIZE_T bytes=0;
    return address>=0x10000 && ReadProcessMemory(GetCurrentProcess(),reinterpret_cast<const void*>(address),
        out,size,&bytes) && bytes==size;
}
}

bool LauncherMagazineRuntime::ReadMemory(uintptr_t address,void* out,size_t size) {
    if (m_io.Complete()) return m_io.read(m_io.state,address,out,size);
    return m_io.Empty() && NativeRead(address,out,size);
}
bool LauncherMagazineRuntime::ReadSnapshot(const LauncherPoseContext& c,LauncherRuntimeSnapshot& snapshot) {
    if (m_io.Complete()) return m_io.snapshot(m_io.state,c.local,c.key,c.nowMs,snapshot);
    return m_io.Empty() && m_reader.Read(c.local,c.key,c.nowMs,snapshot);
}
bool LauncherMagazineRuntime::Revalidate(const LauncherRuntimeSnapshot& snapshot,uint64_t now,LauncherBranchWriteGate& gate) {
    if (m_io.Complete()) return m_io.revalidate(m_io.state,snapshot,now,gate);
    return m_io.Empty() && m_reader.Revalidate(snapshot,now,gate);
}
uint64_t LauncherMagazineRuntime::Now() const {
    return m_io.Complete() ? m_io.clock(m_io.state) : GetTickCount64();
}
LauncherBranchWriteResult LauncherMagazineRuntime::WriteMemory(uintptr_t address,const LauncherBranchPair& pair) {
    if (m_io.Complete()) return m_io.write(m_io.state,address,pair);
    if (!m_io.Empty()) return {};
    SIZE_T bytes=0;
    const bool ok=WriteProcessMemory(GetCurrentProcess(),reinterpret_cast<void*>(address),&pair,sizeof(pair),&bytes)!=FALSE;
    return {ok,bytes};
}
namespace {
bool ContextValid(const LauncherPoseContext& c) {
    return c.local.weaponValid && c.local.weapon==c.key.weapon && c.key.Valid() &&
        c.key.bone==4 && c.key.count==6 && c.matrixOffset>0 && c.poseMs &&
        c.nowMs>=c.poseMs && c.nowMs-c.poseMs<=1000 && UsableReloadPieceMatrix(c.componentMatrix);
}
bool SameBinding(const LauncherBranchWriteGate& a,const LauncherBranchWriteGate& b) {
    auto copy=a;copy.poseEpoch=b.poseEpoch;
    return copy==b;
}
}

bool LauncherMagazineRuntime::ReceiptCurrent(const LauncherPoseContext& c) {
    if (!ContextValid(c) || !m_writtenMs || c.nowMs<m_writtenMs || c.nowMs-m_writtenMs>500 ||
            !(m_snapshot.gate.target.pose==c.key)) return false;
    LauncherBranchWriteGate current;
    return Revalidate(m_snapshot,c.nowMs,current) && m_receipt.CommittedFor(current);
}

bool LauncherMagazineRuntime::ReadPhysicalPose(const LauncherPoseContext& c,float (&bone)[16],
        LauncherBranchCapture& canonicalCapture) {
    std::lock_guard guard(m_lock);
    return ReadPhysicalPoseUnlocked(c,bone,canonicalCapture);
}
bool LauncherMagazineRuntime::ReadPhysicalPoseUnlocked(const LauncherPoseContext& c,float (&bone)[16],
        LauncherBranchCapture& canonicalCapture) {
    canonicalCapture={};
    if (!ReceiptCurrent(c)) return false;
    LauncherBranchPair actual;
    if (!ReadMemory(c.key.poseData+4*64,&actual,sizeof(actual)) ||
            std::memcmp(&actual,&m_written,sizeof(actual))!=0 || !ReceiptCurrent(c)) return false;
    std::memcpy(bone,actual.frames[0],sizeof(bone));
    canonicalCapture=m_canonical;
    return canonicalCapture.valid && UsableLauncherBranchFrame(bone);
}

bool LauncherMagazineRuntime::ReadContactPose(const LauncherPoseContext& c,float (&bone)[16],
        LauncherBranchCapture& canonicalCapture) {
    std::lock_guard guard(m_lock);
    if (m_mode!=0) return ReadPhysicalPoseUnlocked(c,bone,canonicalCapture);
    LauncherRuntimeSnapshot snapshot;LauncherBranchPlan seat;
    canonicalCapture={};
    if (!PrepareSeat(c,snapshot,seat,canonicalCapture)) return false;
    std::memcpy(bone,seat.componentFrames[0],sizeof(bone));
    return true; // No target write and no physical receipt are issued here.
}

bool LauncherMagazineRuntime::SeatedReceipt(const LauncherPoseContext& c) {
    std::lock_guard guard(m_lock);
    if (m_mode!=0 || !ReceiptCurrent(c)) return false;
    LauncherBranchPair actual;
    return ReadMemory(c.key.poseData+4*64,&actual,sizeof(actual)) &&
        std::memcmp(&actual,&m_written,sizeof(actual))==0 && ReceiptCurrent(c);
}

bool LauncherMagazineRuntime::PrepareSeat(const LauncherPoseContext& c,LauncherRuntimeSnapshot& snapshot,
        LauncherBranchPlan& seated,LauncherBranchCapture& canonical) {
    m_outcome="invalid-context";
    if (!ContextValid(c)) return false;
    m_outcome="native-binding-or-pose-unavailable";
    if (!ReadSnapshot(c,snapshot)) return false;
    auto native=snapshot.target;
    // An animation callback can change atoms/root without recomputing our pair.
    // Only an exact, owned resident write may be normalized for the planner.
    // Recompute its HIDDEN native pair from the CURRENT validated zero-scale
    // atoms, not a stale saved root or third-party override. This does not make
    // a usable branch: recovery still needs the measured reference geometry.
    if (m_knownWrite && SameBinding(snapshot.gate,m_snapshot.gate) &&
            std::memcmp(native.componentFrames+4,m_written.frames,sizeof(m_written))==0 &&
            native.atoms[4].scale==0) {
        float localMag[16],localHandle[16];
        if (!LauncherAtomMatrix(native.atoms[4],localMag) || !LauncherAtomMatrix(native.atoms[5],localHandle))
            return false;
        MultiplyLauncherBranchFrames(localMag,native.componentFrames[0],native.componentFrames[4]);
        MultiplyLauncherBranchFrames(localHandle,native.componentFrames[4],native.componentFrames[5]);
    }
    m_outcome="reference-not-original-rest-geometry";
    if (!LauncherReferenceHasOriginalSeatGeometry(snapshot.reference)) return false;
    m_outcome="native-branch-geometry-rejected";
    if (!PlanLauncherBranchFromNativeReference(native,snapshot.reference,kSchema,seated,
            LauncherReferencePosePolicy::ValidatedHiddenControlCanonical)) return false;
    m_outcome="reference-ready-no-idle-write";
    return CaptureLauncherBranch(seated.identity,kSchema,seated.componentFrames[0],seated.componentFrames[1],canonical);
}

bool LauncherMagazineRuntime::Paint(const LauncherPoseContext& c,const float* desiredMagazine,
        const LauncherBranchCapture* carriedCapture,int mode) {
    std::lock_guard guard(m_lock);
    // Stereo/post-animation callbacks can revisit the exact owned pair.
    if (m_mode==mode && (!carriedCapture || (carriedCapture->valid &&
            carriedCapture->identity==m_snapshot.gate.target)) &&
            ((!desiredMagazine && mode==0) || (desiredMagazine &&
              std::memcmp(desiredMagazine,m_written.frames[0],64)==0))) {
        LauncherBranchPair actual;
        if (ContextValid(c) && m_writtenMs &&
                ReadMemory(c.key.poseData+4*64,&actual,sizeof(actual)) &&
                std::memcmp(&actual,&m_written,sizeof(actual))==0 && ReceiptCurrent(c)) return true;
    }
    m_receipt.status=LauncherBranchWriteStatus::Invalid;
    m_writtenMs=0;
    LauncherRuntimeSnapshot snapshot;LauncherBranchPlan seated;LauncherBranchCapture canonical;
    if (!PrepareSeat(c,snapshot,seated,canonical)) return false;
    m_outcome="carried-identity-mismatch";
    if (carriedCapture && (!carriedCapture->valid || !(carriedCapture->identity==snapshot.gate.target))) return false;
    LauncherBranchPlan desired=seated;
    if (desiredMagazine) {
        m_outcome="carry-transform-rejected";
        if (!carriedCapture) return false;
        float root[16];std::memcpy(root,desiredMagazine,sizeof(root));
        if (!BuildLauncherBranchMove(*carriedCapture,snapshot.gate.target,root,desired)) return false;
    }
    auto receipt=WriteLauncherBranchPair(snapshot.gate,desired,
        [&](LauncherBranchWriteGate& current) {
            if (!Revalidate(snapshot,Now(),current)) return false;
            if (desiredMagazine) {
                float world[16];
                if (!ReadMemory(c.key.component+c.matrixOffset,world,sizeof(world)) ||
                        std::memcmp(world,c.componentMatrix,sizeof(world))!=0) return false;
            }
            return true;
        },
        [&](uintptr_t address,LauncherBranchPair& out) {return ReadMemory(address,&out,sizeof(out));},
        [&](uintptr_t address,const LauncherBranchPair& pair) {return WriteMemory(address,pair);});
    m_lastWriteStatus=receipt.status;
    m_outcome="pair-write-not-acknowledged";
    if (!receipt.CommittedFor(snapshot.gate)) {
        // A rejected/rolled-back move must revoke its receipt, but it need not
        // erase attribution of the PREVIOUS exact committed bytes. Otherwise a
        // manual retry before the next engine tick would reject our own pair.
        LauncherBranchPair actual;LauncherBranchWriteGate gate;
        m_knownWrite=m_knownWrite && SameBinding(snapshot.gate,m_snapshot.gate) &&
            Revalidate(snapshot,Now(),gate) && gate==snapshot.gate &&
            ReadMemory(c.key.poseData+4*64,&actual,sizeof(actual)) &&
            std::memcmp(&actual,&m_written,sizeof(actual))==0;
        return false;
    }
    m_snapshot=snapshot;m_knownWrite=true;
    std::memcpy(m_written.frames,desired.componentFrames,sizeof(m_written));
    m_canonical=canonical;
    m_receipt=receipt;
    m_mode=mode;
    m_writtenMs=Now();
    m_outcome="physical-pair-acknowledged";
    return true;
}

bool LauncherMagazineRuntime::RestoreNative(const LauncherPoseContext& c) {
    std::lock_guard guard(m_lock);
    // With no owned write there is nothing for us to restore. In particular,
    // idle callbacks must never materialize the native hidden reload geometry.
    if (!m_knownWrite) {m_mode=0;m_outcome="native-idle-no-write";return true;}
    m_receipt.status=LauncherBranchWriteStatus::Invalid;m_writtenMs=0;
    if (!ContextValid(c)) return false;
    LauncherRuntimeSnapshot snapshot;
    if (!ReadSnapshot(c,snapshot)) return false;
    if (!SameBinding(snapshot.gate,m_snapshot.gate)) {
        m_knownWrite=false;m_mode=0;return false; // Never restore into a new owner.
    }
    const auto& native=snapshot.target;
    float root[16],localMag[16],localHandle[16];
    if (native.atoms[4].scale!=0 || !LauncherAtomMatrix(native.atoms[0],root) ||
            !LauncherNativeFrameMatches(root,native.componentFrames[0]) ||
            !LauncherAtomMatrix(native.atoms[4],localMag) || !LauncherAtomMatrix(native.atoms[5],localHandle)) return false;
    LauncherBranchPlan hidden;hidden.identity=snapshot.gate.target;hidden.valid=true;
    MultiplyLauncherBranchFrames(localMag,root,hidden.componentFrames[0]);
    MultiplyLauncherBranchFrames(localHandle,hidden.componentFrames[0],hidden.componentFrames[1]);
    if (LauncherNativeFrameMatches(native.componentFrames[4],hidden.componentFrames[0]) &&
            LauncherNativeFrameMatches(native.componentFrames[5],hidden.componentFrames[1])) {
        m_knownWrite=false;m_mode=0;return true; // Engine already restored it.
    }
    if (std::memcmp(native.componentFrames+4,m_written.frames,sizeof(m_written))!=0) return false;
    const auto receipt=WriteLauncherBranchPair(snapshot.gate,hidden,
        [&](LauncherBranchWriteGate& gate) {return Revalidate(snapshot,Now(),gate);},
        [&](uintptr_t address,LauncherBranchPair& pair) {return ReadMemory(address,&pair,sizeof(pair));},
        [&](uintptr_t address,const LauncherBranchPair& pair) {return WriteMemory(address,pair);},
        LauncherBranchWritePurpose::NativeHiddenRestore);
    m_lastWriteStatus=receipt.status;
    m_outcome="native-restore-not-acknowledged";
    if (!receipt.CommittedFor(snapshot.gate)) return false;
    m_knownWrite=false;m_mode=0;
    m_outcome="native-hidden-restored";
    return true;
}

LauncherMagazineDiagnostic LauncherMagazineRuntime::Diagnostic() const {
    std::lock_guard guard(m_lock);
    return {m_outcome,m_lastWriteStatus,m_mode};
}

void LauncherMagazineRuntime::Clear() {
    std::lock_guard guard(m_lock);
    m_reader.Reset();m_snapshot={};m_written={};m_receipt={};m_canonical={};
    m_writtenMs=0;m_knownWrite=false;m_mode=0;
    m_outcome="native-idle";m_lastWriteStatus=LauncherBranchWriteStatus::Invalid;
}
} // namespace bl1gotyvr::input
