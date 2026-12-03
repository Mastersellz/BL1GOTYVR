#include "../src/xr/SteamFrameDiagnostics.hpp"
#include <cstdio>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <string>

using namespace bl1gotyvr::xr;
static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
static void Near(double value, double expected, const char* message) {
    Check(std::abs(value - expected) < 0.0001, message);
}
static SteamPublishedPair Pair(uint64_t publication = 1, uint64_t serial = 10) {
    SteamPublishedPair pair;
    pair.publication = publication;
    pair.pair = serial;
    pair.pose[0] = pair.pose[1] = {42, 1000, 1000000000};
    pair.captureQpc[0] = 1100;
    pair.captureQpc[1] = 1200;
    pair.publishedQpc = 1300;
    for (auto& view : pair.ticketViews) {
        view.type = XR_TYPE_VIEW;
        view.pose.orientation.w = 1;
    }
    return pair;
}
static void Observe(SteamFrameDiagnostics& diagnostics, const SteamPublishedPair& pair,
                    bool success = true) {
    diagnostics.Observe(pair, pair.ticketViews, pair.ticketViews, true,
        1030000000, 1500, 1520, 1490, 10000, success);
}
static void Cadence() {
    SteamFrameDiagnostics diagnostics;
    auto pair = Pair();
    Observe(diagnostics, pair);
    Observe(diagnostics, pair);
    Observe(diagnostics, pair);
    // SFR can publish another image with the SAME pair serial. It is not a repeat.
    pair.publication = 2;
    Observe(diagnostics, pair);
    pair.publication = 5; pair.pair = 12;
    Observe(diagnostics, pair);
    const auto& w = diagnostics.Window();
    Check(w.submitted == 5 && w.newImages == 3 && w.newPairs == 2 && w.repeats == 2,
          "publication identity confused with pair identity");
    Check(w.skippedPublications == 2 && w.maxRepeatRun == 2, "missed upload/repeat accounting");
    pair.publication = 6;
    Observe(diagnostics, pair, false);
    Check(w.failures == 1 && w.newImages == 3, "failed submission consumed an image");
    Observe(diagnostics, pair);
    Check(w.newImages == 4 && w.skippedPublications == 2, "retry classified as repeat/drop");
    diagnostics.ClearWindow();
    Observe(diagnostics, pair);
    Check(diagnostics.Window().newImages == 0 && diagnostics.Window().repeats == 1,
          "report boundary lost image identity");
    diagnostics.Pause();
    Observe(diagnostics, Pair(100, 200));
    Check(diagnostics.Window().newImages == 1 && diagnostics.Window().skippedPublications == 0,
          "theater/recovery gap counted as missed gameplay images");
    // Deterministic 90 Hz pump observing a 54 Hz producer: distinguish actual
    // image cadence from the compositor's successful EndFrame count.
    diagnostics.Pause();
    for (int i = 0; i < 180; ++i) {
        const uint64_t publication = uint64_t(i * 3 / 5) + 1;
        const auto image = Pair(publication, publication);
        const int64_t now = 100000 + i * 11111;
        diagnostics.Observe(image, image.ticketViews, image.ticketViews, true,
            1030000000, now, now + 200, now - 10, 1000000, true);
    }
    Check(diagnostics.Window().submitted == 180 && diagnostics.Window().newImages == 108 &&
          diagnostics.Window().newPairs == 108 && diagnostics.Window().repeats == 72,
          "90 Hz pump concealed 54 Hz image cadence");
    Near(diagnostics.Window().newImageGap.maximum, 22.222, "fresh-image cadence gap");
}
static void Clocks() {
    SteamFrameDiagnostics diagnostics;
    auto pair = Pair();
    Observe(diagnostics, pair);
    const auto& w = diagnostics.Window();
    Near(w.poseCpuAge.Average(), 50, "pose QPC age");
    Near(w.captureCpuAge.Average(), 40, "oldest CPU capture age");
    Near(w.eyeCaptureGap.Average(), 10, "eye enqueue gap");
    Near(w.readyAge.Average(), 20, "publication age");
    Near(w.predictionGap.Average(), 30, "OpenXR nanoseconds converted separately");
    Near(w.endFrameCpu.Average(), 2, "end frame CPU timing");
    Near(w.lockWait.Average(), 1, "publication lock wait");
    pair.pose[0].displayTime = pair.pose[1].displayTime = 1040000000;
    diagnostics.ClearWindow();
    Observe(diagnostics, pair);
    Near(diagnostics.Window().predictionGap.maximum, -10, "signed future prediction gap lost");
    // Missing/future QPC stamps are not zero-latency samples.
    diagnostics.Pause();
    pair.pose[0].sampleQpc = pair.pose[1].sampleQpc = 9999;
    pair.captureQpc[0] = 0;
    pair.publishedQpc = 9999;
    Observe(diagnostics, pair);
    Check(diagnostics.Window().missingTiming == 1 && !diagnostics.Window().poseCpuAge.count &&
          !diagnostics.Window().captureCpuAge.count && !diagnostics.Window().readyAge.count,
          "invalid timestamps polluted age averages");
    diagnostics.Pause();
    pair = Pair(); pair.pose[1].generation++;
    Observe(diagnostics, pair);
    Check(diagnostics.Window().eyePoseMismatches == 1 && !diagnostics.Window().predictionGap.count,
          "different eye pose generations considered coherent");
}
static void Poses() {
    auto pair = Pair();
    XrView live[2] = {pair.ticketViews[0], pair.ticketViews[1]};
    for (auto& view : live) view.pose.orientation.w = -1;
    auto delta = MeasureSteamViewDelta(pair.ticketViews, live);
    Check(delta.valid, "q/-q must be valid");
    Near(delta.degrees, 0, "q/-q interpreted as rotation");
    live[1].pose.orientation = {0, 0.70710678f, 0, 0.70710678f};
    live[1].pose.position.x = 0.05f;
    delta = MeasureSteamViewDelta(pair.ticketViews, live);
    Near(delta.degrees, 90, "per-eye maximum angular demand");
    Near(delta.centimeters, 5, "meters to centimeters");
    SteamFrameDiagnostics diagnostics;
    SteamPublishedPair original;
    memcpy(&original, &pair, sizeof(pair));
    diagnostics.Observe(pair, pair.ticketViews, live, true,
        1030000000, 1500, 1520, 1490, 10000, true);
    Near(diagnostics.Window().liveDegrees.Average(), 90, "live pose difference not measured");
    Near(diagnostics.Window().ticketDegrees.Average(), 0, "frozen views relabeled with live pose");
    Check(memcmp(&pair, &original, sizeof(pair)) == 0, "diagnostic modified publication");
    live[1].pose.orientation = {};
    Check(!MeasureSteamViewDelta(pair.ticketViews, live).valid, "zero quaternion accepted");
    live[1] = pair.ticketViews[1];
    live[1].pose.position.x = std::numeric_limits<float>::quiet_NaN();
    Check(!MeasureSteamViewDelta(pair.ticketViews, live).valid, "nonfinite position accepted");
}
int main(int argc, char** argv) {
    try {
        const std::string test = argc > 1 ? argv[1] : "cadence";
        if (test == "cadence") Cadence();
        else if (test == "clocks") Clocks();
        else if (test == "poses") Poses();
        else throw std::runtime_error("unknown case");
        printf("PASS: Steam diagnostic %s\n", test.c_str());
        return 0;
    } catch (const std::exception& error) {
        fprintf(stderr, "FAIL: %s\n", error.what());
        return 1;
    }
}
