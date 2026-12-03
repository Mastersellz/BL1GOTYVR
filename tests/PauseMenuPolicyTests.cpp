#include "../src/camera/CameraHook.hpp"
#include "../src/xr/FrameLoop.hpp"
#include <cstdio>
#include <stdexcept>
#include <string>

using bl1gotyvr::camera::detail::ReadGamePaused;
using bl1gotyvr::xr::GetPauseMenuTransition;
using bl1gotyvr::xr::PauseMenuTransition;

static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}

static void ReflectedPause() {
    constexpr uintptr_t controller = 0x10000, world = 0x20000, pauser = 0x30000;
    int reads = 0;
    bool worldReadable = true, pauserReadable = true;
    uintptr_t worldValue = world, pauserValue = pauser;
    const auto read = [&](uintptr_t address, uintptr_t& value) {
        ++reads;
        if (address == controller + 0x80) { value = worldValue; return worldReadable; }
        if (address == world + 0x90) { value = pauserValue; return pauserReadable; }
        throw std::runtime_error("unexpected pointer read");
    };
    const auto paused = [&] { return ReadGamePaused(true, controller, 0x80, 0x90, read); };
    Check(paused() && reads == 2, "positive reflected pause not recognized");
    pauserValue = 0;
    Check(!paused(), "null Pauser treated as pause");
    pauserValue = 1;
    Check(!paused(), "invalid Pauser pointer treated as pause");
    pauserValue = pauser;
    pauserReadable = false;
    Check(!paused(), "failed Pauser read treated as pause");
    pauserReadable = true;
    worldReadable = false;
    reads = 0;
    Check(!paused() && reads == 1, "failed WorldInfo read followed/taken as pause");
    worldReadable = true;
    worldValue = 0;
    reads = 0;
    Check(!paused() && reads == 1, "null WorldInfo followed/taken as pause");
    worldValue = UINTPTR_MAX;
    Check(!paused(), "WorldInfo address overflow accepted");
    reads = 0;
    Check(!ReadGamePaused(false, controller, 0x80, 0x90, read) &&
          !ReadGamePaused(true, 0, 0x80, 0x90, read) &&
          !ReadGamePaused(true, controller, -1, 0x90, read) &&
          !ReadGamePaused(true, controller, 0x80, -1, read) &&
          !ReadGamePaused(true, controller, 0, 0, read) &&
          !ReadGamePaused(true, UINTPTR_MAX, 0x80, 0x90, read) && reads == 0,
          "unavailable/invalid reflection attempted a read or became pause");
}

static void Transitions() {
    Check(GetPauseMenuTransition(false, false) == PauseMenuTransition::None,
          "gameplay entered menu");
    Check(GetPauseMenuTransition(false, true) == PauseMenuTransition::Enter,
          "positive pause did not enter immediately");
    Check(GetPauseMenuTransition(true, true) == PauseMenuTransition::None,
          "held pause repeatedly reset stereo");
    Check(GetPauseMenuTransition(true, false) == PauseMenuTransition::Leave,
          "resume did not produce a leave transition");
    Check(GetPauseMenuTransition(false, true) == PauseMenuTransition::Enter,
          "second pause did not reenter");
}

static void Observations() {
    using bl1gotyvr::camera::detail::ReadGamePauseObservation;
    bool readable = true;
    uintptr_t pauser = 0;
    const auto read = [&](uintptr_t address, uintptr_t& value) {
        if (address == 0x10080) { value = 0x20000; return true; }
        Check(address == 0x20090, "unexpected observation read");
        value = pauser;
        return readable;
    };
    const auto observe = [&] { return ReadGamePauseObservation(true, 0x10000, 0x80, 0x90, read); };
    auto o = observe();
    Check(o.found && o.worldRead && o.pauserRead && !o.IsPaused() && !o.pauser,
          "readable running world not distinguished from an error");
    Check(o.controller == 0x10000 && o.world == 0x20000 && o.worldInfoOffset == 0x80 && o.pauserOffset == 0x90,
          "observation lost exact reflected addresses/offsets");
    pauser = 0x30000;
    o = observe();
    Check(o.pauser == pauser && o.IsPaused(), "positive pause not preserved");
    readable = false;
    o = observe();
    Check(o.worldRead && !o.pauserRead && !o.IsPaused(), "failed read with nonzero output invented pause");
    o = ReadGamePauseObservation(false, 0x10000, 0x80, 0x90, read);
    Check(!o.found && !o.worldRead && !o.pauserRead && !o.IsPaused(), "unavailable camera produced pause");
}

static void TraceWindow() {
    using bl1gotyvr::camera::detail::PauseMenuTraceWindow;
    PauseMenuTraceWindow w;
    Check(!w.Sample(100, false, true), "ordinary render began unsolicited trace");
    Check(w.Sample(100, true, false), "ESC edge did not arm trace");
    for (uint64_t t = 101; t < 106; ++t)
        Check(w.Sample(t, false, false), "first render decisions not sampled");
    Check(!w.Sample(106, false, false), "identical high-rate samples not limited");
    Check(w.Sample(107, false, true), "changed ticket/route not captured");
    Check(!w.Sample(206, false, false) && w.Sample(207, false, false), "100ms sampling bound broken");
    Check(!w.Sample(2101, false, true) && !w.Active(2101), "trace exceeded two-second window");
    Check(w.Sample(3000, true, true) && w.count == 1, "next ESC did not open new bounded trace");
    for (uint32_t i = 1; i < 64; ++i) Check(w.Sample(3000, false, true), "event lost before sample cap");
    Check(!w.Sample(3001, false, true) && w.count == 64, "event storm bypassed per-stage cap");
    Check(!w.Sample(2999, false, true), "backward clock extended trace");
    Check(w.Sample(6000, true, false) && w.count == 1, "cap disabled later investigations");
}

int main(int argc, char** argv) {
    try {
        const std::string which = argc > 1 ? argv[1] : "all";
        if (which == "reflection" || which == "all") ReflectedPause();
        if (which == "transitions" || which == "all") Transitions();
        if (which == "observations" || which == "all") Observations();
        if (which == "trace" || which == "all") TraceWindow();
        if (which != "reflection" && which != "transitions" && which != "observations" && which != "trace" && which != "all")
            throw std::runtime_error("unknown case");
        std::printf("PASS: pause menu policy %s\n", which.c_str());
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "FAIL: %s\n", error.what());
        return 1;
    }
}
