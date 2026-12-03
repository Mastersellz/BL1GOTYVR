#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>

namespace bl1gotyvr::camera {

// Capture heading, NOT head tilt. A downward glance at startup must never tilt
// the world's gravity or change the axes used by positional 6DoF and hands.
inline bool UprightReference(const float position[3],const float rotation[4],
        float outPosition[3],float outRotation[4]) {
    for(int i=0;i<3;++i) if(!std::isfinite(position[i])) return false;
    double norm=0;
    for(int i=0;i<4;++i) norm+=double(rotation[i])*rotation[i];
    if(!std::isfinite(norm) || norm<1.e-12) return false;
    const double inverse=1/std::sqrt(norm);
    const double x=rotation[0]*inverse,y=rotation[1]*inverse,z=rotation[2]*inverse,w=rotation[3]*inverse;
    // +Z is opposite gaze (-Z), giving the usual positive Y quaternion yaw.
    const double forwardX=2*(x*z+w*y),forwardZ=1-2*(x*x+y*y);
    double yaw;
    if(forwardX*forwardX+forwardZ*forwardZ>1.e-8) yaw=std::atan2(forwardX,forwardZ);
    else { // Looking vertically: use the orthogonal right axis if available.
        const double rightX=1-2*(y*y+z*z),rightZ=2*(x*z-w*y);
        if(rightX*rightX+rightZ*rightZ<1.e-8) return false;
        yaw=std::atan2(-rightZ,rightX);
    }
    std::memcpy(outPosition,position,3*sizeof(float));
    outRotation[0]=outRotation[2]=0;
    outRotation[1]=float(std::sin(yaw*.5));outRotation[3]=float(std::cos(yaw*.5));
    return true;
}

struct WorldCenter {
    bool valid=false,simulated=false;
    uint64_t session=0;
    float position[3]={},rotation[4]={0,0,0,1};
    bool NeedsCapture(bool simulatedPose,uint64_t trackingSession,bool requested) const {
        return !valid || simulated!=simulatedPose || session!=trackingSession || requested;
    }
    bool Capture(bool simulatedPose,uint64_t trackingSession,bool tracked,bool gameplayReady,
            const float headPosition[3],const float headRotation[4]) {
        if(!simulatedPose && (!trackingSession || !tracked || !gameplayReady)) return false;
        float p[3],q[4];
        if(!UprightReference(headPosition,headRotation,p,q)) return false;
        std::memcpy(position,p,sizeof(p));std::memcpy(rotation,q,sizeof(q));
        simulated=simulatedPose;session=trackingSession;valid=true;
        return true;
    }
};

} // namespace bl1gotyvr::camera
