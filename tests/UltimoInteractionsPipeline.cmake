# Candidate-only contract: invoked by the isolated preparation, not the active build.
set(reference "${SOURCE_DIR}/tests/ultimo_reference")
include("${SOURCE_DIR}/tests/NormalizeWorldCenter.cmake")
function(read_normalized path output)
    file(READ "${path}" source)
    string(REPLACE "\r\n" "\n" source "${source}")
    file(RELATIVE_PATH relative "${SOURCE_DIR}" "${path}")
    normalize_world_center("${relative}" "${source}" source)
    set(${output} "${source}" PARENT_SCOPE)
endfunction()
foreach(path IN ITEMS src/input/XRInput.cpp src/input/XRInput.hpp
        src/xr/MotionPairTiming.hpp src/player/TwoBoneIK.cpp
        src/player/PoseFrame.hpp src/input/AimHook.cpp)
    read_normalized("${SOURCE_DIR}/${path}" actual)
    read_normalized("${reference}/${path}" expected)
    if(NOT actual STREQUAL expected)
        message(FATAL_ERROR "ultimo reference changed: ${path}")
    endif()
endforeach()
function(compare_range actual expected first last label)
    foreach(which IN ITEMS actual expected)
        string(FIND "${${which}}" "${first}" begin)
        string(FIND "${${which}}" "${last}" end)
        if(begin LESS 0 OR end LESS_EQUAL begin)
            message(FATAL_ERROR "Missing reference anchors: ${label}")
        endif()
        math(EXPR length "${end} - ${begin}")
        string(SUBSTRING "${${which}}" ${begin} ${length} part)
        string(REGEX REPLACE "[ \t\r\n]+" "" ${which}_part "${part}")
    endforeach()
    if(NOT actual_part STREQUAL expected_part)
        message(FATAL_ERROR "Native ultimo path changed: ${label}")
    endif()
endfunction()
read_normalized("${SOURCE_DIR}/src/player/ArmIKSystem.cpp" arms)
read_normalized("${reference}/src/player/ArmIKSystem.cpp" old_arms)
# Only the new, separately tested left calibration prelude is removed here.
# The original right-hand, wrist/arm solve, lifecycle and replay stay compared.
string(FIND "${arms}" "        // LEFT_WRIST_BASIS_BEGIN:" left_begin)
string(FIND "${arms}" "        // LEFT_WRIST_BASIS_END\n" left_end)
if(left_begin LESS 0 OR left_end LESS left_begin)
    message(FATAL_ERROR "Missing reviewed left-only wrist basis boundaries")
endif()
string(LENGTH "        // LEFT_WRIST_BASIS_END\n" left_marker_length)
math(EXPR left_end "${left_end}+${left_marker_length}")
string(SUBSTRING "${arms}" 0 ${left_begin} left_prefix)
string(SUBSTRING "${arms}" ${left_end} -1 left_suffix)
set(arms "${left_prefix}${left_suffix}")
# Reviewed data-cache invalidation only; the animation/render lifecycle itself
# remains byte-equivalent after removing these explicit anchor reset additions.
string(REPLACE "            m_rig->gripAnchor = {}; // GRIP_ANCHOR_INVALIDATE: native calibration changed.\n" "" arms "${arms}")
string(REPLACE "            m_rig->gripAnchor = {}; // GRIP_ANCHOR_INVALIDATE: explicit rebuild/reset.\n" "" arms "${arms}")
# Remove only the reviewed grip additions before comparing the underlying
# accepted hook, target, replay and arm-solver paths. Never relax those ranges.
string(REPLACE "static void ApplySensorFingerPose(uintptr_t component, bool skipLeftObjectPose = false);"
    "static void ApplySensorFingerPose(uintptr_t component);" arms "${arms}")
string(REPLACE "static void ApplySensorFingerPose(uintptr_t component, bool skipLeftObjectPose) {"
    "static void ApplySensorFingerPose(uintptr_t component) {" arms "${arms}")
set(skip_replay "        const bool skipLeft = m_rig && m_rig->cachedGripApplied &&\n            m_rig->cachedPoseGeneration == renderGeneration && m_rig->cachedTargetGeneration == targetGeneration;\n")
string(REPLACE "${skip_replay}" "" arms "${arms}")
string(REPLACE "ApplySensorFingerPose(component, skipLeft);" "ApplySensorFingerPose(component);" arms "${arms}")
set(post_grip "    if (applied) {\n        AcquireSRWLockShared(&m_rigLock);\n        ReleaseSRWLockShared(&m_rigLock);\n        ApplySensorFingerPose(targetComponent, skipLeft);\n    }")
string(REPLACE "${post_grip}" "    if (applied)\n        ApplySensorFingerPose(targetComponent);" arms "${arms}")
string(FIND "${arms}" "    // NATURAL_GRIP_BEGIN:" grip_begin)
string(FIND "${arms}" "    // NATURAL_GRIP_END\n" grip_end)
if(grip_begin LESS 0 OR grip_end LESS grip_begin)
    message(FATAL_ERROR "Missing reviewed grip block boundaries")
endif()
string(LENGTH "    // NATURAL_GRIP_END\n" marker_length)
math(EXPR grip_end "${grip_end}+${marker_length}")
string(SUBSTRING "${arms}" 0 ${grip_begin} prefix)
string(SUBSTRING "${arms}" ${grip_end} -1 suffix)
set(arms "${prefix}${suffix}")
compare_range("${arms}" "${old_arms}" "void ArmIKSystem::StartDiscovery()"
    "void ArmIKSystem::SetEnabled(" "native animation hook/capture/lifecycle")
compare_range("${arms}" "${old_arms}" "uint64_t ArmIKSystem::UpdateTargets("
    "bool ArmIKSystem::GetRenderTrackingFrame(" "targets/hand transforms/render replay")
compare_range("${arms}" "${old_arms}" "bool ArmIKSystem::ApplyPostAnimation("
    "static void ApplySensorFingerPose(uintptr_t component) {" "post-animation preparation")
compare_range("${arms}" "${old_arms}" "bool ArmIKSystem::Apply("
    "    m_rig->cachedPoseGeneration = renderGeneration;" "IK solution")
read_normalized("${SOURCE_DIR}/src/xr/FrameLoop.cpp" frame)
read_normalized("${reference}/src/xr/FrameLoop.cpp" old_frame)
# Ignore only the diagnostic stamp and the data-only cosmetic pair notification.
foreach(extra IN ITEMS "    SteamPoseStamp steamPoseStamp = {};\n"
    ",\n        openXR.IsSteamRuntime() ? &steamPoseStamp : nullptr"
    "        m_activePair.steamPoseStamp = steamPoseStamp;\n"
    "    input::SetManualGrenadeRenderPhase(ticket.pairSerial, ticket.eye, true);\n")
    string(REPLACE "${extra}" "" frame "${frame}")
endforeach()
compare_range("${frame}" "${old_frame}" "bool FrameLoop::AcquireRenderTicket("
    "bool FrameLoop::StageMotionRenderTicket(" "controller sampling and pair acquisition")
foreach(path IN ITEMS src/input/XRInput.cpp src/input/XRInput.hpp
        src/player/ArmIKSystem.cpp src/player/ArmIKSystem.hpp
        src/camera/CameraHook.cpp src/camera/CameraHook.hpp src/xr/FrameLoop.cpp src/xr/FrameLoop.hpp)
    read_normalized("${SOURCE_DIR}/${path}" source)
    foreach(forbidden IN ITEMS "GetRenderSnapshot(" "TraceRenderHands(" "InstallHandRenderDataHook("
            "HookedBuildHandRenderData(" "HasPreparedMotionPair(" "[HandTiming]" "[HandPoseCPU]")
        string(FIND "${source}" "${forbidden}" found)
        if(NOT found EQUAL -1)
            message(FATAL_ERROR "Failed intervention restored: ${path}: ${forbidden}")
        endif()
    endforeach()
endforeach()
