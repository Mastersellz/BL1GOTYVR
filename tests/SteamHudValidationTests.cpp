#include "../src/xr/SteamHudValidation.hpp"
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <string>

using bl1gotyvr::xr::RetainSteamHudSnapshot;
static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
struct Sample {
    float world, final, difference;
    unsigned changed;
};
static bool MeasuredValid(const Sample& sample) {
    return sample.world >= 0.015f && sample.final >= 0.015f &&
        sample.difference >= 0.0002f && sample.difference <= 0.30f &&
        sample.changed >= 1 && sample.changed <= 12;
}
static bool Validate(bool steam, bool previous, const Sample& sample) {
    return MeasuredValid(sample) || RetainSteamHudSnapshot(steam, previous,
        sample.world, sample.final, sample.difference, sample.changed);
}
// Actual first eight revalidation summaries from the 7b6edd3c36f1 run.
static constexpr Sample recorded[] = {
    {0.1980f, 0.2060f, 0.0080f, 1},
    {0.3377f, 0.3341f, 0.0036f, 0},
    {0.3552f, 0.3613f, 0.0069f, 1},
    {0.4763f, 0.4764f, 0.0038f, 0},
    {0.3702f, 0.3776f, 0.0078f, 1},
    {0.3179f, 0.3199f, 0.0050f, 0},
    {0.2808f, 0.2873f, 0.0076f, 1},
    {0.4083f, 0.4078f, 0.0034f, 0},
};
static void Recorded() {
    bool steamValid = false, originalValid = false;
    unsigned originalTransitions = 0, steamTransitions = 0;
    for (const auto& sample : recorded) {
        const bool nextOriginal = MeasuredValid(sample);
        const bool nextSteam = Validate(true, steamValid, sample);
        originalTransitions += nextOriginal != originalValid;
        steamTransitions += nextSteam != steamValid;
        originalValid = nextOriginal;
        steamValid = nextSteam;
        Check(steamValid, "missing sampled HUD revoked an established world capture");
    }
    Check(originalTransitions == 8 && steamTransitions == 1,
          "recorded alternating composition regression not reproduced");
    Check(Validate(true, true, {0.3f, 0.3f, 0.0f, 0}),
          "identical healthy final/world images must retain existing Steam trust");
}
static void Safety() {
    const Sample absentHud = {0.3377f, 0.3341f, 0.0036f, 0};
    Check(!Validate(true, false, absentHud), "no positive evidence established new trust");
    for (const auto& sample : {
            Sample{0, 0.3f, 0.003f, 0}, Sample{0.3f, 0, 0.003f, 0},
            Sample{0.014f, 0.3f, 0.003f, 0}, Sample{0.3f, 0.014f, 0.003f, 0},
            Sample{0.3f, 0.3f, 0.4f, 16}, Sample{0.3f, 0.3f, 0.09f, 0},
            Sample{0.3f, 0.3f, -0.01f, 0}, Sample{1.1f, 0.3f, 0.003f, 0},
            Sample{0.3f, 1.1f, 0.003f, 0},
            Sample{std::numeric_limits<float>::quiet_NaN(), 0.3f, 0.003f, 0},
            Sample{0.3f, std::numeric_limits<float>::infinity(), 0.003f, 0},
            Sample{0.3f, 0.3f, std::numeric_limits<float>::quiet_NaN(), 0}}) {
        Check(!RetainSteamHudSnapshot(true, true, sample.world, sample.final,
                sample.difference, sample.changed), "unsafe capture retained");
    }
    bool confidence = Validate(true, true, {0, 0.3f, 0.3f, 0});
    Check(!confidence, "black world failed to revoke trust");
    Check(!Validate(true, confidence, absentHud), "trust silently returned without evidence after black capture");
    Check(Validate(true, confidence, recorded[0]), "new positive evidence failed to restore trust");
}
static void RuntimeIsolation() {
    bool vdxrValid = false;
    for (const auto& sample : recorded) {
        const bool expected = MeasuredValid(sample);
        vdxrValid = Validate(false, vdxrValid, sample);
        Check(vdxrValid == expected, "VDXR revalidation policy changed");
        Check(Validate(false, true, sample) == expected,
              "Steam retention leaked into a previously validated VDXR capture");
    }
    Check(!RetainSteamHudSnapshot(false, true, 0.3f, 0.3f, 0, 0),
          "non-Steam runtime retained a snapshot under Steam policy");
}
int main(int argc, char** argv) {
    try {
        const std::string test = argc > 1 ? argv[1] : "recorded";
        if (test == "recorded") Recorded();
        else if (test == "safety") Safety();
        else if (test == "runtime") RuntimeIsolation();
        else throw std::runtime_error("unknown test case");
        printf("PASS: Steam HUD validation %s\n", test.c_str());
        return 0;
    } catch (const std::exception& error) {
        fprintf(stderr, "FAIL: %s\n", error.what());
        return 1;
    }
}
