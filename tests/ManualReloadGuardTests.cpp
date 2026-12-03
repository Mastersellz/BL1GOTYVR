#include "../src/input/ManualReloadGuard.hpp"
#include <cstdio>
using namespace bl1gotyvr::input;
int main() {
    constexpr uint64_t weapon = 0x12340000;
    if (!LauncherReloadGuardFresh(weapon, weapon, 2000, 1000) ||
        LauncherReloadGuardFresh(weapon, weapon, 2001, 1000) ||
        LauncherReloadGuardFresh(weapon, weapon, 999, 1000) ||
        LauncherReloadGuardFresh(weapon, weapon, 2000, 0) ||
        LauncherReloadGuardFresh(weapon, weapon + 8, 2000, 1000) ||
        LauncherReloadGuardFresh(0, 0, 2000, 1000)) return 1;
    if (!SuppressLocalVanillaReload(true,true,weapon,weapon) ||
        SuppressLocalVanillaReload(false,true,weapon,weapon) ||
        SuppressLocalVanillaReload(true,false,weapon,weapon) ||
        SuppressLocalVanillaReload(true,true,weapon+8,weapon) ||
        SuppressLocalVanillaReload(true,true,0,0)) return 1;
    std::puts("Manual-only local suppression: no family/readiness/fallback bypass; no game execution");
}
