#include "../src/xr/WorldHudAnchor.hpp"
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <string>
using namespace bl1gotyvr::xr;
static void Check(bool value, const char* message) { if (!value) throw std::runtime_error(message); }
static bool Near(float a, float b) { return fabsf(a-b)<1.e-5f; }
static void Views(XrView views[2], XrQuaternionf q = {0,0,0,1}) {
    for (int eye=0;eye<2;++eye) {
        views[eye] = {XR_TYPE_VIEW};
        views[eye].pose = {q,{eye ? .032f : -.032f,1.6f,0}};
    }
}
static void Fixed() {
    XrView views[2]; Views(views);
    WorldHudAnchor anchor;
    XrPosef initial = {}, moved = {};
    Check(anchor.Latch(views) && anchor.Place(2,.1f,-.35f,initial), "initial anchor");
    Check(Near(initial.position.x,.1f) && Near(initial.position.y,1.25f) && Near(initial.position.z,-2), "initial placement");
    Views(views,{0,.70710678f,0,.70710678f});
    for (auto& view:views) view.pose.position.x += 3;
    Check(anchor.Latch(views) && anchor.Place(2,.1f,-.35f,moved), "latched anchor");
    Check(Near(moved.position.x,initial.position.x) && Near(moved.position.y,initial.position.y) &&
          Near(moved.position.z,initial.position.z) && Near(moved.orientation.y,0), "HUD followed the head");
    anchor = {};
    Check(anchor.Latch(views) && anchor.Place(2,.1f,-.35f,moved), "explicit reset");
    Check(Near(moved.position.x,1) && Near(moved.position.z,-.1f), "reset did not use new heading");
}
static XrQuaternionf Multiply(const XrQuaternionf& a,const XrQuaternionf& b) {
    return {a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,
            a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
            a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,
            a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z};
}
static void Upright() {
    constexpr float yaw=1.0471975512f;
    const XrQuaternionf qy={0,sinf(yaw*.5f),0,cosf(yaw*.5f)};
    const XrQuaternionf pitch={sinf(.25f),0,0,cosf(.25f)}, roll={0,0,sinf(.35f),cosf(.35f)};
    const auto q=Multiply(Multiply(qy,pitch),roll);
    XrView views[2]; Views(views,q);
    views[1].pose.orientation={-q.x,-q.y,-q.z,-q.w};
    WorldHudAnchor anchor; XrPosef pose;
    Check(anchor.Latch(views) && anchor.Place(2,0,0,pose), "hemisphere-safe average");
    Check(Near(pose.orientation.x,0) && Near(pose.orientation.z,0) &&
          Near(pose.orientation.y,qy.y) && Near(pose.orientation.w,qy.w), "HUD retained head pitch/roll or wrong yaw");
    Check(Near(pose.position.x,-2*sinf(yaw)) && Near(pose.position.z,-2*cosf(yaw)), "yaw transform");
}
static void Safety() {
    XrView views[2]; WorldHudAnchor anchor; XrPosef pose;
    Check(!anchor.Latch(nullptr) && !anchor.Place(2,0,0,pose), "missing pose accepted");
    Views(views); views[0].pose.position.x=std::numeric_limits<float>::infinity();
    Check(!anchor.Latch(views) && !anchor.valid,"nonfinite eye accepted");
    Views(views,{0,0,0,0}); Check(!anchor.Latch(views),"zero quaternion accepted");
    Views(views,{.70710678f,0,0,.70710678f}); Check(!anchor.Latch(views),"vertical look has undefined heading");
    Views(views); Check(anchor.Latch(views),"valid pose rejected after invalid samples");
    Check(!anchor.Place(0,0,0,pose) && !anchor.Place(-1,0,0,pose) &&
          !anchor.Place(std::numeric_limits<float>::quiet_NaN(),0,0,pose) &&
          !anchor.Place(2,std::numeric_limits<float>::infinity(),0,pose),"invalid layout accepted");
}
int main(int argc,char** argv) {
    try {
        const std::string test=argc>1?argv[1]:"fixed";
        if(test=="fixed") Fixed(); else if(test=="upright") Upright();
        else if(test=="safety") Safety(); else throw std::runtime_error("unknown case");
        printf("PASS: world HUD %s\n",test.c_str()); return 0;
    } catch(const std::exception& error) { fprintf(stderr,"FAIL: %s\n",error.what()); return 1; }
}
