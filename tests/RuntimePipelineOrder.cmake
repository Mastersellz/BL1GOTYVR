file(READ "${SOURCE_DIR}/src/xr/FrameLoop.cpp" frame)
file(READ "${SOURCE_DIR}/src/xr/OpenXRContext.cpp" xr)

function(require_text content text label)
    string(FIND "${content}" "${text}" position)
    if(position EQUAL -1)
        message(FATAL_ERROR "Runtime pipeline contract: ${label}")
    endif()
endfunction()

require_text("${frame}" "render::FullscreenStages fullscreenStages(context);"
    "world upload must isolate fullscreen shader stages")
require_text("${frame}" "worldSource = (bakeHud || hudQuadPrepared) ? nativeWorld : source;"
    "native snapshots require successful HUD placement, not just existence")
require_text("${frame}" "worldSource != source && (!leftOk || !rightOk) && !xr.NeedsRecovery()"
    "native HUD copy failure must fall back to the complete final image")
require_text("${frame}" "partial SteamVR native stereo upload"
    "a partial native upload cannot be replayed with old metadata")
require_text("${frame}" "m_submissionRightAimValid = ticket.rightAimValid;"
    "native stereo needs an in-eye dot fallback when quad layers are unavailable")
require_text("${xr}" "(ShouldSeparateHud() ? 3u : 2u)"
    "reticle must leave room for a separate HUD")
require_text("${frame}" "m_hudWorldValidated = valid;"
    "unsafe revalidation must revoke a previously trusted snapshot")
require_text("${frame}" "vehicleWorldSnapshot = worldPairValidated &&"
    "vehicle projections cannot bypass snapshot validation")
require_text("${frame}" "OpenXRContext::Instance().IsSteamRuntime(), m_hudWorldValidated,"
    "HUD confidence retention requires SteamVR and an already validated capture")
require_text("${frame}" "const bool valid = measuredValid || steamRetained;"
    "retain the original validity rule for VDXR and initial validation")
