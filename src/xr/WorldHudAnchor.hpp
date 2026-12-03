#pragma once
#include <openxr/openxr.h>
#include <cmath>

namespace bl1gotyvr::xr {

// A LOCAL-space, upright frame latched once, never updated by head motion.
struct WorldHudAnchor {
    bool valid = false;
    XrPosef origin = {{0, 0, 0, 1}, {0, 0, 0}};

    bool Latch(const XrView views[2]) {
        if (valid) return true;
        if (!views) return false;
        double q[2][4] = {};
        XrVector3f center = {};
        for (int eye = 0; eye < 2; ++eye) {
            const auto& pose = views[eye].pose;
            if (!std::isfinite(pose.position.x) || !std::isfinite(pose.position.y) ||
                !std::isfinite(pose.position.z)) return false;
            q[eye][0] = pose.orientation.x; q[eye][1] = pose.orientation.y;
            q[eye][2] = pose.orientation.z; q[eye][3] = pose.orientation.w;
            double norm = 0;
            for (double value : q[eye]) norm += value * value;
            if (!std::isfinite(norm) || norm < 1.e-12) return false;
            for (double& value : q[eye]) value /= std::sqrt(norm);
        }
        center.x = float((double(views[0].pose.position.x) + views[1].pose.position.x) * .5);
        center.y = float((double(views[0].pose.position.y) + views[1].pose.position.y) * .5);
        center.z = float((double(views[0].pose.position.z) + views[1].pose.position.z) * .5);
        double dot = 0, head[4] = {}, norm = 0;
        for (int c = 0; c < 4; ++c) dot += q[0][c] * q[1][c];
        for (int c = 0; c < 4; ++c) {
            head[c] = q[0][c] + (dot < 0 ? -q[1][c] : q[1][c]);
            norm += head[c] * head[c];
        }
        if (!std::isfinite(norm) || norm < 1.e-12) return false;
        for (double& value : head) value /= std::sqrt(norm);
        const double forwardX = 2 * (head[0] * head[2] + head[3] * head[1]);
        const double forwardZ = 1 - 2 * (head[0] * head[0] + head[1] * head[1]);
        if (forwardX * forwardX + forwardZ * forwardZ < 1.e-8) return false;
        const double yaw = std::atan2(forwardX, forwardZ);
        origin = {{0, float(std::sin(yaw * .5)), 0, float(std::cos(yaw * .5))}, center};
        valid = true;
        return true;
    }

    bool Place(float distance, float horizontal, float vertical, XrPosef& output) const {
        if (!valid || !std::isfinite(distance) || distance <= 0 ||
            !std::isfinite(horizontal) || !std::isfinite(vertical)) return false;
        const float y = origin.orientation.y, w = origin.orientation.w;
        const float sine = 2 * y * w, cosine = 1 - 2 * y * y;
        output = origin;
        output.position.x += cosine * horizontal - sine * distance;
        output.position.y += vertical;
        output.position.z += -sine * horizontal - cosine * distance;
        return std::isfinite(output.position.x) && std::isfinite(output.position.y) &&
            std::isfinite(output.position.z);
    }
};

} // namespace bl1gotyvr::xr
