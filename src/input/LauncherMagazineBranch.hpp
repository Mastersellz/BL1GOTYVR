#pragma once

#include "ManualReloadReadiness.hpp"
#include <cstring>
#include <string_view>

namespace bl1gotyvr::input {

// Pure planner used by the validated runtime branch adapter and offline tests.
// SpaceBases are component-space: moving b_mag alone cannot move b_handle.
struct LauncherBranchIdentity {
    MagazinePoseKey pose;
    uintptr_t magazinePart = 0;
    uint64_t selectionGeneration = 0;
    bool operator==(const LauncherBranchIdentity&) const = default;
    bool Valid() const {
        return pose.Valid() && pose.bone == 4 && pose.count == 6 &&
            magazinePart >= 0x10000 && selectionGeneration != 0;
    }
};

struct LauncherBranchBone {
    std::string_view name;
    int parent;
};

inline bool LauncherBranchSchemaMatches(const LauncherBranchBone (&bones)[6]) {
    constexpr LauncherBranchBone expected[] = {
        {"b_body", 0}, {"b_barrel", 0}, {"b_door1", 0},
        {"b_door2", 0}, {"b_mag", 0}, {"b_handle", 4}};
    for (int i = 0; i < 6; ++i)
        if (bones[i].name != expected[i].name || bones[i].parent != expected[i].parent)
            return false;
    return true;
}

inline bool UsableLauncherBranchFrame(const float (&matrix)[16]) {
    if (!UsableReloadPieceMatrix(matrix)) return false;
    if (std::fabs(matrix[3]) > 1.0e-5f || std::fabs(matrix[7]) > 1.0e-5f ||
            std::fabs(matrix[11]) > 1.0e-5f || std::fabs(matrix[15]-1.0f) > 1.0e-5f)
        return false;
    const double determinant =
        double(matrix[0]) * (double(matrix[5])*matrix[10] - double(matrix[6])*matrix[9]) -
        double(matrix[1]) * (double(matrix[4])*matrix[10] - double(matrix[6])*matrix[8]) +
        double(matrix[2]) * (double(matrix[4])*matrix[9] - double(matrix[5])*matrix[8]);
    return determinant > 1.0e-6;
}

inline void MultiplyLauncherBranchFrames(const float (&left)[16],
        const float (&right)[16], float (&result)[16]) {
    float product[16] = {};
    for (int row = 0; row < 4; ++row)
        for (int column = 0; column < 4; ++column) {
            double value = 0;
            for (int k = 0; k < 4; ++k)
                value += double(left[row*4+k]) * right[k*4+column];
            product[row*4+column] = static_cast<float>(value);
        }
    std::memcpy(result, product, sizeof(product));
}

struct LauncherBranchCapture {
    LauncherBranchIdentity identity;
    float seated[2][16] = {};
    float handleInMagazine[16] = {};
    bool valid = false;
};

// Requires two USABLE component-space frames; zero-scale samples cannot be
// promoted using a reference skeleton, a body frame, or a fabricated unit basis.
inline bool CaptureLauncherBranch(const LauncherBranchIdentity& identity,
        const LauncherBranchBone (&schema)[6], const float (&magazine)[16],
        const float (&handle)[16], LauncherBranchCapture& out) {
    out = {};
    if (!identity.Valid() || !LauncherBranchSchemaMatches(schema) ||
            !UsableLauncherBranchFrame(magazine) || !UsableLauncherBranchFrame(handle))
        return false;
    LauncherBranchCapture capture;
    if (!MagazineWorldToComponent(magazine, handle, capture.handleInMagazine) ||
            !UsableLauncherBranchFrame(capture.handleInMagazine)) return false;
    capture.identity = identity;
    std::memcpy(capture.seated[0], magazine, sizeof(magazine));
    std::memcpy(capture.seated[1], handle, sizeof(handle));
    capture.valid = true;
    out = capture;
    return true;
}

struct LauncherBranchPlan {
    LauncherBranchIdentity identity;
    static constexpr int bones[2] = {4, 5};
    float componentFrames[2][16] = {};
    bool valid = false;
};

inline bool BuildLauncherBranchMove(const LauncherBranchCapture& capture,
        const LauncherBranchIdentity& current, const float (&desiredMagazine)[16],
        LauncherBranchPlan& out) {
    out = {};
    if (!capture.valid || !current.Valid() || !(capture.identity == current) ||
            !UsableLauncherBranchFrame(capture.seated[0]) ||
            !UsableLauncherBranchFrame(capture.seated[1]) ||
            !UsableLauncherBranchFrame(capture.handleInMagazine) ||
            !UsableLauncherBranchFrame(desiredMagazine)) return false;
    LauncherBranchPlan plan;
    plan.identity = current;
    std::memcpy(plan.componentFrames[0], desiredMagazine, sizeof(desiredMagazine));
    MultiplyLauncherBranchFrames(capture.handleInMagazine, desiredMagazine,
        plan.componentFrames[1]);
    if (!UsableLauncherBranchFrame(plan.componentFrames[1])) return false;
    plan.valid = true;
    out = plan;
    return true;
}

inline bool BuildLauncherBranchRestore(const LauncherBranchCapture& capture,
        const LauncherBranchIdentity& current, LauncherBranchPlan& out) {
    out = {};
    if (!capture.valid || !current.Valid() || !(capture.identity == current) ||
            !UsableLauncherBranchFrame(capture.seated[0]) ||
            !UsableLauncherBranchFrame(capture.seated[1])) return false;
    out.identity = current;
    std::memcpy(out.componentFrames, capture.seated, sizeof(capture.seated));
    out.valid = true;
    return true;
}

} // namespace bl1gotyvr::input
