file(READ "${SOURCE_DIR}/src/xr/FrameLoop.cpp" frame)
file(READ "${SOURCE_DIR}/src/xr/OpenXRContext.cpp" xr)
function(require_text content text label)
    string(FIND "${content}" "${text}" position)
    if(position EQUAL -1)
        message(FATAL_ERROR "Steam diagnostic contract: ${label}")
    endif()
endfunction()
require_text("${frame}" "openXR.IsSteamRuntime() ? &steamPoseStamp : nullptr"
    "VDXR must not acquire Steam-only pose metadata")
require_text("${xr}" "if (m_isSteamRuntime) {\n        LARGE_INTEGER sample;"
    "pose timestamp collection must remain Steam-only")
require_text("${frame}" "const bool diagnoseProjection = submitProjection && !frameLoop->m_steamTheaterActive;"
    "theater must not count as fresh stereo projections")
require_text("${frame}" "m_steamPublishedPair.publication = ++m_steamPublicationSerial;"
    "publication identity must not be inferred from pair serial")
require_text("${frame}" "m_steamPublishedPair.ticketViews[0] = ticket.views[leftSource];"
    "native diagnostic views must follow reverse-eye source selection")
require_text("${frame}" "m_steamPublishedPair.ticketViews[0] = steamCapturedPair.ticketViews[leftSource];"
    "AFR diagnostic views must follow reverse-eye source selection")
require_text("${frame}" "diagnostics.Window().attempts >= 180"
    "logging must be aggregated, not emitted on every frame")
# The non-Steam wait-worker branch must remain free of diagnostic work.
string(FIND "${frame}" "while (!frameLoop->m_waitWorkerStop.load" first_loop)
math(EXPR after_first "${first_loop} + 1")
string(SUBSTRING "${frame}" ${after_first} -1 rest)
string(FIND "${rest}" "while (!frameLoop->m_waitWorkerStop.load" inner_loop)
# The second outer loop belongs to VDXR/other runtimes (the Steam loop has no nested loop).
string(SUBSTRING "${rest}" ${inner_loop} -1 nonsteam)
string(FIND "${nonsteam}" "void FrameLoop::StartWaitWorker" end_worker)
string(SUBSTRING "${nonsteam}" 0 ${end_worker} nonsteam_worker)
if(nonsteam_worker MATCHES "SteamDiagnostic|SteamVRDiag|diagnostics\\.")
    message(FATAL_ERROR "Steam diagnostics leaked into the non-Steam wait worker")
endif()
