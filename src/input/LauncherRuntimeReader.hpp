#pragma once

#include "LauncherNativeReference.hpp"
#include "LauncherBranchWrite.hpp"
#include <memory>

namespace bl1gotyvr::input {

struct PlayerIdentitySnapshot;

struct LauncherRuntimeSnapshot {
    LauncherNativeBranchView target, reference;
    LauncherBranchWriteGate gate;
    uint64_t observedMs = 0;
};

// Read-only, self-process binding. The caller serializes Read/Revalidate/Reset
// with its dedicated launcher lock. No engine calls, writes, or pose synthesis.
class LauncherRuntimeReader {
public:
    LauncherRuntimeReader();
    ~LauncherRuntimeReader();
    LauncherRuntimeReader(const LauncherRuntimeReader&) = delete;
    LauncherRuntimeReader& operator=(const LauncherRuntimeReader&) = delete;

    bool Read(const PlayerIdentitySnapshot& local, const MagazinePoseKey& tracked,
              uint64_t nowMs, LauncherRuntimeSnapshot& out);
    bool Revalidate(const LauncherRuntimeSnapshot& expected, uint64_t nowMs,
                    LauncherBranchWriteGate& out);
    void Reset();

private:
    struct Impl;
    std::unique_ptr<Impl> m_impl;
};

} // namespace bl1gotyvr::input
