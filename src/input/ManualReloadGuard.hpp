#pragma once
#include <cstdint>

namespace bl1gotyvr::input {
// SDK hook availability is weapon-bound and must be refreshed on local PlayerTick.
constexpr bool LauncherReloadGuardFresh(uint64_t weapon, uint64_t heartbeatWeapon,
                                        uint64_t now, uint64_t stamp) {
    return weapon >= 0x10000 && weapon == heartbeatWeapon && stamp &&
        now >= stamp && now - stamp <= 1000;
}
// Suppression is independent of family, physical-piece readiness, SDK freshness
// and refill success. Missing physical data is NOT permission for vanilla.
constexpr bool SuppressLocalVanillaReload(bool enabled, bool weaponValid,
                                         uint64_t object, uint64_t weapon) {
    return enabled && weaponValid && weapon >= 0x10000 && object == weapon;
}
}
