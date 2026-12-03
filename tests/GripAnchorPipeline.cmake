# Candidate-only integration checks. Original lifecycle/IK ranges remain checked
# independently by UltimoInteractionsPipeline; accepted paths are hash-pinned.
file(READ "${SOURCE_DIR}/src/player/ArmIKSystem.cpp" arms)
string(REPLACE "\r\n" "\n" arms "${arms}")
foreach(required IN ITEMS
        "best.gripAnchor = m_rig->gripAnchor;"
        "m_rig->gripAnchor = {}; // GRIP_ANCHOR_INVALIDATE: native calibration changed."
        "m_rig->gripAnchor = {}; // GRIP_ANCHOR_INVALIDATE: explicit rebuild/reset."
        "m_rig->gripAnchor={}; // A failed new solve must not retain a previous successful anchor."
        "if(naturalGripApplied && gripGeometry.valid==2)"
        "m_rig->component,m_rig->skeletalMesh,m_rig->componentPose,heldGeometry.token"
        "input::TransportGrenadeGripAnchor(m_rig->gripAnchor,key,snapshot.rotation[0],"
        "correctedCenter=snapshot.position[0]+transported;"
        "samples<40" "now-lastMs>=250" "now-lastMs>=1000")
    string(FIND "${arms}" "${required}" found)
    if(found LESS 0)
        message(FATAL_ERROR "Missing guarded grip anchor integration: ${required}")
    endif()
endforeach()
string(FIND "${arms}" "m_rig->solvedGeneration = renderGeneration;" commit)
string(FIND "${arms}" "input::CaptureGrenadeGripAnchor(key,naturalGripCenterOffset" capture)
string(FIND "${arms}" "// Report only after a successful palette/cache commit." report)
if(commit LESS 0 OR capture LESS commit OR report LESS capture)
    message(FATAL_ERROR "Anchor must be captured only after successful palette commit")
endif()
