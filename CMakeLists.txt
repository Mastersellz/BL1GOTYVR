cmake_minimum_required(VERSION 3.24)
project(BL1GOTYVR VERSION 0.5.7.6 LANGUAGES CXX ASM_MASM)

if(NOT WIN32)
    message(FATAL_ERROR "BL1GOTYVR is Windows-only")
endif()

if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "BorderlandsGOTY.exe is 64-bit. Configure with -A x64")
endif()

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreadedDLL")

# Deterministic identity for this source snapshot, including local edits. No
# wall-clock timestamp: reconfiguring identical inputs keeps the same identity.
file(GLOB_RECURSE BL1GOTYVR_IDENTITY_INPUTS CONFIGURE_DEPENDS
    RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}"
    "src/*.cpp" "src/*.hpp" "src/*.h" "src/*.asm" "src/*.def"
    "configurator/*.cpp" "configurator/*.hpp" "injector/*.cpp" "cmake/*.in")
list(APPEND BL1GOTYVR_IDENTITY_INPUTS "CMakeLists.txt" "build.bat")
list(SORT BL1GOTYVR_IDENTITY_INPUTS)
set(BL1GOTYVR_SOURCE_MANIFEST "")
foreach(input IN LISTS BL1GOTYVR_IDENTITY_INPUTS)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${CMAKE_CURRENT_SOURCE_DIR}/${input}")
    file(SHA256 "${CMAKE_CURRENT_SOURCE_DIR}/${input}" input_hash)
    string(APPEND BL1GOTYVR_SOURCE_MANIFEST "${input}:${input_hash}\n")
endforeach()
string(SHA256 BL1GOTYVR_SOURCE_SHA256 "${BL1GOTYVR_SOURCE_MANIFEST}")
string(SUBSTRING "${BL1GOTYVR_SOURCE_SHA256}" 0 12 BL1GOTYVR_SOURCE_ID)
set(BL1GOTYVR_GIT_REVISION "unknown")
find_package(Git QUIET)
if(Git_FOUND)
    execute_process(COMMAND "${GIT_EXECUTABLE}" rev-parse --short=12 HEAD
        WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
        OUTPUT_VARIABLE git_revision OUTPUT_STRIP_TRAILING_WHITESPACE
        ERROR_QUIET RESULT_VARIABLE git_result)
    if(git_result EQUAL 0)
        set(BL1GOTYVR_GIT_REVISION "${git_revision}")
    endif()
endif()
configure_file(cmake/BuildInfo.hpp.in generated/BuildInfo.hpp @ONLY)
configure_file(cmake/build-info.json.in build-info.json @ONLY)

include(FetchContent)

# OpenXR SDK
set(BUILD_API_LAYERS OFF CACHE BOOL "" FORCE)
set(BUILD_CONFORMANCE_TESTS OFF CACHE BOOL "" FORCE)
set(BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(BUILD_LOADER ON CACHE BOOL "" FORCE)
set(DYNAMIC_LOADER OFF CACHE BOOL "" FORCE)
FetchContent_Declare(
    OpenXR
    GIT_REPOSITORY https://github.com/KhronosGroup/OpenXR-SDK.git
    GIT_TAG release-1.1.58
    GIT_SHALLOW TRUE
)
FetchContent_MakeAvailable(OpenXR)

# MinHook
FetchContent_Declare(
    MinHook
    GIT_REPOSITORY https://github.com/TsudaKageyu/minhook.git
    GIT_TAG v1.3.4
    GIT_SHALLOW TRUE
)
FetchContent_MakeAvailable(MinHook)

# Dear ImGui for the in-game F10 tuning overlay.
FetchContent_Declare(
    ImGui
    GIT_REPOSITORY https://github.com/ocornut/imgui.git
    GIT_TAG v1.91.8
    GIT_SHALLOW TRUE
)
FetchContent_MakeAvailable(ImGui)
add_library(bl1gotyvr_imgui STATIC
    ${imgui_SOURCE_DIR}/imgui.cpp
    ${imgui_SOURCE_DIR}/imgui_draw.cpp
    ${imgui_SOURCE_DIR}/imgui_tables.cpp
    ${imgui_SOURCE_DIR}/imgui_widgets.cpp
    ${imgui_SOURCE_DIR}/backends/imgui_impl_win32.cpp
    ${imgui_SOURCE_DIR}/backends/imgui_impl_dx11.cpp)
target_include_directories(bl1gotyvr_imgui PUBLIC
    ${imgui_SOURCE_DIR}
    ${imgui_SOURCE_DIR}/backends)
target_compile_definitions(bl1gotyvr_imgui PRIVATE
    WIN32_LEAN_AND_MEAN NOMINMAX IMGUI_IMPL_WIN32_DISABLE_GAMEPAD)
target_link_libraries(bl1gotyvr_imgui PRIVATE d3d11 imm32)

# Main VR mod DLL
add_library(BL1GOTYVR SHARED
    src/core/VRMod.cpp
    src/core/CommandSystem.cpp
    src/d3d11/D3D11Hooks.cpp
    src/d3d11/ScopePixelDiagnostic.cpp
    src/d3d11/ScopeDeferredObserver.cpp
    src/display/DisplayHooks.cpp
    src/camera/CameraHook.cpp
    src/camera/PauseMenuStateBridge.cpp
    src/camera/UE3Scanner.cpp
    src/camera/SignatureScanner.cpp
    src/stereo/StereoRenderer.cpp
    src/stereo/EyeManager.cpp
    src/xr/OpenXRContext.cpp
    src/xr/FrameLoop.cpp
    src/input/InputHook.cpp
    src/input/LauncherRuntimeReader.cpp
    src/input/LauncherMagazineRuntime.cpp
    src/input/ManualGrenadeBridge.cpp
    src/input/XRInput.cpp
    src/input/XInputBridge.cpp
    src/input/AimHook.cpp
    src/input/WeaponAimSystem.cpp
    src/player/TwoBoneIK.cpp
    src/player/ArmIKSystem.cpp
    src/player/RoomScaleBody.cpp
    src/render/HudBlitter.cpp
    src/ui/Overlay.cpp
    src/config/Config.cpp
    src/hook/MinHookWrapper.cpp)

target_include_directories(BL1GOTYVR PRIVATE src include "${CMAKE_CURRENT_BINARY_DIR}/generated")
target_link_libraries(BL1GOTYVR PRIVATE minhook openxr_loader bl1gotyvr_imgui
    d3d11 dxgi dxguid d3dcompiler gdi32 imm32)
target_compile_definitions(BL1GOTYVR PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
set_property(TARGET BL1GOTYVR PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE TRUE)

# Automatic loader placed beside BorderlandsGOTY.exe. It forwards DXGI to
# System32 and loads BL1GOTYVR.dll before the game's first DXGI factory call.
add_library(dxgi_proxy SHARED
    src/dxgi_proxy.cpp
    src/dxgi_proxy_stubs.asm
    src/dxgi_proxy.def)
set_target_properties(dxgi_proxy PROPERTIES
    OUTPUT_NAME "dxgi"
    ARCHIVE_OUTPUT_NAME "dxgi_proxy")
target_compile_definitions(dxgi_proxy PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)

# Injector
add_executable(injector injector/main.cpp)
target_compile_definitions(injector PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_link_libraries(injector PRIVATE shell32)

# Standalone diagnostic used to inspect an unmodified DXGI Present prologue.
add_executable(clean_present tools/clean_present.cpp)
target_compile_definitions(clean_present PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_link_libraries(clean_present PRIVATE d3d11 dxgi)

# Native configuration utility. It writes BL1GOTYVR.ini beside the executable.
add_executable(BL1GOTYVRConfig WIN32 configurator/main.cpp configurator/Settings.cpp)
target_compile_definitions(BL1GOTYVRConfig PRIVATE
    WIN32_LEAN_AND_MEAN
    NOMINMAX
    _CRT_SECURE_NO_WARNINGS)
target_link_libraries(BL1GOTYVRConfig PRIVATE shell32)

option(BL1GOTYVR_BUILD_RENDER_TESTS "Build standalone D3D11 HUD regression tests" OFF)
option(BL1GOTYVR_BUILD_CORE_TESTS "Build standalone configuration and math regression tests" OFF)
if(BL1GOTYVR_BUILD_RENDER_TESTS OR BL1GOTYVR_BUILD_CORE_TESTS)
    enable_testing()
endif()
if(BL1GOTYVR_BUILD_CORE_TESTS)
    find_package(Python3 COMPONENTS Interpreter REQUIRED)
    add_test(NAME physical_grenade_sdk COMMAND "${Python3_EXECUTABLE}" -m unittest discover
        -s "${CMAKE_CURRENT_SOURCE_DIR}/experiments/physical_grenades" -p "test_sdk*.py")
    add_test(NAME accepted_interactions_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/AcceptedInteractionsPipeline.cmake")
    add_executable(stable_world_center_tests tests/StableWorldCenterTests.cpp)
    target_include_directories(stable_world_center_tests PRIVATE "${openxr_SOURCE_DIR}/include")
    foreach(case IN ITEMS center continuity submission safety)
        add_test(NAME stable_world_${case} COMMAND stable_world_center_tests ${case})
    endforeach()
    # Compile selected ACTUAL production code against fake events/identity/locks.
    file(READ "${CMAKE_CURRENT_SOURCE_DIR}/src/camera/CameraHook.cpp" world_camera)
    file(READ "${CMAKE_CURRENT_SOURCE_DIR}/src/xr/OpenXRContext.cpp" world_xr)
    function(extract_world_block source first last name)
        string(FIND "${source}" "${first}" begin)
        string(FIND "${source}" "${last}" end)
        if(begin LESS 0 OR end LESS begin)
            message(FATAL_ERROR "Missing actual world-center source boundaries: ${name}")
        endif()
        math(EXPR length "${end}-${begin}")
        string(SUBSTRING "${source}" ${begin} ${length} block)
        file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/generated/${name}.inc" "${block}")
    endfunction()
    extract_world_block("${world_camera}" "            const bool centerRequested="
        "            const float inverseReference[4]" WorldCenterCapture)
    extract_world_block("${world_camera}" "bool GetPoseReference(" "void SuppressRecoilTick(" WorldCenterGetReference)
    extract_world_block("${world_xr}" "bool OpenXRContext::TrackingPoseToStable(" "bool OpenXRContext::LocalFromStableAt(" WorldCenterToStable)
    extract_world_block("${world_xr}" "bool OpenXRContext::LocalFromStableAt(" "XrResult OpenXRContext::CheckResult(" WorldCenterToLocal)
    extract_world_block("${world_xr}" "            if (changed.session==m_session"
        "            continue;\n        }\n        if (event.type != XR_TYPE_EVENT_DATA_SESSION_STATE_CHANGED)" WorldCenterEvent)
    add_executable(world_center_runtime_tests tests/WorldCenterRuntimeTests.cpp)
    target_include_directories(world_center_runtime_tests PRIVATE "${openxr_SOURCE_DIR}/include" "${CMAKE_CURRENT_BINARY_DIR}/generated")
    add_test(NAME stable_world_actual_runtime COMMAND world_center_runtime_tests)
    add_test(NAME stable_world_source_preservation COMMAND "${Python3_EXECUTABLE}" -m unittest discover
        -s "${CMAKE_CURRENT_SOURCE_DIR}/tests" -p "test_world_center_preservation.py")
    if(MSVC)
        target_compile_options(stable_world_center_tests PRIVATE /W4 /WX)
        target_compile_options(world_center_runtime_tests PRIVATE /W4 /WX)
    endif()
    add_executable(config_tests tests/ConfigTests.cpp
        src/config/Config.cpp configurator/Settings.cpp
        src/player/TwoBoneIK.cpp src/player/RoomScaleBody.cpp)
    target_compile_definitions(config_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    foreach(case IN ITEMS stereo_reload field_validation atomic_save write_failure config_clamps math world_hud baked_hud manual_grenades)
        add_test(NAME config_${case} COMMAND config_tests ${case})
    endforeach()
    add_executable(turn_tests tests/TurnControllerTests.cpp)
    add_executable(manual_reload_guard_tests tests/ManualReloadGuardTests.cpp)
    add_executable(manual_reload_readiness_tests tests/ManualReloadReadinessTests.cpp src/player/TwoBoneIK.cpp)
    file(READ "${CMAKE_CURRENT_SOURCE_DIR}/src/input/InputHook.cpp" seating_source)
    string(FIND "${seating_source}" "    auto seatMag = [&](bool freshMagazine) {" seating_begin)
    string(FIND "${seating_source}" "    switch (seq.phase) {" seating_end)
    if(seating_begin LESS 0 OR seating_end LESS seating_begin)
        message(FATAL_ERROR "Manual-only runtime seating policy unavailable for tests")
    endif()
    math(EXPR seating_length "${seating_end}-${seating_begin}")
    string(SUBSTRING "${seating_source}" ${seating_begin} ${seating_length} seating_body)
    file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/generated/ManualOnlySeating.inc" "${seating_body}")
    add_executable(manual_only_seating_tests tests/ManualOnlySeatingTests.cpp)
    target_include_directories(manual_only_seating_tests PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/generated")
    add_test(NAME manual_only_seating COMMAND manual_only_seating_tests)
    add_executable(left_wrist_basis_tests tests/LeftWristBasisTests.cpp src/player/TwoBoneIK.cpp)
    add_test(NAME left_wrist_anatomical_basis COMMAND left_wrist_basis_tests)
    add_executable(launcher_magazine_branch_tests tests/LauncherMagazineBranchTests.cpp src/player/TwoBoneIK.cpp)
    set_target_properties(launcher_magazine_branch_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME launcher_magazine_branch COMMAND launcher_magazine_branch_tests
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/launcher-mag1-cpu.txt")
    add_executable(launcher_native_reference_tests tests/LauncherNativeReferenceTests.cpp)
    set_target_properties(launcher_native_reference_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME launcher_native_reference COMMAND launcher_native_reference_tests
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/launcher-native-pair-14116.txt")
    add_executable(launcher_branch_write_tests tests/LauncherBranchWriteTests.cpp)
    set_target_properties(launcher_branch_write_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME launcher_branch_write COMMAND launcher_branch_write_tests)
    add_executable(launcher_runtime_reader_tests tests/LauncherRuntimeReaderTests.cpp)
    add_executable(launcher_magazine_runtime_tests tests/LauncherMagazineRuntimeTests.cpp
        src/input/LauncherMagazineRuntime.cpp src/input/LauncherRuntimeReader.cpp)
    foreach(target IN ITEMS launcher_runtime_reader_tests launcher_magazine_runtime_tests)
        target_include_directories(${target} PRIVATE "${openxr_SOURCE_DIR}/include")
        target_compile_definitions(${target} PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
        set_target_properties(${target} PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    endforeach()
    add_test(NAME launcher_runtime_reader COMMAND launcher_runtime_reader_tests)
    add_test(NAME launcher_magazine_runtime COMMAND launcher_magazine_runtime_tests
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/launcher-native-pair-14116.txt")
    add_test(NAME launcher_owned_readiness COMMAND "${Python3_EXECUTABLE}" -m unittest discover
        -s "${CMAKE_CURRENT_SOURCE_DIR}/tests" -p "test_launcher_owned_readiness.py")
    add_test(NAME manual_only_reload_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/ManualOnlyReloadPipeline.cmake")
    target_compile_definitions(manual_reload_readiness_tests PRIVATE NOMINMAX)
    foreach(case IN ITEMS matrix freshness identity sequence)
        add_test(NAME manual_reload_readiness_${case} COMMAND manual_reload_readiness_tests ${case})
    endforeach()
    add_test(NAME reload_readiness_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/ReloadReadinessPipeline.cmake")
    set_target_properties(manual_reload_guard_tests PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME manual_reload_guard COMMAND manual_reload_guard_tests)
    add_executable(pause_menu_tests tests/PauseMenuPolicyTests.cpp)
    add_executable(pause_menu_bridge_tests tests/PauseMenuBridgeTests.cpp src/camera/PauseMenuStateBridge.cpp)
    target_compile_definitions(pause_menu_bridge_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    set_target_properties(pause_menu_bridge_tests PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME pause_menu_bridge COMMAND pause_menu_bridge_tests)
    target_include_directories(pause_menu_tests PRIVATE "${openxr_SOURCE_DIR}/include")
    target_compile_definitions(pause_menu_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    set_target_properties(pause_menu_tests PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    foreach(case IN ITEMS reflection transitions observations trace)
        add_test(NAME pause_menu_${case} COMMAND pause_menu_tests ${case})
    endforeach()
    add_test(NAME pause_menu_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/PauseMenuPipeline.cmake")
    add_executable(physical_hand_tests tests/PhysicalHandInteractionTests.cpp src/player/TwoBoneIK.cpp)
    set_target_properties(physical_hand_tests PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    foreach(case IN ITEMS magazine pouches grenade_edges grenade_throw grenade_safety throw_space grenade_position grenade_fallback)
        add_test(NAME physical_hand_${case} COMMAND physical_hand_tests ${case})
    endforeach()
    add_executable(manual_grenade_bridge_tests tests/ManualGrenadeBridgeTests.cpp src/input/ManualGrenadeBridge.cpp)
    add_executable(natural_grip_tests tests/NaturalGripTests.cpp src/player/TwoBoneIK.cpp)
    add_executable(grenade_grip_anchor_tests tests/GrenadeGripAnchorTests.cpp src/player/TwoBoneIK.cpp)
    target_compile_definitions(grenade_grip_anchor_tests PRIVATE NOMINMAX)
    add_test(NAME grenade_grip_anchor COMMAND grenade_grip_anchor_tests)
    add_test(NAME grip_anchor_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/GripAnchorPipeline.cmake")
    add_executable(captured_grip_contact_tests tests/CapturedGripContactTests.cpp src/player/TwoBoneIK.cpp)
    target_compile_definitions(captured_grip_contact_tests PRIVATE NOMINMAX)
    foreach(token IN ITEMS 1 2)
        add_test(NAME captured_grip_contact_${token} COMMAND captured_grip_contact_tests
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/grip_captures/token-${token}.txt")
    endforeach()
    target_compile_definitions(natural_grip_tests PRIVATE NOMINMAX)
    set_target_properties(natural_grip_tests PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    foreach(case IN ITEMS contact invariance safety diagnostics)
        add_test(NAME natural_grip_${case} COMMAND natural_grip_tests ${case})
    endforeach()
    add_test(NAME grip_measurement_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/GripMeasurementPipeline.cmake")
    target_compile_definitions(manual_grenade_bridge_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    set_target_properties(manual_grenade_bridge_tests PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME manual_grenade_bridge COMMAND manual_grenade_bridge_tests)
    add_test(NAME physical_hand_pipeline COMMAND "${CMAKE_COMMAND}" "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/PhysicalHandPipeline.cmake")
    add_executable(world_hud_anchor_tests tests/WorldHudAnchorTests.cpp)
    target_include_directories(world_hud_anchor_tests PRIVATE "${openxr_SOURCE_DIR}/include")
    foreach(case IN ITEMS fixed upright safety)
        add_test(NAME world_hud_${case} COMMAND world_hud_anchor_tests ${case})
    endforeach()
    add_executable(steam_diagnostic_tests tests/SteamFrameDiagnosticTests.cpp)
    add_executable(steam_hud_validation_tests tests/SteamHudValidationTests.cpp)
    foreach(case IN ITEMS recorded safety runtime)
        add_test(NAME steam_hud_${case} COMMAND steam_hud_validation_tests ${case})
    endforeach()
    target_include_directories(steam_diagnostic_tests PRIVATE "${openxr_SOURCE_DIR}/include")
    foreach(case IN ITEMS cadence clocks poses)
        add_test(NAME steam_diagnostic_${case} COMMAND steam_diagnostic_tests ${case})
    endforeach()
    add_test(NAME steam_diagnostic_wiring COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/SteamDiagnosticWiring.cmake")
    foreach(case IN ITEMS smooth snap safety queue rotator)
        add_test(NAME turn_${case} COMMAND turn_tests ${case})
    endforeach()
    add_executable(pose_frame_tests tests/PoseFrameTests.cpp)
    add_executable(view_anchor_tests tests/ViewAnchorTests.cpp)
    add_test(NAME view_anchor_walking COMMAND view_anchor_tests)
    add_executable(motion_pair_tests tests/MotionPairTests.cpp)
    add_executable(camera_pose_tests tests/CameraPosePolicyTests.cpp)
    add_executable(manual_reload_tests tests/ManualReloadTests.cpp src/player/TwoBoneIK.cpp)
    foreach(case IN ITEMS affine tracking identity grip projection capture owner families binding_cache)
        add_test(NAME manual_reload_${case} COMMAND manual_reload_tests ${case})
    endforeach()
    add_test(NAME manual_reload_pipeline COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/ReloadPipelineOrder.cmake")
    foreach(case IN ITEMS reference recoil thread rotation stereo)
        add_test(NAME camera_pose_${case} COMMAND camera_pose_tests ${case})
    endforeach()
    foreach(case IN ITEMS acquire stage)
        add_test(NAME motion_pair_${case} COMMAND motion_pair_tests ${case})
    endforeach()
    foreach(case IN ITEMS inverse replay invalid)
        add_test(NAME pose_${case} COMMAND pose_frame_tests ${case})
    endforeach()
    add_test(NAME pose_pipeline_order COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/PosePipelineOrder.cmake")
    add_test(NAME ultimo_interactions_pipeline COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/UltimoInteractionsPipeline.cmake")
    set_target_properties(config_tests turn_tests world_hud_anchor_tests steam_diagnostic_tests steam_hud_validation_tests pose_frame_tests view_anchor_tests motion_pair_tests camera_pose_tests manual_reload_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
endif()
if(BL1GOTYVR_BUILD_RENDER_TESTS)
    add_executable(dxgi_factory_tests tests/DxgiFactoryCompatibilityTests.cpp)
    target_compile_definitions(dxgi_factory_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    target_link_libraries(dxgi_factory_tests PRIVATE d3d11 dxgi)
    # Never run DXGI tests beside the proxy DLL or load the user's game/mod.
    set_target_properties(dxgi_factory_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    foreach(case IN ITEMS forwarding interfaces sharing)
        add_test(NAME dxgi_factory_${case} COMMAND dxgi_factory_tests ${case})
    endforeach()
    add_test(NAME dxgi_factory_pipeline COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/DxgiFactoryPipeline.cmake")
    # Link the real context against a deterministic fake runtime, not the
    # loader: these tests must never initialize the user's OpenXR runtime.
    add_executable(openxr_runtime_tests tests/OpenXRRuntimeTests.cpp
        src/xr/OpenXRContext.cpp src/render/HudBlitter.cpp)
    target_include_directories(openxr_runtime_tests PRIVATE "${openxr_SOURCE_DIR}/include")
    target_compile_definitions(openxr_runtime_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    target_link_libraries(openxr_runtime_tests PRIVATE d3d11 dxgi d3dcompiler advapi32)
    set_target_properties(openxr_runtime_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    foreach(case IN ITEMS steam vdxr layers loss formats other other_layers hud_policy world_hud world_hud_layers baked_hud baked_hud_layers baked_hud_single)
        add_test(NAME openxr_${case} COMMAND openxr_runtime_tests ${case})
    endforeach()
    add_test(NAME steam_final_frame_pipeline COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/SteamFinalFramePipeline.cmake")
    add_test(NAME runtime_pipeline_order COMMAND "${CMAKE_COMMAND}"
        "-DSOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/RuntimePipelineOrder.cmake")
    add_executable(hud_render_tests tests/HudBlitterTests.cpp src/render/HudBlitter.cpp)
    target_compile_definitions(hud_render_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    target_link_libraries(hud_render_tests PRIVATE d3d11 dxgi d3dcompiler)
    # Never run a DXGI test beside our proxy: Windows would load the mod and
    # apply game configuration changes inside the test process.
    set_target_properties(hud_render_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    add_test(NAME hud_render_tests COMMAND hud_render_tests)
    add_executable(scope_pixel_tests tests/ScopePixelDiagnosticTests.cpp
        src/d3d11/ScopePixelDiagnostic.cpp src/d3d11/ScopeDeferredObserver.cpp)
    target_compile_definitions(scope_pixel_tests PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    target_link_libraries(scope_pixel_tests PRIVATE d3d11 dxgi)
    # Isolated WARP only: never loads the game/proxy/OpenXR runtime.
    set_target_properties(scope_pixel_tests PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    foreach(case IN ITEMS off timeout identity wrong_extent deferred device rgba bgra rgba_typeless bgra_typeless rgba_srgb bgra_srgb deferred_observer)
        add_test(NAME scope_pixel_${case} COMMAND scope_pixel_tests ${case})
    endforeach()
endif()
