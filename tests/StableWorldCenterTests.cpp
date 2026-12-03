#include "../src/xr/StableTrackingSpace.hpp"
#include "../src/xr/WorldHudAnchor.hpp"
#include "../src/camera/WorldCenter.hpp"
#include <cstdio>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <string>

using namespace bl1gotyvr;
static void Check(bool value,const char* text) {if(!value) throw std::runtime_error(text);}
static void Near(float a,float b,const char* text) {Check(std::isfinite(a) && std::fabs(a-b)<.00004f,text);}
static XrPosef Pose(float yaw,float pitch,float roll,XrVector3f p={0,0,0}) {
    XrPosef y{{0,std::sin(yaw/2),0,std::cos(yaw/2)},p};
    XrPosef x{{std::sin(pitch/2),0,0,std::cos(pitch/2)},{0,0,0}};
    XrPosef z{{0,0,std::sin(roll/2),std::cos(roll/2)},{0,0,0}};
    return xr::ComposeTrackingPoses(xr::ComposeTrackingPoses(y,x),z);
}
static void SamePose(const XrPosef& a,const XrPosef& b) {
    Near(a.position.x,b.position.x,"pose X moved");Near(a.position.y,b.position.y,"pose Y moved");
    Near(a.position.z,b.position.z,"pose Z moved");
    const auto& x=a.orientation;const auto& y=b.orientation;
    Near(std::fabs(x.x*y.x+x.y*y.y+x.z*y.z+x.w*y.w),1,"pose orientation moved");
}
static void Center() {
    camera::WorldCenter center;
    const XrPosef head=Pose(.71f,-.62f,.31f,{.4f,1.62f,-.8f});
    const float p[]={head.position.x,head.position.y,head.position.z};
    const float q[]={head.orientation.x,head.orientation.y,head.orientation.z,head.orientation.w};
    Check(!center.Capture(false,1,false,true,p,q) && !center.valid,"inferred startup pose became center");
    Check(!center.Capture(false,1,true,false,p,q) && !center.valid,"menu became gameplay center");
    Check(center.Capture(false,1,true,true,p,q),"tracked gameplay center unavailable");
    Near(center.rotation[0],0,"reference absorbed startup pitch");Near(center.rotation[2],0,"reference absorbed startup roll");
    Near(center.rotation[1],std::sin(.71f/2),"heading changed");
    const XrPosef reference{{center.rotation[0],center.rotation[1],center.rotation[2],center.rotation[3]},head.position};
    const auto up=xr::RotateTrackingVector(reference.orientation,{0,1,0});
    Near(up.x,0,"world gravity tilted X");Near(up.y,1,"world gravity tilted Y");Near(up.z,0,"world gravity tilted Z");
    const auto relative=xr::ComposeTrackingPoses(xr::InverseTrackingPose(reference),head);
    Check(std::fabs(relative.orientation.x)>.1f && std::fabs(relative.orientation.z)>.1f,
        "real pitch/roll were canceled instead of tracked");
    const auto first=center;
    for(int frame=0;frame<10000;++frame) {
        // No player, weapon, pause, vehicle or head-motion parameter can arm
        // capture: these transitions do not redefine tracking coordinates.
        Check(!center.NeedsCapture(false,1,false),"ordinary gameplay armed a recenter");
        Check(std::memcmp(center.position,first.position,sizeof(center.position))==0 &&
            std::memcmp(center.rotation,first.rotation,sizeof(center.rotation))==0,"center drifted over time");
    }
    Check(center.NeedsCapture(false,1,true),"optional explicit recenter unavailable");
    Check(center.NeedsCapture(false,2,false),"new XR session reused stale origin");
    Check(!center.Capture(false,2,false,true,p,q) && center.session==1,"new session latched untracked pose");
    Check(center.Capture(false,2,true,true,p,q),"new session cannot initialize automatically");
    Check(center.NeedsCapture(true,0,false),"desktop/real coordinate systems mixed");
    auto vertical=Pose(.4f,1.57079632679f,0);
    float vq[]={vertical.orientation.x,vertical.orientation.y,vertical.orientation.z,vertical.orientation.w};
    Check(center.Capture(false,2,true,true,p,vq),"vertical gaze unnecessarily requires manual recenter");
    const float zero[]={0,0,0,0};
    Check(!center.Capture(false,2,true,true,p,zero),"zero quaternion accepted");
}
static void Continuity() {
    {
        // Independent OpenXR-axis example, not a roundtrip through our inverse:
        // +90 degrees about Y maps local (1,2,3) to (3,2,-1), then adds (10,0,0).
        xr::StableTrackingSpace known;
        const float half=std::sqrt(.5f);
        Check(known.Record(10,true,{{0,half,0,half},{10,0,0}}),"known-axis event rejected");
        XrPosef output;
        Check(known.ToStable(10,{{0,0,0,1},{1,2,3}},output),"known-axis sample rejected");
        Near(output.position.x,13,"NEW-in-OLD origin composed in the wrong direction X");
        Near(output.position.y,2,"known-axis vertical changed");
        Near(output.position.z,-1,"NEW-in-OLD origin composed in the wrong direction Z");
    }
    xr::StableTrackingSpace space;
    const auto change=Pose(1.3f,.02f,-.01f,{2,.3f,-1});
    Check(space.Record(200,true,change),"valid LOCAL origin event rejected");
    const auto stableHead=Pose(.2f,.1f,.04f,{.1f,1.65f,.3f});
    const auto stableLeft=Pose(-.4f,.2f,.3f,{-.3f,1.2f,-.4f});
    const auto stableRight=Pose(.6f,-.1f,.1f,{.4f,1.3f,-.5f});
    for (const auto& pose:{stableHead,stableLeft,stableRight}) {
        XrPosef output;
        Check(space.ToStable(199,pose,output),"pre-boundary sample rejected");SamePose(pose,output);
        const auto raw=xr::ComposeTrackingPoses(xr::InverseTrackingPose(change),pose);
        Check(space.ToStable(200,raw,output),"boundary sample rejected");SamePose(pose,output);
        Check(space.ToStable(201,raw,output),"post-boundary sample rejected");SamePose(pose,output);
    }
    Check(space.Record(200,true,change),"duplicate event rejected");
    const auto second=Pose(-.7f,0,0,{-.3f,0,.7f});
    Check(space.Record(400,true,second),"second origin event rejected");
    const auto accumulated=xr::ComposeTrackingPoses(change,second);
    XrPosef result;
    auto movedHead=stableHead;movedHead.position.x+=1;movedHead.position.y-=.5f;
    auto raw=xr::ComposeTrackingPoses(xr::InverseTrackingPose(accumulated),movedHead);
    Check(space.ToStable(400,raw,result),"moving sample rejected");SamePose(movedHead,result);
    Near(result.position.x-stableHead.position.x,1,"physical horizontal 6DoF was frozen");
    Near(result.position.y-stableHead.position.y,-.5f,"physical vertical 6DoF was frozen");
    // Queries for frozen tickets from before the second event retain its own
    // coordinate interpretation even after newer poses have been published.
    raw=xr::ComposeTrackingPoses(xr::InverseTrackingPose(change),stableHead);
    Check(space.ToStable(300,raw,result),"historical ticket rejected");SamePose(stableHead,result);
    xr::StableTrackingSpace reordered;
    Check(reordered.Record(400,true,second) && reordered.Record(200,true,change),"out-of-order future notices rejected");
    Check(reordered.At(400,result),"reordered history unavailable");SamePose(accumulated,result);
}
static void Submission() {
    xr::StableTrackingSpace space;
    XrView views[2]={{XR_TYPE_VIEW},{XR_TYPE_VIEW}};
    views[0].pose=Pose(.3f,-.4f,.2f,{-.032f,1.7f,.2f});
    views[1].pose=views[0].pose;views[1].pose.position.x+=.064f;
    xr::WorldHudAnchor hud;
    Check(hud.Latch(views),"HUD anchor unavailable");
    XrPosef stableHud;
    Check(hud.Place(1.7f,.05f,-.1f,stableHud),"HUD placement failed");
    const auto change=Pose(-1.1f,0,0,{1.2f,0,-.9f});
    Check(space.Record(300,true,change),"origin change rejected");
    XrPosef stableFromLocal;
    Check(space.At(350,stableFromLocal),"submission transform unavailable");
    const auto localFromStable=xr::InverseTrackingPose(stableFromLocal);
    for(const auto& stable:{views[0].pose,views[1].pose,stableHud,Pose(.1f,0,0,{.2f,1.4f,-20})}) {
        const auto submitted=xr::ComposeTrackingPoses(localFromStable,stable);
        XrPosef roundtrip;
        Check(space.ToStable(350,submitted,roundtrip),"submitted pose cannot map back");SamePose(stable,roundtrip);
    }
    const auto before=hud.origin;
    for(auto& eye:views) {
        const auto local=xr::ComposeTrackingPoses(localFromStable,eye.pose);
        Check(space.ToStable(350,local,eye.pose),"new view normalization failed");
    }
    Check(hud.Latch(views),"HUD anchor lost after valid origin change");SamePose(before,hud.origin);
    XrPosef after;Check(hud.Place(1.7f,.05f,-.1f,after),"HUD post-boundary placement failed");SamePose(stableHud,after);
}
static void Safety() {
    xr::StableTrackingSpace space;
    XrPosef output;
    Check(!space.At(0,output),"missing pose time accepted");
    const auto valid=Pose(.2f,0,0,{.1f,0,0});
    Check(!space.Record(10,false,valid),"unknown runtime origin was guessed");
    auto invalid=valid;invalid.orientation={0,0,0,0};
    Check(!space.Record(10,true,invalid),"zero origin quaternion accepted");
    invalid=valid;invalid.position.x=std::numeric_limits<float>::quiet_NaN();
    Check(!space.Record(10,true,invalid),"NaN origin accepted");
    Check(space.At(100,output),"rejected events poisoned valid history");SamePose(xr::IdentityTrackingPose(),output);
    for(int i=1;i<=128;++i) Check(space.Record(i*100,true,valid),"bounded history filled early");
    Check(space.At(12800,output),"last valid history unavailable");const auto before=output;
    Check(!space.Record(12900,true,valid),"in-flight history was silently evicted");
    Check(space.At(12900,output),"full history unavailable");SamePose(before,output);
    invalid=valid;invalid.orientation.w=std::numeric_limits<float>::infinity();
    Check(!space.ToStable(100,invalid,output),"invalid incoming tracked pose accepted");
}
int main(int argc,char** argv) {
    try {
        Check(argc==2,"need test case");const std::string test=argv[1];
        if(test=="center") Center();else if(test=="continuity") Continuity();
        else if(test=="submission") Submission();else if(test=="safety") Safety();else Check(false,"unknown case");
        std::printf("PASS stable_world_%s\n",argv[1]);return 0;
    } catch(const std::exception& error) {std::fprintf(stderr,"%s\n",error.what());return 1;}
}
