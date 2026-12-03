#include "../src/player/NaturalGrip.hpp"
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <string>

using namespace bl1gotyvr::player;
namespace grip = natural_grip;
static void Check(bool value, const char* message) { if (!value) throw std::runtime_error(message); }
static bool Near(Vec3 a, Vec3 b, float epsilon=.0001f) { return (a-b).length()<epsilon; }
static grip::Input Fixture() {
    grip::Input value;
    value.objectAxes={Vec3{1,0,0},Vec3{0,1,0},Vec3{0,0,1}};
    value.halfExtents={2,2,1.5f}; value.visibleOffset={4,0,2};
    const float ys[5]={3,2.4f,.8f,-.8f,-2.4f};
    for (int f=0; f<5; ++f) {
        const float xs[4]={6,8.5f,10.1f,11.2f};
        for (int j=0; j<4; ++j)
            value.fingers[f][j]={{xs[j]-(f==0?3.f:0.f),ys[f],.1f*j},Quat{}};
    }
    return value;
}
static void Validate(const grip::Input& input, const grip::Result& fit) {
    Check(fit.valid,"synthetic valid hand rejected");
    const grip::Box box{fit.centerOffset,input.objectAxes,input.halfExtents};
    float moved=0;
    for (int f=0;f<5;++f) {
        Check(Near(fit.fingers[f][0].position,input.fingers[f][0].position),"finger base moved off palm");
        Check(!grip::Penetrates(box,fit.fingers[f],.002f*input.unitsPerMeter),"finger segment crossed padded bound");
        for (int j=1;j<4;++j) {
            const float before=(input.fingers[f][j].position-input.fingers[f][j-1].position).length();
            const float after=(fit.fingers[f][j].position-fit.fingers[f][j-1].position).length();
            Check(std::fabs(before-after)<.0002f*input.unitsPerMeter,"FK tore or stretched a finger");
        }
        moved+=(fit.fingers[f][3].position-input.fingers[f][3].position).length();
        Check(grip::PointDistanceSquared(box,fit.fingers[f][3].position)<=
              grip::PointDistanceSquared(box,input.fingers[f][3].position)+.0001f,"curl moved a fingertip away");
    }
    Check(moved>.01f*input.unitsPerMeter,"grip did not animate fingers");
    float palmFront=0;
    for(const auto& finger:input.fingers) palmFront=(std::max)(palmFront,grip::Dot(finger[0].position,fit.palmNormal));
    float support=0;
    const float ext[3]={input.halfExtents.x,input.halfExtents.y,input.halfExtents.z};
    for(int i=0;i<3;++i) support+=std::fabs(grip::Dot(fit.palmNormal,input.objectAxes[i]))*ext[i];
    Check(grip::Dot(fit.centerOffset,fit.palmNormal)-support>=palmFront+.0039f*input.unitsPerMeter,
          "object bound intersects the palm plane");
}
static void Contact() {
    const auto input=Fixture(); const auto fit=grip::Solve(input); Validate(input,fit);
    Check((fit.fingers[0][3].position-input.fingers[0][3].position).length()>.01f,"thumb remained disabled");
    for(int f=1;f<5;++f)
        Check((fit.fingers[f][3].position-input.fingers[f][3].position).length()>.01f,"non-thumb finger remained disabled");
    const auto repeat=grip::Solve(input);
    for(int f=0;f<5;++f) for(int j=0;j<4;++j)
        Check(Near(repeat.fingers[f][j].position,fit.fingers[f][j].position),"same input accumulated curls");
}
static void Invariance() {
    const auto input=Fixture(); const auto baseline=grip::Solve(input); Validate(input,baseline);
    for(int step=0;step<40;++step) {
        const auto rotation=QuatFromAxisAngle(Vec3{.3f,.8f,.5f}.normalized(),step*.19f);
        auto rotated=input;
        rotated.visibleOffset=RotateByQuat(rotation,input.visibleOffset);
        for(int axis=0;axis<3;++axis) rotated.objectAxes[axis]=RotateByQuat(rotation,input.objectAxes[axis]);
        for(auto& finger:rotated.fingers) for(auto& joint:finger) {
            joint.position=RotateByQuat(rotation,joint.position);
            joint.rotation=QuatMultiply(rotation,joint.rotation);
        }
        const auto fit=grip::Solve(rotated); Validate(rotated,fit);
        Check(Near(fit.centerOffset,RotateByQuat(rotation,baseline.centerOffset),.001f),"placement depends on world axes");
        for(int f=0;f<5;++f) for(int j=0;j<4;++j)
            Check(Near(fit.fingers[f][j].position,RotateByQuat(rotation,baseline.fingers[f][j].position),.001f),
                  "finger pose depends on world axes");
    }
    for(float scale:{.5f,2.f,4.f}) {
        auto scaled=input; scaled.unitsPerMeter*=scale;
        scaled.visibleOffset=scaled.visibleOffset*scale; scaled.halfExtents=scaled.halfExtents*scale;
        for(auto& finger:scaled.fingers) for(auto& joint:finger) joint.position=joint.position*scale;
        const auto fit=grip::Solve(scaled); Validate(scaled,fit);
        Check(Near(fit.centerOffset,baseline.centerOffset*scale,.001f),"world scale changes fit");
    }
}
static void Safety() {
    auto input=Fixture();
    auto Reject=[&](const grip::Input& value) {
        const auto fit=grip::Solve(value); Check(!fit.valid,"invalid/ambiguous geometry accepted");
        Check(Near(fit.centerOffset,value.visibleOffset),"failure lost accepted visible placement");
    };
    input.halfExtents.x=0; Reject(input);
    input=Fixture(); input.objectAxes[1]=input.objectAxes[0]; Reject(input);
    input=Fixture(); input.fingers[1][2].position.x=500; Reject(input);
    input=Fixture(); input.fingers[1][2].rotation.w=std::numeric_limits<float>::quiet_NaN(); Reject(input);
    input=Fixture(); input.halfExtents={20,20,20}; Reject(input);
    input=Fixture(); input.unitsPerMeter=0; Reject(input);
    input=Fixture(); input.visibleOffset={4,0,0};
    for(auto& finger:input.fingers) for(auto& joint:finger) joint.position.z=0;
    Reject(input); // No known palm side: must not guess a world up axis.
    input=Fixture(); input.closure=0;
    const auto start=grip::Solve(input); Check(start.valid,"transition start rejected");
    for(int f=0;f<5;++f) for(int j=0;j<4;++j)
        Check(Near(start.fingers[f][j].position,input.fingers[f][j].position),"blend zero changed safe source pose");
    for(int step=0;step<=20;++step) {
        input.closure=step/20.f;
        const auto fit=grip::Solve(input); Check(fit.valid,"transition failed");
        const grip::Box box{fit.centerOffset,input.objectAxes,input.halfExtents};
        for(const auto& finger:fit.fingers) Check(!grip::Penetrates(box,finger,.2f),"transition crossed bound");
    }
    const grip::Box box{{0,0,0},input.objectAxes,{1,1,1}};
    Check(grip::SegmentInside(box,{-2,0,0},{2,0,0},0),"segment tunneling missed");
    Check(!grip::SegmentInside(box,{-2,1,0},{2,1,0},0),"tangential segment penetrated");
}
static void Diagnostics() {
    auto CheckReason=[](const grip::Input& input,grip::RejectReason expected,int finger=-1,int joint=-1) {
        const auto fit=grip::Solve(input);
        Check(!fit.valid && fit.diagnostic.reason==expected,"wrong rejection reason");
        Check(fit.diagnostic.finger==finger && fit.diagnostic.joint==joint,"rejection lost offending joint/axis");
        Check(Near(fit.centerOffset,input.visibleOffset),"diagnostic published rejected object center");
        for(int f=0;f<5;++f) for(int j=0;j<4;++j)
            Check(Near(fit.fingers[f][j].position,input.fingers[f][j].position),"rejection published partial fingers");
        Check(std::string(grip::ReasonName(expected))!="unknown","reason has no stable log name");
        return fit.diagnostic;
    };
    auto input=Fixture(); input.unitsPerMeter=0;
    CheckReason(input,grip::RejectReason::InvalidInput);
    input=Fixture(); input.halfExtents.x=0;
    const auto extent=CheckReason(input,grip::RejectReason::ExtentRange,-1,0);
    Check(extent.value==0 && extent.minimum==.2f && extent.maximum==22.f,"extent guard metrics lost");
    input=Fixture(); input.objectAxes[1]=input.objectAxes[0];
    CheckReason(input,grip::RejectReason::ObjectAxes,-1,1);
    input=Fixture(); input.fingers[2][2].rotation.w=0;
    CheckReason(input,grip::RejectReason::JointRotation,2,2);
    input=Fixture(); input.fingers[3][2].position.x+=10;
    const auto segment=CheckReason(input,grip::RejectReason::SegmentLength,3,2);
    Check(segment.value>segment.maximum && segment.maximum==9.f,"segment guard metrics lost");
    input=Fixture(); input.visibleOffset={4,0,0};
    for(auto& finger:input.fingers) for(auto& joint:finger) joint.position.z=0;
    CheckReason(input,grip::RejectReason::PalmSide);
    input=Fixture(); input.halfExtents={20,20,20};
    const auto shift=CheckReason(input,grip::RejectReason::CenterShift);
    Check(shift.value>shift.maximum && shift.maximum==12.f && shift.proposedCenter.length()>0,
          "center rejection did not expose unchanged safety limit/proposed center");
    const auto fit=grip::Solve(Fixture());
    Check(fit.valid && fit.diagnostic.reason==grip::RejectReason::None,"successful fit logged rejection");
    Check(grip::ShouldReport(1,0,1000,0,3,-1,false),"first attempt not reported");
    Check(!grip::ShouldReport(0,0,1000,0,3,-1,false),"missing token reported");
    Check(!grip::ShouldReport(1,1,1100,1000,0,3,true),"transition log not rate-limited");
    Check(grip::ShouldReport(1,1,1250,1000,0,3,true),"later success transition lost");
    Check(!grip::ShouldReport(1,1,2999,1000,3,3,false),"persistent rejection log not bounded");
    Check(grip::ShouldReport(1,1,3000,1000,3,3,false),"persistent rejection heartbeat missing");
    Check(!grip::ShouldReport(1,1,5000,1000,0,0,true),"successful pose log spam");
    Check(!grip::ShouldReport(1,1,999,1000,0,3,true),"clock underflow bypassed rate limit");
}
int main(int argc,char** argv) {
    try {
        const std::string name=argc>1?argv[1]:"contact";
        if(name=="contact") Contact(); else if(name=="invariance") Invariance();
        else if(name=="safety") Safety(); else if(name=="diagnostics") Diagnostics();
        else throw std::runtime_error("unknown case");
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
