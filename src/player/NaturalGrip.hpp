#pragma once
#include "TwoBoneIK.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace bl1gotyvr::player {
namespace natural_grip {
inline float Dot(Vec3 a, Vec3 b) { return a.x*b.x + a.y*b.y + a.z*b.z; }
inline Vec3 Cross(Vec3 a, Vec3 b) { return {a.y*b.z-a.z*b.y, a.z*b.x-a.x*b.z, a.x*b.y-a.y*b.x}; }
inline bool Finite(Vec3 v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }
struct Joint { Vec3 position; Quat rotation; };
using Finger = std::array<Joint, 4>;
struct Input {
    // All positions are WORLD-AXIS offsets from the solved wrist, never absolute
    // component origins. Thumb, index, middle, ring, pinky; dummy tips included.
    std::array<Finger, 5> fingers;
    std::array<Vec3, 3> objectAxes;
    Vec3 halfExtents;
    Vec3 visibleOffset;
    float unitsPerMeter = 100.f;
    float closure = 1.f;
    bool measuredNeutralOpening = false; // Only SDK-verified render profiles, never generic Bounds.
};
enum class RejectReason {
    None, InvalidInput, ExtentRange, ObjectAxes, JointPosition, JointRotation,
    SegmentLength, FingerLength, PalmSize, PalmPlane, PalmSide, CenterShift,
    CenterReach, BendAxis, FingerIntersection, UnsupportedSchema, ComponentInverse
};
inline const char* ReasonName(RejectReason reason) {
    switch(reason) {
    case RejectReason::None: return "ok";
    case RejectReason::InvalidInput: return "invalid-input";
    case RejectReason::ExtentRange: return "extent-range";
    case RejectReason::ObjectAxes: return "object-axes";
    case RejectReason::JointPosition: return "joint-position";
    case RejectReason::JointRotation: return "joint-rotation";
    case RejectReason::SegmentLength: return "segment-length";
    case RejectReason::FingerLength: return "finger-length";
    case RejectReason::PalmSize: return "palm-size";
    case RejectReason::PalmPlane: return "palm-plane";
    case RejectReason::PalmSide: return "ambiguous-palm-side";
    case RejectReason::CenterShift: return "center-shift-limit";
    case RejectReason::CenterReach: return "center-reach-limit";
    case RejectReason::BendAxis: return "bend-axis";
    case RejectReason::FingerIntersection: return "finger-intersection";
    case RejectReason::UnsupportedSchema: return "unsupported-schema";
    case RejectReason::ComponentInverse: return "component-inverse";
    }
    return "unknown";
}
inline bool ShouldReport(uint64_t token,uint64_t lastToken,uint64_t now,uint64_t lastReport,
                         int reason,int lastReason,bool applied) {
    if(!token) return false;
    if(token!=lastToken || !lastReport) return true;
    if(now<lastReport) return false;
    return reason!=lastReason ? now-lastReport>=250 : !applied && now-lastReport>=2000;
}
struct Diagnostic {
    RejectReason reason = RejectReason::InvalidInput;
    int finger = -1, joint = -1;
    float value = 0.f, minimum = 0.f, maximum = 0.f;
    Vec3 proposedCenter; // Never publish a rejected center as an accepted result.
};
struct Result {
    bool valid = false;
    Vec3 centerOffset;
    Vec3 palmNormal;
    std::array<Finger, 5> fingers;
    Diagnostic diagnostic;
    uint32_t neutralFingerMask = 0;
};
struct Box { Vec3 center; std::array<Vec3, 3> axes; Vec3 half; };
inline Vec3 Local(const Box& box, Vec3 point) {
    const Vec3 delta = point-box.center;
    return {Dot(delta,box.axes[0]), Dot(delta,box.axes[1]), Dot(delta,box.axes[2])};
}
inline float PointDistanceSquared(const Box& box, Vec3 point) {
    const Vec3 p=Local(box,point);
    const Vec3 d{(std::max)(0.f,std::fabs(p.x)-box.half.x),
                 (std::max)(0.f,std::fabs(p.y)-box.half.y),
                 (std::max)(0.f,std::fabs(p.z)-box.half.z)};
    return d.lengthSq();
}
inline bool SegmentInside(const Box& box, Vec3 from, Vec3 to, float skin) {
    const Vec3 a=Local(box,from), b=Local(box,to);
    const float start[3]={a.x,a.y,a.z}, end[3]={b.x,b.y,b.z};
    const float ext[3]={box.half.x+skin,box.half.y+skin,box.half.z+skin};
    float enter=0.f, exit=1.f;
    for(int axis=0;axis<3;++axis) {
        const float delta=end[axis]-start[axis];
        if(std::fabs(delta)<1.e-7f) {
            if(start[axis]<=-ext[axis] || start[axis]>=ext[axis]) return false;
        } else {
            float lo=(-ext[axis]-start[axis])/delta, hi=(ext[axis]-start[axis])/delta;
            if(lo>hi) std::swap(lo,hi);
            enter=(std::max)(enter,lo); exit=(std::min)(exit,hi);
            if(enter>=exit) return false;
        }
    }
    return enter<exit;
}
inline bool Penetrates(const Box& box,const Finger& finger,float skin) {
    for(int joint=0;joint<3;++joint)
        if(SegmentInside(box,finger[joint].position,finger[joint+1].position,skin)) return true;
    return false;
}
inline void Bend(Finger& finger,int joint,Vec3 axis,float radians) {
    const Quat rotation=QuatFromAxisAngle(axis,radians);
    const Vec3 pivot=finger[joint].position;
    for(int child=joint;child<4;++child) {
        finger[child].position=pivot+RotateByQuat(rotation,finger[child].position-pivot);
        finger[child].rotation=QuatMultiply(rotation,finger[child].rotation).normalized();
    }
}
inline Finger Pose(const Finger& original,Vec3 axis,const std::array<float,3>& angles,float blend=1.f) {
    Finger result=original;
    for(int joint=0;joint<3;++joint) Bend(result,joint,axis,angles[joint]*blend);
    return result;
}

inline bool MeasuredNeutralFinger(const Finger& original,Vec3 normal,Vec3 along,Finger& opened) {
    const Vec3 initial=original[1].position-original[0].position;
    const Vec3 planar=initial-normal*Dot(initial,normal);
    if(planar.length()<.03f*initial.length()) return false; // Do not guess extension near a 90-degree singularity.
    Vec3 direction=planar.normalized();
    if(direction.lengthSq()<.5f) return false;
    if(Dot(direction,along)<0) direction=direction*-1.f;
    const Vec3 axis=Cross(direction,normal).normalized();
    if(axis.lengthSq()<.5f) return false;
    opened=original;
    constexpr float radians=.01745329251994329577f;
    const float limits[3]={105.f,110.f,95.f};
    for(int joint=0;joint<3;++joint) {
        const Vec3 segment=opened[joint+1].position-opened[joint].position;
        const Vec3 projected=(segment-axis*Dot(segment,axis)).normalized();
        if(projected.lengthSq()<.5f) return false;
        const float angle=std::atan2(Dot(axis,Cross(projected,direction)),Dot(projected,direction));
        if(!std::isfinite(angle) || std::fabs(angle)>limits[joint]*radians) return false;
        Bend(opened,joint,axis,angle);
    }
    return true;
}

// Conservative contact approximation against an oriented bound, NOT a claim of
// triangle/skin collision. Unsupported geometry retains the accepted placement.
inline Result Solve(const Input& input) {
    Result result; result.centerOffset=input.visibleOffset; result.fingers=input.fingers;
    auto reject = [&](RejectReason reason, int finger=-1, int joint=-1,
                      float value=0.f, float minimum=0.f, float maximum=0.f) {
        result.diagnostic.reason=reason; result.diagnostic.finger=finger; result.diagnostic.joint=joint;
        result.diagnostic.value=value; result.diagnostic.minimum=minimum; result.diagnostic.maximum=maximum;
        return result;
    };
    const float scale=input.unitsPerMeter;
    if(!std::isfinite(scale) || scale<=0 || !Finite(input.visibleOffset) ||
       !Finite(input.halfExtents) || !std::isfinite(input.closure)) return result;
    const float ext[3]={input.halfExtents.x,input.halfExtents.y,input.halfExtents.z};
    for(int i=0;i<3;++i) {
        if(ext[i]<.002f*scale || ext[i]>.22f*scale)
            return reject(RejectReason::ExtentRange,-1,i,ext[i],.002f*scale,.22f*scale);
        if(!Finite(input.objectAxes[i]) || std::fabs(input.objectAxes[i].lengthSq()-1.f)>.01f)
            return reject(RejectReason::ObjectAxes,-1,i);
        for(int j=0;j<i;++j) if(std::fabs(Dot(input.objectAxes[i],input.objectAxes[j]))>.01f)
            return reject(RejectReason::ObjectAxes,-1,i);
    }
    for(int f=0;f<5;++f) {
        const auto& finger=input.fingers[f];
        float total=0;
        for(int joint=0;joint<4;++joint) {
            if(!Finite(finger[joint].position)) return reject(RejectReason::JointPosition,f,joint);
            const auto q=finger[joint].rotation;
            const float q2=q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w;
            if(!std::isfinite(q2) || q2<.5f || q2>1.5f)
                return reject(RejectReason::JointRotation,f,joint,q2,.5f,1.5f);
            if(joint) {
                const float length=(finger[joint].position-finger[joint-1].position).length();
                if(length>.09f*scale || (joint<3 && length<.002f*scale))
                    return reject(RejectReason::SegmentLength,f,joint,length,joint<3?.002f*scale:0.f,.09f*scale);
                total+=length;
            }
        }
        if(total>.24f*scale) return reject(RejectReason::FingerLength,f,-1,total,0.f,.24f*scale);
    }
    const Vec3 index=input.fingers[1][0].position, pinky=input.fingers[4][0].position;
    const Vec3 along=(index+pinky)*.5f;
    const Vec3 across=index-pinky;
    if(across.length()<.02f*scale || across.length()>.14f*scale)
        return reject(RejectReason::PalmSize,-1,0,across.length(),.02f*scale,.14f*scale);
    if(along.length()<.02f*scale || along.length()>.18f*scale)
        return reject(RejectReason::PalmSize,-1,1,along.length(),.02f*scale,.18f*scale);
    Vec3 normal=Cross(across,along).normalized();
    if(normal.lengthSq()<.5f) return reject(RejectReason::PalmPlane);
    // Prefer native finger curvature to determine the palmar side. If straight,
    // retain the currently visible object's side; ambiguity is NOT an axis guess.
    float bend=0;
    for(int f=1;f<5;++f) bend+=Dot(input.fingers[f][3].position-input.fingers[f][0].position,normal)*.25f;
    if(std::fabs(bend)<.0015f*scale) bend=Dot(input.visibleOffset-along*.65f,normal);
    if(std::fabs(bend)<.0015f*scale)
        return reject(RejectReason::PalmSide,-1,-1,std::fabs(bend),.0015f*scale);
    if(bend<0) normal=normal*-1.f;
    float front=0;
    for(const auto& finger:input.fingers) front=(std::max)(front,Dot(finger[0].position,normal));
    const float support=std::fabs(Dot(normal,input.objectAxes[0]))*ext[0]+
        std::fabs(Dot(normal,input.objectAxes[1]))*ext[1]+
        std::fabs(Dot(normal,input.objectAxes[2]))*ext[2];
    const Vec3 center=along*.65f+normal*(front+support+.004f*scale);
    result.diagnostic.proposedCenter=center;
    if((center-input.visibleOffset).length()>.12f*scale)
        return reject(RejectReason::CenterShift,-1,-1,(center-input.visibleOffset).length(),0.f,.12f*scale);
    if(center.length()>.28f*scale)
        return reject(RejectReason::CenterReach,-1,-1,center.length(),0.f,.28f*scale);
    Box box{center,input.objectAxes,input.halfExtents};
    const float skin=.002f*scale;
    constexpr float radians=.01745329251994329577f;
    std::array<Finger,5> posed=input.fingers;
    for(int f=0;f<5;++f) {
        const Finger& original=input.fingers[f];
        Finger source=original;
        Vec3 axis=across.normalized();
        const Vec3 direction=original[1].position-original[0].position;
        if(f==0) axis=Cross(direction,center-original[0].position).normalized();
        else if(Dot(Cross(axis,direction),normal)<0) axis=axis*-1.f;
        if(axis.lengthSq()<.5f) return reject(RejectReason::BendAxis,f);
        std::array<float,3> angles{};
        Finger current=original;
        // Open a native weapon curl only as much as needed to start outside the
        // object. All joints/dummy tips stay connected; no world-space dragging.
        for(int step=1;Penetrates(box,current,skin) && step<=10;++step) {
            angles={-step*1.5f*radians,-step*1.75f*radians,-step*1.5f*radians};
            current=Pose(original,axis,angles);
        }
        if(Penetrates(box,current,skin) && input.measuredNeutralOpening) {
            // Recover an open chain from the measured palm/segments, rather than
            // adding more curl to a native weapon fist. Palm side and object
            // center were resolved ABOVE from the original pose, not re-inferred
            // after straightening. Roots/lengths are preserved by connected FK.
            if(MeasuredNeutralFinger(original,normal,along,source) && !Penetrates(box,source,skin)) {
                current=source; angles={}; result.neutralFingerMask|=1u<<f;
            }
        }
        if(Penetrates(box,current,skin)) return reject(RejectReason::FingerIntersection,f);
        const float limits[3]={f==0?45.f:65.f,f==0?60.f:85.f,f==0?45.f:65.f};
        auto score=[&](const Finger& value) {
            return PointDistanceSquared(box,value[3].position)+.1f*PointDistanceSquared(box,value[2].position);
        };
        for(int joint=0;joint<3;++joint) {
            for(int step=0;step<52 && angles[joint]+2.f*radians<=limits[joint]*radians;++step) {
                auto candidateAngles=angles; candidateAngles[joint]+=2.f*radians;
                const Finger candidate=Pose(source,axis,candidateAngles);
                if(Penetrates(box,candidate,skin) || score(candidate)>=score(current)-scale*scale*1.e-10f) break;
                angles=candidateAngles; current=candidate;
            }
        }
        const Finger blended=Pose(source,axis,angles,std::clamp(input.closure,0.f,1.f));
        // Do not interpolate through the body when the source pose already
        // intersects it. In that case use the safe endpoint immediately.
        posed[f]=Penetrates(box,blended,skin)?current:blended;
    }
    result.valid=true; result.centerOffset=center; result.palmNormal=normal; result.fingers=posed;
    result.diagnostic.reason=RejectReason::None;
    return result;
}
} // namespace natural_grip
} // namespace bl1gotyvr::player
