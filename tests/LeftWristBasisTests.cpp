#include "../src/player/LeftWristBasis.hpp"
#include "LeftWristCapturedFixture.hpp"
#include <cstdio>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <iostream>
#include <algorithm>
using namespace bl1gotyvr::player;
static void Check(bool value,const char* message) { if(!value) throw std::runtime_error(message); }
static void Near(const Vec3& actual,const Vec3& expected,const char* message) {
    Check((actual-expected).length()<.002f,message);
}
static int ReplayCapturedInputs() {
    unsigned count=0;
    float worstForward=0,worstUp=0;
    Quat capturedOnce;
    while(true) {
        float wrist[16];
        if(!(std::cin>>wrist[0])) {
            Check(std::cin.eof(),"invalid replay input");
            break;
        }
        for(int i=1;i<16;++i) Check(bool(std::cin>>wrist[i]),"truncated wrist replay");
        std::array<Vec3,4> points;
        for(auto& p:points) Check(bool(std::cin>>p.x>>p.y>>p.z),"truncated knuckle replay");
        const auto basis=BuildLeftWristBasis(wrist,points);
        Check(basis.valid,"real native palm rejected in replay");
        if(count==0) capturedOnce=basis.correction;
        worstForward=std::max(worstForward,(RotateByQuat(capturedOnce,basis.forward)-Vec3{1,0,0}).length());
        worstUp=std::max(worstUp,(RotateByQuat(capturedOnce,basis.up)-Vec3{0,1,0}).length());
        Check(++count<=10000,"replay budget exceeded");
    }
    Check(count>0,"empty replay");
    Check(worstForward<.002f && worstUp<.002f,"one-time anatomical basis drifted across the captured native poses");
    std::printf("{\"samples\":%u,\"maxForwardVectorError\":%.9g,\"maxUpVectorError\":%.9g,\"notHeadsetValidation\":true}\n",count,worstForward,worstUp);
    return 0;
}
int main(int argc,char** argv) {
    try {
        if(argc==2 && std::strcmp(argv[1],"--replay")==0) return ReplayCapturedInputs();
        Near(RotateByQuat(QuatLookAt({1,0,0},{0,0,1}),{0,1,0}),{0,0,1},"existing target Y-up convention changed");
        const auto basis=BuildLeftWristBasis(kCapturedLeftWrist,kCapturedLeftKnuckles);
        Check(basis.valid,"captured native left palm rejected");
        Near(RotateByQuat(basis.correction,basis.forward),{1,0,0},"palm still points away from tracking forward");
        Near(RotateByQuat(basis.correction,basis.up),{0,1,0},"palm roll convention changed");
        Near(RotateByQuat(basis.correction,basis.across),{0,0,1},"left palm reflected or index/pinky reversed");
        // No initial controller pose is an input to the basis. Exercise all
        // target axes afterwards; never cancel user hand rotation adjustments.
        for(int axis=0;axis<3;++axis) for(int step=0;step<72;++step) {
            const Vec3 vector=axis==0 ? Vec3{1,0,0} : axis==1 ? Vec3{0,1,0} : Vec3{0,0,1};
            const Quat target=QuatFromAxisAngle(vector,step*.0872664626f);
            const Quat desired=QuatMultiply(target,basis.correction);
            Near(RotateByQuat(desired,basis.forward),RotateByQuat(target,{1,0,0}),"target motion changes palm-forward alignment");
            Near(RotateByQuat(desired,basis.up),RotateByQuat(target,{0,1,0}),"target motion changes palm roll");
        }
        // Common native animation/frame rotation, translation and equip scale
        // must not change a wrist-local anatomical correction.
        for(float scale:{.864f,1.f,1.2f}) for(int step=0;step<30;++step) {
            const Quat q=QuatFromAxisAngle({.3f,.5f,.7f},step*.2f);
            float transformed[16]={};
            for(int row=0;row<3;++row) {
                const Vec3 v=RotateByQuat(q,{kCapturedLeftWrist[row*4],kCapturedLeftWrist[row*4+1],kCapturedLeftWrist[row*4+2]})*scale;
                transformed[row*4]=v.x; transformed[row*4+1]=v.y; transformed[row*4+2]=v.z;
            }
            const Vec3 shift{500,-1300,80};
            const Vec3 origin=RotateByQuat(q,{kCapturedLeftWrist[12],kCapturedLeftWrist[13],kCapturedLeftWrist[14]})*scale+shift;
            transformed[12]=origin.x; transformed[13]=origin.y; transformed[14]=origin.z; transformed[15]=1;
            auto points=kCapturedLeftKnuckles;
            for(auto& point:points) point=RotateByQuat(q,point)*scale+shift;
            const auto moved=BuildLeftWristBasis(transformed,points);
            Check(moved.valid,"valid transformed palm rejected");
            Near(RotateByQuat(moved.correction,basis.forward),{1,0,0},"native frame leaked into startup-independent correction");
            Near(RotateByQuat(moved.correction,basis.up),{0,1,0},"native frame changed palm roll");
        }
        float invalid[16]; std::memcpy(invalid,kCapturedLeftWrist,sizeof(invalid));
        invalid[0]=std::numeric_limits<float>::quiet_NaN();
        Check(!BuildLeftWristBasis(invalid,kCapturedLeftKnuckles).valid,"nonfinite wrist accepted");
        std::memcpy(invalid,kCapturedLeftWrist,sizeof(invalid));
        for(int i=0;i<3;++i) invalid[i]=0;
        Check(!BuildLeftWristBasis(invalid,kCapturedLeftKnuckles).valid,"collapsed wrist accepted");
        std::memcpy(invalid,kCapturedLeftWrist,sizeof(invalid));
        for(int i=0;i<3;++i) invalid[i]=-invalid[i];
        Check(!BuildLeftWristBasis(invalid,kCapturedLeftKnuckles).valid,"mirrored wrist accepted");
        auto points=kCapturedLeftKnuckles; points[3]=points[0];
        Check(!BuildLeftWristBasis(kCapturedLeftWrist,points).valid,"degenerate palm width accepted");
        points=kCapturedLeftKnuckles; points[2].x=std::numeric_limits<float>::infinity();
        Check(!BuildLeftWristBasis(kCapturedLeftWrist,points).valid,"nonfinite knuckle accepted");
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
