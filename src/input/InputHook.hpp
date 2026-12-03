#pragma once

#include <windows.h>
#include <openxr/openxr.h>
#include <atomic>
#include <cstdint>
#include "TurnController.hpp"
#include "MagazinePose.hpp"
#include "ManualReloadReadiness.hpp"
// LAUNCHER_NATIVE_HEADER_INCLUDE_BEGIN
#include "LauncherMagazineRuntime.hpp"
// LAUNCHER_NATIVE_HEADER_INCLUDE_END
#include "WeaponPosePolicy.hpp"
#include "PhysicalHandInteractions.hpp"
#include "ManualGrenadeBridge.hpp"
#include "../player/TrackingSpace.hpp"

namespace bl1gotyvr { namespace input {

struct ControllerState;

struct WeaponComponent {
    uintptr_t address = 0;
    int matrixOffset = 0;
    float savedMatrix[16] = {};
    float restPosition[3] = {};
    bool hasRestPosition = false;
    int hand = 0;  // 0=right, 1=left
    bool valid = false;
};

struct WeaponMountCacheEntry {
    uintptr_t pawn = 0;
    uintptr_t weapon = 0;
    uintptr_t component = 0;
    uintptr_t skeletalMesh = 0;
    float matrix[16] = {};
    float nativeMatrix[16] = {};
    float gripLocal[3] = {};
    int barrelAxis = 0;
    float barrelSign = 1.0f;
    bool gripValid = false;
    bool absolute = false;
    bool valid = false;
};

struct WeaponAimProfile {
    uint64_t stableKey = 0;
    uintptr_t pawn = 0;
    uintptr_t weapon = 0;
    uintptr_t component = 0;
    float pitch = 0.0f;
    float yaw = 0.0f;
    float roll = 0.0f;
    float offsetForward = 0.0f;
    float offsetRight = 0.0f;
    float offsetUp = 0.0f;
    char name[64] = {};
    bool persistent = false;
    bool valid = false;
};

class InputHook {
public:
    static InputHook& Instance();

    void Install();
    void UpdateState(XrTime displayTime);
    void Shutdown();
    double ConsumePendingTurn(uintptr_t controller, uintptr_t pawn);
    void DiscardPendingTurn();

    // Weapon motion
    void CacheWeaponComponent(int index, uintptr_t address, int matrixOffset);
    void SetCanonicalWeaponPose(const float controllerPosition[3],
                                const float controllerForward[3],
                                const float controllerUp[3],
                                const float cameraPosition[3],
                                const float cameraForward[3],
                                const float cameraUp[3]);
    void ClearCanonicalWeaponPose();
    void RequestMotionCalibrationReset();
    bool IsMotionControlsEnabled() const {
        return m_motionControlsEnabled.load(std::memory_order_acquire);
    }
    bool IsPhysicalMeleeAnimationSuppressed() const {
        return GetTickCount64() <
            m_physicalMeleeAnimationSuppressUntilMs.load(std::memory_order_acquire);
    }
    bool IsWeaponPoseActive() const {
        return m_weaponPoseActive.load(std::memory_order_acquire);
    }
    bool IsBerserkPunchMode() const {
        return m_berserkPunchMode.load(std::memory_order_acquire);
    }
    bool IsVrCrouchActive() const {
        return m_vrCrouchActive.load(std::memory_order_acquire) ||
            GetTickCount64() < m_vrCrouchTransitionUntilMs.load(std::memory_order_acquire);
    }
    bool ShouldUseNativeCrouchCamera() const {
        return m_nativeCrouchCameraActive.load(std::memory_order_acquire);
    }
    bool IsAimDotVisible() const;
    bool GetReloadHighlight(float worldOut[3], float* radiusMeters) const;
    bool GetWeaponClipWorldPosition(float out[3]) const;
    bool IsMagCarried() const;
    bool GetWeaponBarrelLocalDirection(float direction[3]);
    bool GetDrivenWeaponFrame(float position[3], float forward[3],
                              float up[3]) const;
    void SetWeaponGrabArmed(bool armed) {
        m_weaponGrabArmed.store(armed, std::memory_order_release);
    }
    bool IsWeaponGrabHeld() const {
        return m_weaponGrabHeld.load(std::memory_order_acquire);
    }
    void CancelWeaponGrab();
    bool GetActiveWeaponPoseTuning(float& pitch, float& yaw, float& roll,
                                   float& forward, float& right, float& up) const;
    void ApplyRightHand(int eye);
    void ApplyLeftHand(int eye);
    bool ReapplyWeaponPose(void* component);
    bool ReapplyWeaponPose();
    void Restore();

private:
    InputHook() = default;

    float ProcessTurn(float stick, bool vehicleMode, bool menuNavigation,
                      uintptr_t controller, uintptr_t pawn);
    void PollAimTuningKeys();
    bool UpdatePhysicalMelee(const ControllerState& controller, int hand,
                             uint64_t nowMs, bool fistMode);
    void ResetPhysicalMelee(int hand = -1);
    bool UpdateShotgunReloadSequence(const ControllerState controllers[2],
                                     bool xDown, bool usableTargeted,
                                     bool actionDown, bool squeezeDown,
                                     uint64_t nowMs);
    void ResetManualReload();
    bool UpdateManualGrenade(const ControllerState& left, uint64_t nowMs,
                              bool eligible, bool offhandBlocked);
    // True while the left hand is inside a mag-action zone (mag well or
    // pouch); the left trigger is captured for the grab during these phases.
    bool IsLeftGripCaptured() const { return m_shotgunReload.gripCaptured; }
    void ActivateWeaponAimProfile(uintptr_t pawn, uintptr_t weapon,
                                  const char* characterMeshName,
                                  const char* outerName, const char* meshName,
                                  uintptr_t component);
    bool SaveActiveAimProfile();
    void PressKey(int vk);
    void ReleaseKey(int vk);
    void ReleaseAllInput();

    bool m_installed = false;
    bool m_xinputActive = false;
    bool m_outputLive = false;
    HWND m_gameWindow = nullptr;
    unsigned int m_logCounter = 0;

    /* Previous input state */
    int m_prevTrigger = 0, m_prevButtonA = 0, m_prevVehicleAltFire = 0;
    int m_prevGrip = 0, m_prevW = 0, m_prevA = 0, m_prevS = 0, m_prevD = 0;
    int m_prevSprint = 0, m_prevJump = 0, m_prevMelee = 0;
    int m_prevCrouch = 0, m_prevUse = 0, m_prevReload = 0;
    int m_prevGrenade = 0, m_prevMenu = 0, m_prevEcho = 0;
    int m_prevDpadUp = 0, m_prevDpadDown = 0;
    int m_prevDpadLeft = 0, m_prevDpadRight = 0;
    int m_prevMenuUp = 0, m_prevMenuDown = 0;
    int m_prevWeaponCycle = 0;

    /* Analog/button filtering and Y chord */
    bool m_leftTriggerDown = false;
    bool m_leftTriggerWasDown = false;
    bool m_rightTriggerDown = false;
    bool m_leftGripDown = false;
    bool m_rightGripDown = false;
    bool m_yWasDown = false;
    bool m_yChordUsed = false;
    bool m_recenterChordLatched = false;
    uint64_t m_recenterChordStartedMs = 0;
    uint64_t m_yPressMs = 0;
    uint64_t m_yTapPulseUntilMs = 0;
    uint64_t m_physicalCrouchPulseUntilMs = 0;
    bool m_physicalCrouchGameState = false;
    bool m_manualCrouchDesired = false;
    bool m_rightStickWasDown = false;
    bool m_rightStickTurnSuppressed = false;
    std::atomic<bool> m_vrCrouchActive{false};
    std::atomic<bool> m_nativeCrouchCameraActive{false};
    std::atomic<uint64_t> m_vrCrouchTransitionUntilMs{0};

    /* Physical melee swing detectors, one per tracked hand. */
    struct PhysicalMeleeTracker {
        float previousTip[3] = {};
        float filteredSpeed = 0.0f;
        float travel = 0.0f;
        uint64_t previousSampleMs = 0;
        uint64_t belowThresholdSinceMs = 0;
        uint64_t pulseUntilMs = 0;
        uint64_t cooldownUntilMs = 0;
        bool tipValid = false;
        bool ready = true;
    };
    PhysicalMeleeTracker m_melee[2] = {};

    /* Manual reload: hover/grab the seated mag directly with LT, extract/drop, acquire a fresh
       mag at the left hip and release LT at the weapon to seat it. */
    struct ShotgunReloadSequencer {
        enum class Phase : uint8_t { Idle = 0, MagOut = 2, NeedMag, NewMag };
        Phase phase = Phase::Idle;
        uintptr_t weapon = 0;
        bool wellLatched = false;
        bool pouchLatched = false;
        bool gripWasDown = false;
        bool gripCaptured = false;
        bool wellAnchorValid = false;
        float wellAnchor[3] = {};
        float lastLeftPos[3] = {};
        uint64_t lastLeftPosMs = 0;
        bool flickArmed = true;
        bool spinWasActive = false;
        uint64_t lastSpinHapticMs = 0;
        uint64_t enteredPhaseMs = 0;
        uint64_t cooldownUntilMs = 0;
    };
    ShotgunReloadSequencer m_shotgunReload = {};
    GrenadeGesture m_grenadeGesture;
    uint64_t m_grenadeToken = 0;
    GrenadeCommand m_grenadeCommand;
    /* Visible mag: drives the weapon mesh b_clip bone from the render path. */
    struct MagHoldParams {
        int32_t mode = 0;   // Original path: 0=game, 1=carried, 2=thrown, 3=swing-out
        bool grabRotationValid = false;
        bool seatedValid = false;
        MagazinePoseKey seatedKey;
        uint64_t throwStartMs = 0;
        float throwOrigin[3] = {};
        float throwVelocity[3] = {};
        float grabHandRotation[9] = {};  // hand world rotation at grab (row-vector)
        float grabMagRotation[9] = {};   // mag world rotation at grab (row-vector)
        float seatedMatrix[16] = {};     // pristine component-space bone matrix
        float hammerCockedMatrix[16] = {};  // cached cocked hammer matrix
        // LAUNCHER_NATIVE_HOLD_FIELDS_BEGIN
        LauncherBranchCapture launcherCapture;
        float launcherThrowRotation[9]={};
        bool launcherThrowRotationValid=false;
        // LAUNCHER_NATIVE_HOLD_FIELDS_END
    };
    mutable SRWLOCK m_magHoldLock = SRWLOCK_INIT;
    SRWLOCK m_magPoseLock = SRWLOCK_INIT; // Serialize the original multi-thread callback path.
    MagHoldParams m_magHold = {};
    struct MagazinePoseView {
        MagazinePoseKey key;
        int matrixOffset = 0;
        uint64_t poseUpdatedMs = 0;
        float componentMatrix[16] = {};
        float boneMatrix[16] = {};
        // LAUNCHER_NATIVE_VIEW_FIELDS_BEGIN
        bool launcher=false;
        LauncherBranchCapture launcherCapture;
        // LAUNCHER_NATIVE_VIEW_FIELDS_END
    };
    bool ReadMagazinePose(MagazinePoseView& view, bool readBone = true, bool nativeLauncher = false) const;
    // LAUNCHER_NATIVE_METHODS_BEGIN
    LauncherPoseContext LauncherContext(const MagazinePoseView& view) const;
    bool RestoreLauncherNativeIdle(); // Caller holds m_magPoseLock; never materializes idle.
    bool TrySeatLauncherMagazine();
    bool TryPublishLauncherThrow(const float origin[3],const float velocity[3]);
    void ApplyLauncherForCallback(void* component);
    mutable LauncherMagazineRuntime m_launcherMagazine;
    // LAUNCHER_NATIVE_METHODS_END
    void RefreshManualReloadReadiness(bool eligible);
    ManualReloadReadiness m_reloadReadiness;
    bool PublishMagHold(int32_t mode, bool forceRestore = false);
    void PublishMagThrow(const float originWorld[3], const float velocityWorld[3]);
    bool ApplyMagBoneOverride();
    void RestoreMagBoneSeated();
    bool GetWeaponBoneWorld(int boneIndex, float out[3]) const;
    void CockRevolverHammer();
    bool ApplyRevolverIdleExtras();
    void TickHammerStrikeSampler(bool fireOutput, uint64_t nowMs);
    void PublishReloadHighlight(bool active, const float stage[3] = nullptr,
                                float radius = 0.0f);
    mutable SRWLOCK m_reloadHighlightLock = SRWLOCK_INIT;
    bool m_reloadHighlightActive = false;
    float m_reloadHighlightPosition[3] = {};
    float m_reloadHighlightRadius = 0.0f;
    std::atomic<bool> m_cylinderSpinning{false};
    std::atomic<bool> m_hammerCocked{false};
    std::atomic<uint64_t> m_spinLastMs{0};
    uint64_t m_fanFireUntilMs = 0;
    bool m_strikePrevFire = false;
    bool m_strikePending = false;
    uint64_t m_strikeT0Ms = 0;
    float m_strikePos0[3] = {};
    std::atomic<bool> m_berserkPunchMode{false};
    bool m_skillGripWasDown = false;
    uint64_t m_berserkActivationUntilMs = 0;
    std::atomic<uint64_t> m_physicalMeleeAnimationSuppressUntilMs{0};

    /* Turn system */
    TurnController m_turnController;
    TurnMailbox m_pendingTurn;
    SRWLOCK m_turnLock = SRWLOCK_INIT;
    int m_previousTurnMode = -1;
    LARGE_INTEGER m_perfFrequency = {};
    LARGE_INTEGER m_lastFrameTime = {};
    bool m_perfInitialized = false;

    /* Weapon motion */
    WeaponComponent m_components[7] = {};
    int m_componentCount = 0;
    unsigned int m_applyCalls = 0;
    float m_canonicalWeaponPosition[3] = {};
    float m_canonicalWeaponForward[3] = {1.0f, 0.0f, 0.0f};
    float m_canonicalWeaponUp[3] = {0.0f, 0.0f, 1.0f};
    float m_nativeCameraPosition[3] = {};
    float m_nativeCameraForward[3] = {1.0f, 0.0f, 0.0f};
    float m_nativeCameraUp[3] = {0.0f, 0.0f, 1.0f};
    bool m_canonicalWeaponPoseValid = false;
    std::atomic<bool> m_weaponPoseActive{false};
    float m_weaponMountMatrix[16] = {};
    float m_weaponNativeMatrix[16] = {};
    float m_weaponGripLocal[3] = {};
    bool m_weaponNativeMatrixValid = false;
    bool m_weaponGripValid = false;
    uintptr_t m_mountWeapon = 0;
    uintptr_t m_mountComponent = 0;
    uint64_t m_mountIdentityGeneration = 0;
    bool m_weaponMountValid = false;
    bool m_weaponMountAbsolute = false;
    bool m_weaponAttachmentDriven = false;
    int m_weaponBarrelAxis = 0;
    float m_weaponBarrelSign = 1.0f;
    static constexpr int kWeaponMountCacheCapacity = 16;
    WeaponMountCacheEntry m_weaponMountCache[kWeaponMountCacheCapacity] = {};
    int m_weaponMountCacheCursor = 0;
    uintptr_t m_lastDrivenWeapon = 0;
    uintptr_t m_lastDrivenComponent = 0;
    uint64_t m_lastWeaponRefreshGeneration = 0;
    uint64_t m_pendingWeaponIdentityGeneration = 0;
    uintptr_t m_pendingWeaponPawn = 0;
    uintptr_t m_pendingWeapon = 0;
    uintptr_t m_pendingWeaponComponent = 0;
    uint64_t m_weaponIdentityStableSinceMs = 0;
    uint64_t m_nextWeaponComponentScanMs = 0;
    mutable SRWLOCK m_weaponPoseWriteLock = SRWLOCK_INIT;
    uintptr_t m_renderWeaponComponent = 0;
    uintptr_t m_renderWeaponIdentity = 0;
    uintptr_t m_renderWeaponMesh = 0;
    int m_renderWeaponMatrixOffset = 0;
    float m_renderWeaponMatrix[16] = {};
    float m_renderWeaponGripPosition[3] = {};
    float m_renderWeaponForward[3] = {1.0f, 0.0f, 0.0f};
    float m_renderWeaponUp[3] = {0.0f, 0.0f, 1.0f};
    bool m_renderWeaponStampActive = false;
    uint64_t m_renderWeaponStampUpdatedMs = 0;
    float m_weaponBarrelLocalDirection[3] = {1.0f, 0.0f, 0.0f};
    bool m_weaponBarrelDirectionValid = false;
    std::atomic<uint64_t> m_postAnimationWeaponWrites{0};
    std::atomic<bool> m_weaponCalibrationResetRequested{false};
    std::atomic<bool> m_motionControlsEnabled{true};
    std::atomic<uint64_t> m_dotVisibleAtMs{0};
    std::atomic<bool> m_weaponGrabArmed{false};
    std::atomic<bool> m_weaponGrabHeld{false};
    std::atomic<bool> m_weaponGrabCancelRequested{false};
    bool m_weaponGrabLatched = false;

    /* Ballistic calibration */
    uint32_t m_aimTuningKeysDown = 0;
    uint64_t m_aimTuningNextRepeatMs[10] = {};
    bool m_weaponTuningPositionMode = false;
    int m_handTuningHand = 1;
    bool m_handTuningDirty = false;
    uint64_t m_handTuningLastChangedMs = 0;
    bool m_aimTuningDirty = false;
    float m_aimTrimPitch = 0.0f;
    float m_aimTrimYaw = 0.0f;
    float m_aimTrimRoll = 0.0f;
    float m_weaponOffsetForward = 0.0f;
    float m_weaponOffsetRight = 0.0f;
    float m_weaponOffsetUp = 0.0f;
    std::atomic<float> m_activeWeaponTrimPitch{0.0f};
    std::atomic<float> m_activeWeaponTrimYaw{0.0f};
    std::atomic<float> m_activeWeaponTrimRoll{0.0f};
    std::atomic<float> m_activeWeaponOffsetForward{0.0f};
    std::atomic<float> m_activeWeaponOffsetRight{0.0f};
    std::atomic<float> m_activeWeaponOffsetUp{0.0f};
    std::atomic<bool> m_activeWeaponTrimValid{false};
    float m_defaultAimTrimPitch = 0.0f;
    float m_defaultAimTrimYaw = 0.0f;
    static constexpr int kWeaponAimProfileCapacity = 64;
    WeaponAimProfile m_weaponAimProfiles[kWeaponAimProfileCapacity] = {};
    int m_weaponAimProfileCursor = 0;
    int m_activeWeaponAimProfile = -1;
};

}} // namespace bl1gotyvr::input
