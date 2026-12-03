#include "../src/camera/PauseMenuStateBridge.hpp"
#include "../src/camera/PauseMenuDiagnostics.hpp"
#include <cstdio>
using namespace bl1gotyvr::camera;
int main() {
    constexpr uint64_t c = 0x10000, p = 0x20000;
    if (!SdkPauseMenuHeartbeatMatches(c, p, c, p, 2000, 1000) ||
        SdkPauseMenuHeartbeatMatches(c, p, c, p, 2001, 1000) ||
        SdkPauseMenuHeartbeatMatches(c, p, c, p, 999, 1000) ||
        SdkPauseMenuHeartbeatMatches(c, p, c, p, 2000, 0) ||
        SdkPauseMenuHeartbeatMatches(c, p, c + 8, p, 2000, 1000) ||
        SdkPauseMenuHeartbeatMatches(c, p, c, p + 8, 2000, 1000) ||
        SdkPauseMenuHeartbeatMatches(0, p, 0, p, 2000, 1000)) return 1;
    if (!BL1VRPauseMenuHeartbeat(c, p, 1)) return 1;
    auto state = ReadSdkPauseMenuStatus(c, p);
    if (!state.active || !state.fresh || ReadSdkPauseMenuStatus(c + 8, p).active ||
        ReadSdkPauseMenuStatus(c, p + 8).fresh) return 1;
    if (BL1VRPauseMenuHeartbeat(c, p, 2) || BL1VRPauseMenuHeartbeat(0, p, 1) ||
        BL1VRPauseMenuHeartbeat(0, 0, 1) || !ReadSdkPauseMenuStatus(c, p).active) return 1;
    if (!BL1VRPauseMenuHeartbeat(c, p, 0)) return 1;
    state = ReadSdkPauseMenuStatus(c, p);
    if (state.active || !state.fresh) return 1;
    if (!BL1VRPauseMenuHeartbeat(0, 0, 0) || ReadSdkPauseMenuStatus(c, p).fresh) return 1;
    GamePauseObservation o;
    if (o.IsPaused()) return 1;
    o.sdkMenu = true;
    if (o.IsPaused()) return 1; // Never accept an unverified/stale movie flag.
    o.sdkFresh = true;
    if (!o.IsPaused() || o.WorldPaused()) return 1; // Menu may be open without WorldInfo.Pauser.
    o.sdkMenu = false;
    o.pauserRead = true;
    o.pauser = 0x30000;
    if (!o.IsPaused() || !o.WorldPaused()) return 1;
    std::puts("PASS pause movie bridge: identity, watchdog, close, invalid ABI and world-pause fallback; no UE runtime");
}
