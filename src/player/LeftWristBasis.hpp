#pragma once

#include "PoseFrame.hpp"
#include <array>

namespace bl1gotyvr::player {

struct LeftWristBasis {
    Quat correction;
    Vec3 forward, up, across;
    bool valid = false;
};

// Anatomical wrist basis, independent of the controller's startup orientation.
// The four points are index/middle/ring/pinky roots, not curled fingertips.
// Existing QuatLookAt/XrControllerToWorld convention: X forward, Y up, Z across.
// For the left palm, index->pinky is the positive across axis. Do not apply this
// ordering to a right hand or an unverified skeleton.
inline LeftWristBasis BuildLeftWristBasis(const float wrist[16],
    const std::array<Vec3, 4>& knuckles) {
    LeftWristBasis result;
    for (int i = 0; i < 16; ++i)
        if (!std::isfinite(wrist[i])) return result;
    if (std::fabs(wrist[3]) > .001f || std::fabs(wrist[7]) > .001f ||
        std::fabs(wrist[11]) > .001f || std::fabs(wrist[15] - 1.f) > .001f) return result;
    const float determinant = wrist[0]*(wrist[5]*wrist[10]-wrist[6]*wrist[9]) -
        wrist[4]*(wrist[1]*wrist[10]-wrist[2]*wrist[9]) +
        wrist[8]*(wrist[1]*wrist[6]-wrist[2]*wrist[5]);
    if (!std::isfinite(determinant) || determinant <= 1.e-8f) return result;
    std::array<Vec3, 4> local;
    Vec3 center;
    for (size_t i = 0; i < local.size(); ++i) {
        if (!InversePosePoint(wrist, knuckles[i], local[i])) return result;
        center = center + local[i] * .25f;
    }
    if (!std::isfinite(center.lengthSq()) || center.lengthSq() <= 1.e-8f) return result;
    const Vec3 forward = center.normalized();
    Vec3 across = local[3] - local[0];
    const float projection = across.x*forward.x + across.y*forward.y + across.z*forward.z;
    across = across - forward * projection;
    if (!std::isfinite(across.lengthSq()) || across.lengthSq() <= 1.e-8f) return result;
    across = across.normalized();
    const Vec3 up{across.y*forward.z-across.z*forward.y,
                  across.z*forward.x-across.x*forward.z,
                  across.x*forward.y-across.y*forward.x};
    if (!std::isfinite(up.lengthSq()) || up.lengthSq() < .99f) return result;
    const Quat anatomical = QuatLookAt(forward, up);
    const Quat correction = anatomical.conjugate();
    const Vec3 checkForward = RotateByQuat(correction, forward);
    const Vec3 checkUp = RotateByQuat(correction, up);
    if ((checkForward-Vec3{1,0,0}).length() > .001f ||
        (checkUp-Vec3{0,1,0}).length() > .001f) return result;
    result.correction = correction;
    result.forward = forward;
    result.up = up;
    result.across = across;
    result.valid = true;
    return result;
}

} // namespace bl1gotyvr::player
