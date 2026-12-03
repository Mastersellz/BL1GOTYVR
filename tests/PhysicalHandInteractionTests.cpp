#include "../src/input/PhysicalHandInteractions.hpp"
#include "../src/input/GrenadeHandPose.hpp"
#include "../src/player/TrackingSpace.hpp"
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <string>

using namespace bl1gotyvr::input;
using bl1gotyvr::player::Vec3;
static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}

int main(int argc, char** argv) {
    try {
        const std::string which = argc == 2 ? argv[1] : "";
        if (which == "magazine") {
            Check(SeatedMagazineContact(true, 0.05f, false, false), "magazine not touchable without X");
            Check(SeatedMagazineHover(true, 0.09f, false, false), "idle magazine did not highlight");
            Check(!SeatedMagazineContact(true, 0.09f, false, false), "hover-only region stole body grip");
            Check(!SeatedMagazineContact(true, 0.16f, false, false), "receiver/foregrip stolen by broad radius");
            Check(!SeatedMagazineContact(true, 0.01f, true, false), "existing body grip was stolen");
            Check(!SeatedMagazineContact(false, 0.01f, false, false), "unvalidated fallback stole body grip");
            Check(!SeatedMagazineContact(true, 0.01f, false, true), "cooldown ignored");
            Check(!SeatedMagazineContact(true, std::numeric_limits<float>::quiet_NaN(), false, false), "nonfinite contact accepted");
            Check(SeatedMagazineContact(true, .075f, false, false) &&
                  !SeatedMagazineContact(true, .0751f, false, false), "7.5cm contact boundary changed");
            Check(SeatedMagazineHover(true, .095f, false, false) &&
                  !SeatedMagazineHover(true, .0951f, false, false), "9.5cm hover boundary changed");
            for (bool fresh : {false, true}) {
                const auto seated = fresh ? MagazineReleaseAction::SeatFresh : MagazineReleaseAction::SeatSame;
                for (float distance : {0.f, .075f, .30f, .35f}) {
                    Check(ResolveMagazineRelease(false, distance, fresh) == MagazineReleaseAction::Hold,
                          "magazine inserted before LT release");
                    Check(ResolveMagazineRelease(true, distance, fresh) == seated,
                          "same/fresh magazine insertion policy mixed ammunition paths");
                }
                for (float distance : {.3501f, 1.f, -1.f, std::numeric_limits<float>::infinity(),
                                       std::numeric_limits<float>::quiet_NaN()}) {
                    Check(ResolveMagazineRelease(true, distance, fresh) == MagazineReleaseAction::Drop,
                          "far/invalid release inserted a magazine");
                    Check(ResolveMagazineRelease(false, distance, fresh) == MagazineReleaseAction::Hold,
                          "carried magazine dropped without releasing LT");
                }
            }
        } else if (which == "pouches") {
            const Vec3 head{1, 2, 3}, forward{0, 0, -1}, up{0, 1, 0}, right{1, 0, 0};
            const auto ammo = HipPouch(head, forward, up, right, false);
            const auto grenade = HipPouch(head, forward, up, right, true);
            Check(std::fabs(ammo.y - grenade.y) < 0.0001f, "pouch height differs");
            Check(std::fabs(ammo.z - grenade.z) < 0.0001f, "pouch depth differs");
            Check(std::fabs((grenade.x - head.x) - (head.x - ammo.x)) < 0.0001f, "grenade is not on opposite hip");
            // Reproduce natural right-hip attempts, outside the old 16 cm
            // grenade sphere but well inside the accepted ammo reach envelope.
            const Vec3 hip{.32f, -.65f, .02f};
            const auto reach = MeasureGrenadePouchReach({.15f, -.54f, .16f}, hip, right);
            Check(reach.valid && reach.distance > .16f && reach.distance < .42f && reach.bodyRight > .06f,
                  "natural right-hip reach was not admitted");
            GrenadeGesture pickup;
            pickup.Reset(false);
            Check(pickup.Update(100, {.05f, -.45f, -.05f}, hip, true, true, true, false, &reach).event == GrenadeGestureEvent::Grab,
                  "aim reach must acquire while grip pose remains the throw sample");
            const auto center = MeasureGrenadePouchReach({0, -.65f, .02f}, hip, right);
            GrenadeGesture centerGesture;
            centerGesture.Reset(false);
            Check(center.distance < .42f && centerGesture.Update(100, {}, hip, true, true, true, false, &center).event == GrenadeGestureEvent::None,
                  "wide grenade pouch stole center/left body space");
            const auto leftReach = MeasureGrenadePouchReach({-.22f, -.57f, .10f}, hip, right);
            Check(leftReach.bodyRight < .06f, "left ammo pouch overlaps grenade acquisition");
            const auto invalid = MeasureGrenadePouchReach({}, hip, {});
            Check(!invalid.valid, "invalid body frame accepted");
        } else if (which == "grenade_edges") {
            GrenadeGesture gesture;
            const Vec3 pouch{};
            Check(gesture.Update(0, {}, pouch, true, true, true, false).event == GrenadeGestureEvent::None, "held startup trigger auto-grabbed");
            gesture.Update(10, {}, pouch, false, true, true, false);
            Check(gesture.Update(20, {}, pouch, true, true, true, false).event == GrenadeGestureEvent::Grab, "fresh pouch grab failed");
            Check(gesture.Update(30, {}, pouch, false, true, true, false).event == GrenadeGestureEvent::Cancel, "pouch release consumed grenade");
            Check(gesture.Update(40, {}, pouch, true, true, true, true).event == GrenadeGestureEvent::None, "body/magazine ownership ignored");
        } else if (which == "grenade_throw") {
            GrenadeGesture gesture;
            gesture.Reset(false);
            Check(gesture.Update(100, {}, {}, true, true, true, false).event == GrenadeGestureEvent::Grab, "grab failed");
            for (uint64_t t = 110; t < 300; t += 10)
                gesture.Update(t, {static_cast<float>(t - 100) * .003f, 0, 0}, {}, true, true, true, false);
            const auto result = gesture.Update(300, {.6f, 0, 0}, {}, false, true, true, false);
            Check(result.event == GrenadeGestureEvent::Release, "physical release did not throw");
            Check(std::fabs(result.velocity.x - 3.0f) < .001f && std::fabs(result.velocity.y) < .001f &&
                  std::fabs(result.velocity.z) < .001f, "throw did not follow measured hand velocity");
            Check(gesture.Update(310, {.4f, 0, 0}, {}, false, true, true, false).event == GrenadeGestureEvent::None, "release repeated");
            GrenadeGesture nearHip;
            nearHip.Reset(false);
            Check(nearHip.Update(100, {.35f, 0, 0}, {}, true, true, true, false).event == GrenadeGestureEvent::Grab,
                  "new pouch tolerance failed");
            for (uint64_t t = 110; t < 300; t += 10)
                nearHip.Update(t, {.35f, 0, 0}, {}, true, true, true, false);
            Check(nearHip.Update(300, {.35f, 0, 0}, {}, false, true, true, false).event == GrenadeGestureEvent::Cancel,
                  "release in newly admitted pouch region spent grenade");
        } else if (which == "grenade_safety") {
            for (bool trackingLoss : {false, true}) {
                GrenadeGesture gesture;
                gesture.Reset(false);
                gesture.Update(100, {}, {}, true, true, true, false);
                const auto result = gesture.Update(110, {10, 0, 0}, {}, false, !trackingLoss, true, false);
                Check(result.event == GrenadeGestureEvent::Cancel, "tracking jump/loss launched grenade");
            }
            GrenadeGesture stationary;
            stationary.Reset(false);
            stationary.Update(100, {}, {}, true, true, true, false);
            for (uint64_t t = 110; t <= 300; t += 10)
                stationary.Update(t, {static_cast<float>(t-100)*.003f, 0, 0}, {}, true, true, true, false);
            for (uint64_t t = 310; t < 600; t += 10)
                stationary.Update(t, {.6f, 0, 0}, {}, true, true, true, false);
            const auto openedHand = stationary.Update(600, {.6f, 0, 0}, {}, false, true, true, false);
            Check(openedHand.event == GrenadeGestureEvent::Cancel && openedHand.reason == GrenadeCancelReason::NotThrowingMotion,
                  "stationary release outside pouch reproduced the unintended zero-speed grenade launch");
            GrenadeGesture slow;
            slow.Reset(false);
            slow.Update(100, {}, {}, true, true, true, false);
            for (uint64_t t = 110; t < 1700; t += 10)
                slow.Update(t, {static_cast<float>(t-100)*.0005f, 0, 0}, {}, true, true, true, false);
            const auto slowRelease = slow.Update(1700, {.8f, 0, 0}, {}, false, true, true, false);
            Check(slowRelease.event == GrenadeGestureEvent::Cancel && slowRelease.reason == GrenadeCancelReason::NotThrowingMotion,
                  "slow pickup repositioning was treated as a deliberate throw");
            for (const Vec3 direction : {Vec3{1,0,0}, Vec3{-1,0,0}, Vec3{0,1,0}, Vec3{0,-1,0}, Vec3{0,0,1}, Vec3{0,0,-1}}) {
                GrenadeGesture motion;
                motion.Reset(false);
                motion.Update(100, {}, {}, true, true, true, false);
                for (uint64_t t = 110; t < 300; t += 10)
                    motion.Update(t, direction * (static_cast<float>(t-100)*.003f), {}, true, true, true, false);
                const auto released = motion.Update(300, direction * .6f, {}, false, true, true, false);
                Check(released.event == GrenadeGestureEvent::Release && (released.velocity-direction*3.f).length() < .001f,
                      "motion safety must preserve every measured throw direction");
            }
        } else if (which == "throw_space") {
            using namespace bl1gotyvr::player;
            Vec3 center;
            int32_t rotation[3] = {};
            Check(BuildGrenadeHandPose({100, 200, 300}, {1, 0, 0}, {0, 1, 0}, 100, center, rotation), "frozen hand pose rejected");
            Check((center - Vec3{100, 200, 300}).length() < .0001f, "already-solved palm was displaced toward controller X again");
            Check(rotation[0] == 0 && rotation[1] == 0 && rotation[2] == 16384, "wrist roll was discarded");
            Check(BuildGrenadeHandPose({100, 200, 300}, {0, 1, 0}, {0, 0, 1}, 100, center, rotation) &&
                  rotation[1] == 16384 && rotation[2] == 0, "hand yaw not preserved");
            Check(!BuildGrenadeHandPose({}, {1, 0, 0}, {1, 0, 0}, 100, center, rotation), "degenerate hand axes accepted");
            for (float yaw : {0.f, .8f, -2.1f}) for (float scale : {50.f, 100.f, 180.f}) {
                TrackingSpaceFrame frame{{1234, -300, 100}, {.2f, 1.6f, -.1f},
                    QuatFromAxisAngle({0, 1, 0}, .6f), yaw, scale, true};
                const Vec3 stage{.4f, 1.2f, -.3f};
                Vec3 world, recovered, velocity;
                Check(TrackingStageToWorld(frame, stage, world) && TrackingWorldToStage(frame, world, recovered), "throw origin mapping failed");
                Check((recovered - stage).length() < .0001f, "throw origin does not match tracked frame");
                Check(TrackingStageVectorToWorld(frame, {1, 2, -3}, velocity), "throw velocity rejected");
                Vec3 later;
                Check(TrackingStageToWorld(frame, stage + Vec3{1, 2, -3} * .01f, later), "later throw point rejected");
                Check(((later - world) * 100.f - velocity).length() < .03f, "velocity used camera origin/incorrect units");
            }
        } else if (which == "grenade_position") {
            using namespace bl1gotyvr::player;
            const Vec3 wrist{}, index{8, 3, 0}, pinky{8, -3, 0};
            Vec3 travel, center;
            Check(BuildGrenadePalmTravel(wrist, index, pinky, 100, travel), "valid wrist-to-knuckle travel rejected");
            Check((travel - Vec3{5.2f, 0, 0}).length() < .001f, "travel is not measured along the actual hand");
            // Reproduce the screenshot: model sits behind the wrist, fingers
            // extend in the opposite direction to the controller's forward.
            const Vec3 visible{-4, 1, 2};
            Check(AdjustGrenadePositionAlongPalm(visible, wrist, travel, 100, center), "position correction rejected");
            Check((center - Vec3{5.2f, 1, 2}).length() < .001f, "not moved toward fingers, or the visible perpendicular offset changed");
            const Vec3 corrected = center;
            for (float angle : {0.f, .8f, -2.2f}) for (float factor : {.5f, 1.f, 1.8f}) {
                const auto q = QuatFromAxisAngle(Vec3{1, 2, 3}.normalized(), angle);
                const Vec3 offset{1234, -567, 90};
                auto transform = [&](const Vec3& p) { return offset + RotateByQuat(q, p * factor); };
                Check(BuildGrenadePalmTravel(transform(wrist), transform(index), transform(pinky), 100*factor, travel),
                      "rotated/scaled wrist-to-palm travel rejected");
                Check(AdjustGrenadePositionAlongPalm(transform(visible), transform(wrist), travel, 100*factor, center) &&
                      (center-transform(corrected)).length() < .002f, "translation used skeletal world origin or ignored wrist roll/scale");
                const auto forward = RotateByQuat(q, {-1, 0, 0});
                const auto up = RotateByQuat(q, {0, 0, 1});
                int32_t before[3] = {}, after[3] = {};
                Vec3 serialized, oldCenter;
                Check(BuildGrenadeHandPose(transform(visible), forward, up, 100*factor, oldCenter, before) &&
                      BuildGrenadeHandPose(center, forward, up, 100*factor, serialized, after), "pose serialization failed");
                for (int axis = 0; axis < 3; ++axis)
                    Check(before[axis] == after[axis], "position fix changed the known-visible rotation");
                Check((serialized-center).length() < .001f, "serialization added a second wrist offset");
            }
            Check(!BuildGrenadePalmTravel({}, {8, 0, 0}, {9, 0, 0}, 100, travel), "implausible hand width accepted");
            Check(!BuildGrenadePalmTravel({}, index, pinky, 0, travel), "zero scale accepted");
            Check(!BuildGrenadePalmTravel({}, {80, 30, 0}, {80, -30, 0}, 100, travel), "implausible hand dimensions accepted");
            Check(!BuildGrenadePalmTravel({}, {std::numeric_limits<float>::quiet_NaN(), 3, 0}, pinky, 100, travel),
                  "nonfinite hand geometry accepted");
        } else if (which == "grenade_fallback") {
            const Vec3 visible{10, 20, 30};
            for (const Vec3 invalid : {Vec3{}, Vec3{100, 0, 0},
                    Vec3{std::numeric_limits<float>::quiet_NaN(), 0, 0}}) {
                Vec3 corrected;
                Check(!AdjustGrenadePositionAlongPalm(visible, {14, 20, 30}, invalid, 100, corrected),
                      "invalid/missing geometry produced a correction");
                Check((corrected-visible).length() == 0, "invalid geometry lost the visible baseline position");
            }
            Vec3 corrected;
            Check(!AdjustGrenadePositionAlongPalm(visible, {50, 20, 30}, {5, 0, 0}, 100, corrected) &&
                  (corrected-visible).length() == 0, "unbounded shift replaced the visible baseline");
        } else throw std::runtime_error("unknown case");
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "%s\n", error.what());
        return 1;
    }
}
