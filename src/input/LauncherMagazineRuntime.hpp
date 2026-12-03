#pragma once
#include "LauncherRuntimeReader.hpp"
#include "WeaponAimSystem.hpp"
#include <mutex>

namespace bl1gotyvr::input {

struct LauncherPoseContext {
    PlayerIdentitySnapshot local;
    MagazinePoseKey key;
    int matrixOffset=0;
    uint64_t poseMs=0, nowMs=0;
    float componentMatrix[16]={};
};

// Explicit dependency seam for deterministic tests. Production uses the empty
// value and the real validated reader/self-process I/O. Partial overrides fail
// closed; tests cannot accidentally fall through into native writes.
struct LauncherMagazineIo {
    void* state=nullptr;
    bool (*snapshot)(void*,const PlayerIdentitySnapshot&,const MagazinePoseKey&,uint64_t,LauncherRuntimeSnapshot&)=nullptr;
    bool (*revalidate)(void*,const LauncherRuntimeSnapshot&,uint64_t,LauncherBranchWriteGate&)=nullptr;
    bool (*read)(void*,uintptr_t,void*,size_t)=nullptr;
    LauncherBranchWriteResult (*write)(void*,uintptr_t,const LauncherBranchPair&)=nullptr;
    uint64_t (*clock)(void*)=nullptr;
    bool Complete() const {return snapshot && revalidate && read && write && clock;}
    bool Empty() const {return !snapshot && !revalidate && !read && !write && !clock;}
};
struct LauncherMagazineDiagnostic {
    const char* outcome="native-idle";
    LauncherBranchWriteStatus writeStatus=LauncherBranchWriteStatus::Invalid;
    int mode=0;
};

// First-person branch only. The third-person component is a read-only geometric
// reference; no LocalAtoms, control values or foreign component are written.
class LauncherMagazineRuntime {
public:
    explicit LauncherMagazineRuntime(LauncherMagazineIo io={}) : m_io(io) {}
    bool Paint(const LauncherPoseContext& context,const float* desiredMagazine=nullptr,
               const LauncherBranchCapture* carriedCapture=nullptr,int mode=0);
    bool ReadPhysicalPose(const LauncherPoseContext& context,float (&bone)[16],
                           LauncherBranchCapture& canonicalCapture);
    // Idle contact geometry is a validated reference, NOT proof of visibility.
    // Acquisition must materialize/readback the pair before committing a grab.
    bool ReadContactPose(const LauncherPoseContext& context,float (&bone)[16],
                         LauncherBranchCapture& canonicalCapture);
    bool RestoreNative(const LauncherPoseContext& context);
    bool SeatedReceipt(const LauncherPoseContext& context);
    LauncherMagazineDiagnostic Diagnostic() const;
    void Clear();
private:
    bool ReceiptCurrent(const LauncherPoseContext& context);
    bool ReadPhysicalPoseUnlocked(const LauncherPoseContext& context,float (&bone)[16],
                                  LauncherBranchCapture& canonicalCapture);
    bool PrepareSeat(const LauncherPoseContext& context,LauncherRuntimeSnapshot& snapshot,
                     LauncherBranchPlan& seated,LauncherBranchCapture& capture);
    bool ReadMemory(uintptr_t address,void* out,size_t size);
    bool ReadSnapshot(const LauncherPoseContext& context,LauncherRuntimeSnapshot& snapshot);
    bool Revalidate(const LauncherRuntimeSnapshot& snapshot,uint64_t now,LauncherBranchWriteGate& gate);
    LauncherBranchWriteResult WriteMemory(uintptr_t address,const LauncherBranchPair& pair);
    uint64_t Now() const;
    LauncherMagazineIo m_io;
    mutable std::mutex m_lock;
    LauncherRuntimeReader m_reader;
    LauncherRuntimeSnapshot m_snapshot;
    LauncherBranchPair m_written;
    LauncherBranchWriteReceipt m_receipt;
    LauncherBranchCapture m_canonical;
    uint64_t m_writtenMs=0;
    int m_mode=0;
    bool m_knownWrite=false;
    const char* m_outcome="native-idle";
    LauncherBranchWriteStatus m_lastWriteStatus=LauncherBranchWriteStatus::Invalid;
};
} // namespace bl1gotyvr::input
