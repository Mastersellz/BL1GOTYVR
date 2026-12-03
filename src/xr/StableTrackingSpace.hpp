#pragma once
#include <openxr/openxr.h>
#include <array>
#include <cmath>
#include <cstdint>

namespace bl1gotyvr::xr {

struct TrackingPoseStamp {
    uint64_t sessionGeneration=0;
    bool fullyTracked=false;
};

inline XrPosef IdentityTrackingPose() {return {{0,0,0,1},{0,0,0}};}

inline bool NormalizeTrackingPose(const XrPosef& source,XrPosef& out) {
    const auto& p=source.position;const auto& q=source.orientation;
    if (!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z)) return false;
    const double norm=double(q.x)*q.x+double(q.y)*q.y+double(q.z)*q.z+double(q.w)*q.w;
    if (!std::isfinite(norm) || norm<1.e-12) return false;
    const double inverse=1/std::sqrt(norm);
    out={{float(q.x*inverse),float(q.y*inverse),float(q.z*inverse),float(q.w*inverse)},p};
    return true;
}

inline XrVector3f RotateTrackingVector(const XrQuaternionf& q,const XrVector3f& v) {
    const double tx=2*(double(q.y)*v.z-double(q.z)*v.y);
    const double ty=2*(double(q.z)*v.x-double(q.x)*v.z);
    const double tz=2*(double(q.x)*v.y-double(q.y)*v.x);
    return {float(v.x+q.w*tx+q.y*tz-q.z*ty),
        float(v.y+q.w*ty+q.z*tx-q.x*tz),float(v.z+q.w*tz+q.x*ty-q.y*tx)};
}

// Parent-from-child composition, for finite normalized poses only.
inline XrPosef ComposeTrackingPoses(const XrPosef& parent,const XrPosef& child) {
    const auto& a=parent.orientation;const auto& b=child.orientation;
    const auto p=RotateTrackingVector(a,child.position);
    return {{a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,
        a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
        a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,
        a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z},
        {parent.position.x+p.x,parent.position.y+p.y,parent.position.z+p.z}};
}

inline XrPosef InverseTrackingPose(const XrPosef& pose) {
    const auto& q=pose.orientation;
    const XrQuaternionf inverse{-q.x,-q.y,-q.z,q.w};
    return {inverse,RotateTrackingVector(inverse,{-pose.position.x,-pose.position.y,-pose.position.z})};
}

inline bool MapLocatedTrackingPose(const XrPosef* stableFromLocal,const XrPosef& local,XrPosef& stable) {
    XrPosef normalized;
    if(!stableFromLocal || !NormalizeTrackingPose(local,normalized)) return false;
    const auto transformed=ComposeTrackingPoses(*stableFromLocal,normalized);
    return NormalizeTrackingPose(transformed,stable);
}

// Application coordinates keep the session's ORIGINAL LOCAL origin. The XR
// runtime may redefine LOCAL, but neither head motion nor weapon/pawn changes
// can move this application origin. Caller serializes mutation and queries.
//
// OpenXR: poseInPreviousSpace is NEW natural origin in OLD natural space and
// applies only at locateTime >= changeTime. StableFromNew = StableFromOld * New.
// History is retained for frozen/rendered frames submitted across a boundary.
class StableTrackingSpace {
public:
    bool Record(XrTime changeTime,bool poseValid,const XrPosef& newInPrevious) {
        XrPosef delta;
        if (changeTime<=0 || !poseValid || !NormalizeTrackingPose(newInPrevious,delta)) return false;
        size_t index=0;
        while(index<m_count && m_changes[index].time<changeTime) ++index;
        for(size_t i=index;i<m_count && m_changes[i].time==changeTime;++i) {
            const auto& prior=m_changes[i].delta;
            const auto& a=prior.orientation;const auto& b=delta.orientation;
            const float dot=a.x*b.x+a.y*b.y+a.z*b.z+a.w*b.w;
            if (prior.position.x==delta.position.x && prior.position.y==delta.position.y &&
                    prior.position.z==delta.position.z && std::fabs(std::fabs(dot)-1.f)<1.e-6f)
                return true; // Repeated notification, not an extra recenter.
            ++index;
        }
        if(m_count==m_changes.size()) return false; // Never discard in-flight history.
        const auto previous=*this;
        for(size_t i=m_count;i>index;--i) m_changes[i]=m_changes[i-1];
        m_changes[index]={changeTime,delta,{}};++m_count;
        XrPosef accumulated=IdentityTrackingPose();
        for(size_t i=0;i<m_count;++i) {
            const auto product=ComposeTrackingPoses(accumulated,m_changes[i].delta);
            if(!NormalizeTrackingPose(product,accumulated)) {*this=previous;return false;}
            m_changes[i].stableFromLocal=accumulated;
        }
        return true;
    }
    bool At(XrTime time,XrPosef& stableFromLocal) const {
        if(time<=0) return false;
        stableFromLocal=IdentityTrackingPose();
        for(size_t i=m_count;i>0;--i) if(time>=m_changes[i-1].time) {
            stableFromLocal=m_changes[i-1].stableFromLocal;break;
        }
        return true;
    }
    bool ToStable(XrTime time,const XrPosef& local,XrPosef& stable) const {
        XrPosef origin,normalized;
        if(!At(time,origin) || !NormalizeTrackingPose(local,normalized)) return false;
        const auto result=ComposeTrackingPoses(origin,normalized);
        return NormalizeTrackingPose(result,stable);
    }
    void Reset() {*this={};}
private:
    struct Change {XrTime time=0;XrPosef delta={},stableFromLocal={};};
    std::array<Change,128> m_changes{};
    size_t m_count=0;
};

} // namespace bl1gotyvr::xr
