#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>

namespace bl1gotyvr::input {

// Family-independent binding. Preserve the original clip/mag/loader priority,
// then cylinders; additional detachable-ammo names are fallback candidates only.
inline int ManualReloadBonePriority(const char* name, int index) {
    if (!name || index < 0 || index >= 256) return -1;
    char lower[128] = {};
    std::size_t length = 0;
    for (; name[length] && length < sizeof(lower) - 1; ++length) {
        const char ch = name[length];
        lower[length] = ch >= 'A' && ch <= 'Z' ? static_cast<char>(ch - 'A' + 'a') : ch;
    }
    if (!length || name[length]) return -1;
    std::string_view bone(lower, length);
    if (bone.find("clip") != bone.npos || bone.find("mag") != bone.npos || bone.find("loader") != bone.npos)
        return 0;
    if (bone.find("cyl") != bone.npos) return 1;
    // Never move a root/body/weapon or a muzzle/socket as an invented reload
    // piece. Alias matching is exact after a conventional prefix/numeric suffix.
    if (index == 0) return -1;
    if (bone.starts_with("b_")) bone.remove_prefix(2);
    while (!bone.empty() && ((bone.back() >= '0' && bone.back() <= '9') || bone.back() == '_'))
        bone.remove_suffix(1);
    constexpr std::string_view aliases[] = {"ammo", "shell", "rocket", "round", "cartridge", "drum", "battery", "cell"};
    for (const auto alias : aliases)
        if (bone == alias) return 2;
    return -1;
}

struct ManualReloadBoneChoice {
    int index = -1;
    int priority = 3;
    bool Consider(const char* name, int candidate) {
        const int rank = ManualReloadBonePriority(name, candidate);
        if (rank < 0 || rank > priority || (rank == priority && index >= 0 && candidate >= index)) return false;
        index = candidate;
        priority = rank;
        return true;
    }
};

// -1 = unresolved, retry; -2 = completed scan without a usable piece. A loading
// or unreadable mesh must not be permanently cached as unsupported.
inline int ManualReloadScanCacheIndex(int candidate, int validatedCount) {
    if (validatedCount < 4 || validatedCount > 256) return -1;
    if (candidate < 0) return -2;
    return candidate < validatedCount ? candidate : -1;
}

inline bool ManualReloadRetryDue(int cachedIndex, uint64_t nowMs, uint64_t retryAfterMs) {
    return cachedIndex == -1 && nowMs >= retryAfterMs;
}

} // namespace bl1gotyvr::input
