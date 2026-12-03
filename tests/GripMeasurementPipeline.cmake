# Logging must describe a committed palette, not a successful math evaluation
# that could later fail ownership checks or WriteMemory. No new hook is allowed.
file(READ "${SOURCE_DIR}/src/player/ArmIKSystem.cpp" arms)
string(FIND "${arms}" "bool ArmIKSystem::Apply(" start)
string(FIND "${arms}" "void ArmIKSystem::Restore()" end)
math(EXPR length "${end}-${start}")
string(SUBSTRING "${arms}" ${start} ${length} apply)
string(FIND "${apply}" "m_rig->cachedPose[bone] = output;" write)
string(FIND "${apply}" "m_rig->gripInputToken=gripGeometry.token;" input_token)
string(FIND "${apply}" "[NaturalGrip] Committed-pair fit:" report)
if(write LESS 0 OR input_token LESS write OR report LESS input_token)
    message(FATAL_ERROR "Grip diagnostic must follow successful palette/cache writes")
endif()
foreach(required IN ITEMS "natural_grip::ShouldReport(" "gripDiagnostic=fit.diagnostic;"
        "natural_grip::RejectReason::ComponentInverse" "const bool captureGripInput=reportGrip && fingerSchema"
        "[NaturalGripInput] token=%llu pair=%llu finger=%d joint=%d position="
        "natural_grip::ReasonName(gripDiagnostic.reason)")
    string(FIND "${apply}" "${required}" found)
    if(found LESS 0)
        message(FATAL_ERROR "Missing actionable/throttled grip diagnostic: ${required}")
    endif()
endforeach()
file(READ "${SOURCE_DIR}/src/player/NaturalGrip.hpp" solver)
foreach(required IN ITEMS "ext[i]>.22f*scale" "length>.09f*scale" "total>.24f*scale"
        "(center-input.visibleOffset).length()>.12f*scale" "center.length()>.28f*scale"
        "case RejectReason::FingerIntersection:" "case RejectReason::PalmSide:")
    string(FIND "${solver}" "${required}" found)
    if(found LESS 0)
        message(FATAL_ERROR "Diagnostic revision changed/lost a reviewed guard: ${required}")
    endif()
endforeach()
