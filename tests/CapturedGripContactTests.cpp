#include "../src/player/NaturalGrip.hpp"
#include "../src/input/GrenadeGripAnchor.hpp"
#include <fstream>
#include <cstdio>
#include <stdexcept>
using namespace bl1gotyvr::player;
namespace grip=natural_grip;
static void Check(bool value,const char* message) { if(!value) throw std::runtime_error(message); }
static void Validate(const grip::Input& input,const grip::Result& result) {
    Check(result.valid,"captured verified-profile fit rejected");
    Check((result.centerOffset-input.visibleOffset).length()<=12.f,"center-shift guard relaxed");
    const auto across=input.fingers[1][0].position-input.fingers[4][0].position;
    const auto along=(input.fingers[1][0].position+input.fingers[4][0].position)*.5f;
    Vec3 normal=grip::Cross(across,along).normalized();
    float bend=0;
    for(int f=1;f<5;++f) bend+=grip::Dot(input.fingers[f][3].position-input.fingers[f][0].position,normal);
    if(bend<0) normal=normal*-1.f;
    Check(grip::Dot(normal,result.palmNormal)>.999f,"neutral opening inverted the measured palm side");
    const grip::Box box{result.centerOffset,input.objectAxes,input.halfExtents};
    for(int f=0;f<5;++f) {
        Check((result.fingers[f][0].position-input.fingers[f][0].position).length()<.001f,"finger base moved off hand");
        Check(!grip::Penetrates(box,result.fingers[f],.2f),"finger crossed padded render-profile volume");
        for(int j=1;j<4;++j) {
            const float before=(input.fingers[f][j].position-input.fingers[f][j-1].position).length();
            const float after=(result.fingers[f][j].position-result.fingers[f][j-1].position).length();
            Check(std::fabs(before-after)<.001f,"neutral opening tore/stretched finger");
        }
    }
}
int main(int argc,char** argv) {
    try {
        Check(argc==2,"captured input file required");
        std::ifstream stream(argv[1]); grip::Input input;
        auto vector=[&](Vec3& p){stream>>p.x>>p.y>>p.z;};
        stream>>input.unitsPerMeter>>input.closure;
        vector(input.halfExtents); vector(input.visibleOffset);
        for(auto& axis:input.objectAxes) vector(axis);
        for(auto& finger:input.fingers) for(auto& joint:finger) {
            vector(joint.position); stream>>joint.rotation.x>>joint.rotation.y>>joint.rotation.z>>joint.rotation.w;
        }
        Check(bool(stream),"incomplete captured pose");
        auto fit=grip::Solve(input);
        Check(!fit.valid && fit.diagnostic.reason==grip::RejectReason::CenterShift,
              "recorded failure no longer reproduced by conservative Bounds");
        input.closure=1.f;
        input.halfExtents={5.628699779510498f,10.95359992980957f,5.331550151109695f};
        fit=grip::Solve(input);
        Check(!fit.valid && fit.diagnostic.reason==grip::RejectReason::FingerIntersection && fit.diagnostic.finger==1,
              "tight Bounds alone must not pretend to solve the native fist");
        input.measuredNeutralOpening=true;
        fit=grip::Solve(input); Validate(input,fit);
        const bl1gotyvr::input::GrenadeGripAnchorKey anchorKey{0x10000,0x20000,0x30000,0x40000,0x50000,0x60000,7};
        bl1gotyvr::input::GrenadeGripAnchor anchor;
        Check(bl1gotyvr::input::CaptureGrenadeGripAnchor(anchorKey,fit.centerOffset,Quat{},input.unitsPerMeter,1000,anchor),
              "captured fit could not be stored as local anchor");
        Check((fit.neutralFingerMask&2u)!=0,"index neutral recovery did not run");
        for(float closure:{0.f,.25f,.5f,.75f,1.f}) {
            auto transition=input; transition.closure=closure;
            Validate(transition,grip::Solve(transition));
        }
        for(int step=0;step<60;++step) {
            const auto q=QuatFromAxisAngle(Vec3{.4f,.7f,.2f}.normalized(),step*.13f);
            auto rotated=input;
            rotated.visibleOffset=RotateByQuat(q,input.visibleOffset);
            for(auto& axis:rotated.objectAxes) axis=RotateByQuat(q,axis);
            for(auto& finger:rotated.fingers) for(auto& joint:finger) {
                joint.position=RotateByQuat(q,joint.position);
                joint.rotation=QuatMultiply(q,joint.rotation).normalized();
            }
            const auto current=grip::Solve(rotated); Validate(rotated,current);
            Vec3 transported;
            Check(bl1gotyvr::input::TransportGrenadeGripAnchor(anchor,anchorKey,q,input.unitsPerMeter,1100,transported),
                  "captured local anchor rejected fresh current target");
            Check((current.centerOffset-transported).length()<.005f,"transport differs from re-solved captured fit");
            Check((current.centerOffset-RotateByQuat(q,fit.centerOffset)).length()<.005f,"object center changes palm side during rigid rotation");
            for(int f=0;f<5;++f) for(int j=0;j<4;++j)
                Check((current.fingers[f][j].position-RotateByQuat(q,fit.fingers[f][j].position)).length()<.005f,
                      "finger-object relationship not rotation-covariant");
        }
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
