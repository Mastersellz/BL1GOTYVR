#pragma once
#include <openxr/openxr.h>
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace bl1gotyvr::xr {

// Diagnostic metadata only. QPC ages and OpenXR prediction gaps are different
// clock domains; never subtract a QPC tick count from an XrTime.
struct SteamPoseStamp {
    uint64_t generation = 0;
    int64_t sampleQpc = 0;
    XrTime displayTime = 0;
};

struct SteamPublishedPair {
    uint64_t publication = 0; // Changes on every completed upload, even same pair.
    uint64_t pair = 0;
    bool native = false;
    SteamPoseStamp pose[2] = {};
    int64_t captureQpc[2] = {}; // CPU copy enqueue/observation, not GPU completion.
    int64_t publishedQpc = 0;
    XrView ticketViews[2] = {};
};

struct SteamDiagnosticMetric {
    double sum = 0, maximum = 0;
    uint64_t count = 0;
    void Add(double value) {
        if (!std::isfinite(value)) return;
        maximum = count ? (std::max)(maximum, value) : value;
        sum += value;
        ++count;
    }
    double Average() const { return count ? sum / count : 0; }
};

struct SteamViewDelta {
    bool valid = false;
    double degrees = 0, centimeters = 0;
};

inline SteamViewDelta MeasureSteamViewDelta(const XrView image[2], const XrView other[2]) {
    SteamViewDelta result;
    for (int eye = 0; eye < 2; ++eye) {
        const auto& a = image[eye].pose;
        const auto& b = other[eye].pose;
        const double normA = double(a.orientation.x) * a.orientation.x +
            double(a.orientation.y) * a.orientation.y +
            double(a.orientation.z) * a.orientation.z + double(a.orientation.w) * a.orientation.w;
        const double normB = double(b.orientation.x) * b.orientation.x +
            double(b.orientation.y) * b.orientation.y +
            double(b.orientation.z) * b.orientation.z + double(b.orientation.w) * b.orientation.w;
        const double dot = double(a.orientation.x) * b.orientation.x +
            double(a.orientation.y) * b.orientation.y +
            double(a.orientation.z) * b.orientation.z + double(a.orientation.w) * b.orientation.w;
        const double dx = double(a.position.x) - b.position.x;
        const double dy = double(a.position.y) - b.position.y;
        const double dz = double(a.position.z) - b.position.z;
        if (!std::isfinite(normA) || !std::isfinite(normB) || !std::isfinite(dot) ||
            normA < 1.0e-12 || normB < 1.0e-12 || !std::isfinite(dx) ||
            !std::isfinite(dy) || !std::isfinite(dz)) return {};
        const double cosine = std::clamp(std::abs(dot) / std::sqrt(normA * normB), 0.0, 1.0);
        result.degrees = (std::max)(result.degrees, 2.0 * std::acos(cosine) * 57.29577951308232);
        result.centimeters = (std::max)(result.centimeters, std::sqrt(dx * dx + dy * dy + dz * dz) * 100.0);
    }
    result.valid = true;
    return result;
}

struct SteamDiagnosticWindow {
    uint64_t attempts = 0, submitted = 0, failures = 0;
    uint64_t newImages = 0, newPairs = 0, repeats = 0, skippedPublications = 0;
    uint64_t maxRepeatRun = 0, missingTiming = 0, eyePoseMismatches = 0;
    int64_t firstQpc = 0, lastQpc = 0;
    SteamPublishedPair latest = {};
    SteamDiagnosticMetric poseCpuAge, captureCpuAge, eyeCaptureGap, readyAge;
    SteamDiagnosticMetric predictionGap, liveDegrees, liveCentimeters;
    SteamDiagnosticMetric ticketDegrees, ticketCentimeters, lockWait, endFrameCpu;
    SteamDiagnosticMetric newImageGap;
};

// Owned by the SteamVR pump thread. It neither schedules nor modifies frames.
class SteamFrameDiagnostics {
public:
    void Pause() {
        m_window = {};
        m_lastPublication = m_lastPair = m_repeatRun = 0;
        m_lastNewImageQpc = 0;
    }
    void ClearWindow() { m_window = {}; } // Retain repeat identity across reports.
    const SteamDiagnosticWindow& Window() const { return m_window; }

    void Observe(const SteamPublishedPair& pair, const XrView submittedViews[2],
                 const XrView liveViews[2], bool liveValid, XrTime displayTime,
                 int64_t beforeEndQpc, int64_t afterEndQpc, int64_t lockStartQpc,
                 int64_t qpcFrequency, bool success) {
        auto& w = m_window;
        if (!w.attempts) w.firstQpc = beforeEndQpc;
        w.lastQpc = afterEndQpc;
        w.latest = pair;
        ++w.attempts;
        if (!success) { ++w.failures; return; }
        ++w.submitted;
        if (pair.publication && pair.publication == m_lastPublication) {
            ++w.repeats;
            ++m_repeatRun;
            w.maxRepeatRun = (std::max)(w.maxRepeatRun, m_repeatRun);
        } else if (pair.publication) {
            ++w.newImages;
            if (qpcFrequency > 0 && m_lastNewImageQpc > 0 && beforeEndQpc >= m_lastNewImageQpc)
                w.newImageGap.Add(double(beforeEndQpc - m_lastNewImageQpc) * 1000.0 / qpcFrequency);
            m_lastNewImageQpc = beforeEndQpc;
            if (pair.pair && pair.pair != m_lastPair) ++w.newPairs;
            if (m_lastPublication && pair.publication > m_lastPublication)
                w.skippedPublications += pair.publication - m_lastPublication - 1;
            m_lastPublication = pair.publication;
            m_lastPair = pair.pair;
            m_repeatRun = 0;
        }
        const bool coherentPose = pair.pose[0].generation && pair.pose[1].generation &&
            pair.pose[0].generation == pair.pose[1].generation &&
            pair.pose[0].displayTime == pair.pose[1].displayTime;
        if (pair.pose[0].generation && pair.pose[1].generation && !coherentPose)
            ++w.eyePoseMismatches;
        const bool qpcValid = qpcFrequency > 0 && beforeEndQpc > 0;
        const auto age = [&](int64_t tick, SteamDiagnosticMetric& metric) {
            if (!qpcValid || tick <= 0 || tick > beforeEndQpc) return false;
            metric.Add(double(beforeEndQpc - tick) * 1000.0 / qpcFrequency);
            return true;
        };
        const bool poseAge = coherentPose && age(pair.pose[0].sampleQpc, w.poseCpuAge);
        const bool captureAge = pair.captureQpc[0] > 0 && pair.captureQpc[1] > 0 &&
            pair.captureQpc[0] <= beforeEndQpc && pair.captureQpc[1] <= beforeEndQpc &&
            age((std::min)(pair.captureQpc[0], pair.captureQpc[1]), w.captureCpuAge);
        if (captureAge) w.eyeCaptureGap.Add(std::abs(double(pair.captureQpc[0]) - pair.captureQpc[1]) *
                                            1000.0 / qpcFrequency);
        const bool readyAge = age(pair.publishedQpc, w.readyAge);
        if (!pair.publication || !poseAge || !captureAge || !readyAge) ++w.missingTiming;
        if (coherentPose && displayTime > 0 && pair.pose[0].displayTime > 0)
            w.predictionGap.Add(double(displayTime - pair.pose[0].displayTime) / 1000000.0);
        if (qpcValid && afterEndQpc >= beforeEndQpc)
            w.endFrameCpu.Add(double(afterEndQpc - beforeEndQpc) * 1000.0 / qpcFrequency);
        if (qpcValid && lockStartQpc > 0 && lockStartQpc <= beforeEndQpc)
            w.lockWait.Add(double(beforeEndQpc - lockStartQpc) * 1000.0 / qpcFrequency);
        if (liveValid) {
            const auto live = MeasureSteamViewDelta(submittedViews, liveViews);
            if (live.valid) { w.liveDegrees.Add(live.degrees); w.liveCentimeters.Add(live.centimeters); }
        }
        const auto ticket = MeasureSteamViewDelta(pair.ticketViews, submittedViews);
        if (ticket.valid) { w.ticketDegrees.Add(ticket.degrees); w.ticketCentimeters.Add(ticket.centimeters); }
    }

private:
    SteamDiagnosticWindow m_window;
    uint64_t m_lastPublication = 0, m_lastPair = 0, m_repeatRun = 0;
    int64_t m_lastNewImageQpc = 0;
};

} // namespace bl1gotyvr::xr
