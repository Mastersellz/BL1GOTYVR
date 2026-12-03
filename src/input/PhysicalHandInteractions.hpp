#pragma once

#include "../player/TwoBoneIK.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace bl1gotyvr::input {

// Small native-magazine contact region, NOT the old 26 cm reload action zone.
// Existing body grip always retains ownership until its trigger is released.
inline bool SeatedMagazineContact(bool nativePoseValid, float distance,
                                    bool bodyGripHeld, bool cooldown) {
    return nativePoseValid && !bodyGripHeld && !cooldown &&
        std::isfinite(distance) && distance >= 0.0f && distance <= 0.075f;
}

inline bool SeatedMagazineHover(bool nativePoseValid, float distance,
                                 bool bodyGripHeld, bool cooldown) {
    return nativePoseValid && !bodyGripHeld && !cooldown &&
        std::isfinite(distance) && distance >= 0.0f && distance <= 0.095f;
}

enum class MagazineReleaseAction { Hold, Drop, SeatSame, SeatFresh };

// Keep the accepted fresh-mag insertion envelope for either carried magazine.
// Only a new magazine from the pouch is allowed to replenish ammunition.
inline MagazineReleaseAction ResolveMagazineRelease(bool released, float distance,
                                                     bool freshMagazine) {
    if (!released) return MagazineReleaseAction::Hold;
    if (!std::isfinite(distance) || distance < 0.0f || distance > 0.35f)
        return MagazineReleaseAction::Drop;
    return freshMagazine ? MagazineReleaseAction::SeatFresh : MagazineReleaseAction::SeatSame;
}

// Mirror the existing ammo pouch exactly in the same tracked body frame.
inline player::Vec3 HipPouch(const player::Vec3& head, const player::Vec3& forward,
                             const player::Vec3& up, const player::Vec3& right,
                             bool grenadeSide) {
    return head + forward * 0.02f - up * 0.65f + right * (grenadeSide ? 0.32f : -0.32f);
}

enum class GrenadeGestureEvent { None, Grab, Release, Cancel };
enum class GrenadeCancelReason { None, TrackingOrOwnership, TrackingJump, ReturnToPouch, NotThrowingMotion };
struct GrenadeGestureResult {
    GrenadeGestureEvent event = GrenadeGestureEvent::None;
    player::Vec3 velocity;
    GrenadeCancelReason reason = GrenadeCancelReason::None;
};

struct GrenadePouchReach {
    float distance = 0.0f;
    float bodyRight = 0.32f;
    bool valid = true;
};

inline GrenadePouchReach MeasureGrenadePouchReach(const player::Vec3& reach,
    const player::Vec3& pouch, const player::Vec3& bodyRight) {
    const auto delta = reach - pouch;
    const float length = bodyRight.length();
    const float distance = delta.length();
    if (!std::isfinite(length) || length < .5f || length > 1.5f || !std::isfinite(distance))
        return {0, 0, false};
    // Same reach point/tolerance as the working ammo pouch, but clipped to the
    // right body half so the wider zone cannot steal a left-hip magazine grab.
    const float side = (delta.x * bodyRight.x + delta.y * bodyRight.y + delta.z * bodyRight.z) / length + .32f;
    return {distance, side, std::isfinite(side)};
}

class GrenadeGesture {
public:
    bool Holding() const { return holding_; }
    bool Hovering() const { return hovering_; }
    void Reset(bool triggerDown = true) {
        holding_ = hovering_ = false;
        wasDown_ = triggerDown; // Require a fresh release/repress after cancellation.
        count_ = 0;
    }
    GrenadeGestureResult Update(uint64_t now, const player::Vec3& hand,
        const player::Vec3& pouch, bool triggerDown, bool valid, bool available, bool blocked,
        const GrenadePouchReach* measuredReach = nullptr) {
        const bool pressed = triggerDown && !wasDown_;
        const bool released = !triggerDown && wasDown_;
        wasDown_ = triggerDown;
        const GrenadePouchReach reach = measuredReach ? *measuredReach : GrenadePouchReach{(hand - pouch).length(), .32f, true};
        const bool finite = Finite(hand) && Finite(pouch) && reach.valid && std::isfinite(reach.distance) &&
            reach.distance >= 0 && std::isfinite(reach.bodyRight);
        hovering_ = valid && finite && available && !blocked && !holding_ &&
            reach.bodyRight >= .06f && reach.distance <= .45f;
        if (!valid || !finite || blocked || (count_ && (now < samples_[count_ - 1].time ||
            now - samples_[count_ - 1].time > 100))) {
            const bool cancelled = holding_;
            Reset(triggerDown);
            return {cancelled ? GrenadeGestureEvent::Cancel : GrenadeGestureEvent::None, {}, GrenadeCancelReason::TrackingOrOwnership};
        }
        if (!holding_) {
            if (pressed && available && reach.bodyRight >= .06f && reach.distance <= .42f) {
                holding_ = true;
                hovering_ = false;
                grabbedAt_ = now;
                count_ = 0;
                Add(now, hand);
                return {GrenadeGestureEvent::Grab, {}};
            }
            return {};
        }
        if (count_ && now > samples_[count_ - 1].time) {
            const auto& previous = samples_[count_ - 1];
            const float seconds = static_cast<float>(now - previous.time) * 0.001f;
            if ((hand - previous.position).length() > 25.0f * seconds) {
                Reset(triggerDown);
                return {GrenadeGestureEvent::Cancel, {}, GrenadeCancelReason::TrackingJump}; // Tracking jump is never a throw.
            }
        }
        Add(now, hand);
        if (!released) return {};
        // Releasing at the pouch returns the grenade, without spending ammo.
        if (now - grabbedAt_ < 80 || reach.distance <= .46f || count_ < 2) {
            Reset(false);
            return {GrenadeGestureEvent::Cancel, {}, GrenadeCancelReason::ReturnToPouch};
        }
        const auto velocity = Velocity();
        const float recentTravel = (samples_[count_ - 1].position - samples_[0].position).length();
        // Opening a stationary hand, or a trigger edge, is NOT a throw. In
        // particular never publish Release with the zero velocity from the
        // failed 2026-11-18 trial. Require recent motion in any direction.
        if (velocity.length() < .8f || recentTravel < .06f) {
            Reset(false);
            return {GrenadeGestureEvent::Cancel, velocity, GrenadeCancelReason::NotThrowingMotion};
        }
        Reset(false);
        return {GrenadeGestureEvent::Release, velocity};
    }

private:
    struct Sample { uint64_t time = 0; player::Vec3 position; };
    static bool Finite(const player::Vec3& v) {
        return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
    }
    void Add(uint64_t now, const player::Vec3& hand) {
        if (count_ && now == samples_[count_ - 1].time) return; // Present/XInput may share one sample.
        while (count_ && now - samples_[0].time > 90) {
            for (size_t i = 1; i < count_; ++i) samples_[i - 1] = samples_[i];
            --count_;
        }
        if (count_ == samples_.size()) {
            for (size_t i = 1; i < count_; ++i) samples_[i - 1] = samples_[i];
            --count_;
        }
        samples_[count_++] = {now, hand};
    }
    player::Vec3 Velocity() const {
        // Least-squares velocity over recent measured positions, not the aim
        // ray/right controller, and without imposing an artificial forward lob.
        double meanT = 0;
        player::Vec3 mean;
        for (size_t i = 0; i < count_; ++i) {
            meanT += static_cast<double>(samples_[i].time - samples_[0].time) * 0.001;
            mean = mean + samples_[i].position;
        }
        meanT /= count_;
        mean = mean * (1.0f / static_cast<float>(count_));
        double variance = 0;
        player::Vec3 numerator;
        for (size_t i = 0; i < count_; ++i) {
            const double t = static_cast<double>(samples_[i].time - samples_[0].time) * 0.001 - meanT;
            variance += t * t;
            numerator = numerator + (samples_[i].position - mean) * static_cast<float>(t);
        }
        if (variance < 1.0e-6) return {};
        const auto velocity = numerator * static_cast<float>(1.0 / variance);
        const float speed = velocity.length();
        if (!Finite(velocity) || !std::isfinite(speed) || speed < 0.15f) return {};
        return velocity * (speed > 12.0f ? 12.0f / speed : 1.0f);
    }
    std::array<Sample, 32> samples_{};
    size_t count_ = 0;
    uint64_t grabbedAt_ = 0;
    bool wasDown_ = true, holding_ = false, hovering_ = false;
};

} // namespace bl1gotyvr::input
