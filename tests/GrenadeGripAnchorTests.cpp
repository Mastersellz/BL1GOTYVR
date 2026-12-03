#include "../src/input/GrenadeGripAnchor.hpp"
#include <cstdio>
#include <limits>
#include <stdexcept>
using namespace bl1gotyvr;
using namespace player;
using namespace input;
static void Check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
static void Near(Vec3 a,Vec3 b) { Check((a-b).length()<.001f,"local anchor changed under rigid transport"); }
int main() {
    try {
        const GrenadeGripAnchorKey key{0x10000,0x20000,0x30000,0x40000,0x50000,0x60000,7};
        const Vec3 local{2,9,-6};
        const auto initial=QuatFromAxisAngle(Vec3{.4f,.7f,.2f}.normalized(),.8f);
        GrenadeGripAnchor anchor;
        Check(CaptureGrenadeGripAnchor(key,RotateByQuat(initial,local),initial,100,1000,anchor),"capture rejected");
        Near(anchor.localOffset,local);
        for(int step=0;step<120;++step) {
            const auto q=QuatFromAxisAngle(Vec3{.4f,.7f,.2f}.normalized(),step*.13f);
            Vec3 actual;
            Check(TransportGrenadeGripAnchor(anchor,key,q,100,1100,actual),"fresh transport rejected");
            Near(actual,RotateByQuat(q,local));
            // Position comes ONLY from the current target, not a cached world origin.
            const Vec3 target{float(step)*40,-3000,500};
            Near(target+actual,target+RotateByQuat(q,local));
        }
        const Vec3 sentinel{91,92,93}; Vec3 output=sentinel;
        auto reject=[&](GrenadeGripAnchor a,GrenadeGripAnchorKey k,Quat q,float scale,uint64_t now) {
            output=sentinel;
            Check(!TransportGrenadeGripAnchor(a,k,q,scale,now,output),"invalid/stale anchor accepted");
            Near(output,sentinel);
        };
        for(int field=0;field<7;++field) {
            auto other=key;
            switch(field) {
                case 0: ++other.controller; break; case 1: ++other.pawn; break;
                case 2: ++other.weapon; break; case 3: ++other.component; break;
                case 4: ++other.mesh; break; case 5: ++other.pose; break;
                case 6: ++other.token; break;
            }
            reject(anchor,other,initial,100,1100);
        }
        Check(TransportGrenadeGripAnchor(anchor,key,initial,100,1500,output),"TTL boundary rejected");
        reject(anchor,key,initial,100,1501); reject(anchor,key,initial,100,999);
        reject(anchor,key,initial,101,1100); reject(anchor,key,initial,0,1100);
        const float nan=std::numeric_limits<float>::quiet_NaN();
        reject(anchor,key,initial,nan,1100);
        reject(anchor,key,{0,0,0,0},100,1100); reject(anchor,key,{nan,0,0,1},100,1100);
        auto broken=anchor; broken.localOffset.x=nan; reject(broken,key,initial,100,1100);
        broken=anchor; broken.valid=false; reject(broken,key,initial,100,1100);
        broken=anchor; broken.localOffset={100,0,0}; reject(broken,key,initial,100,1100);
        auto badKey=key; badKey.token=0;
        Check(!CaptureGrenadeGripAnchor(badKey,local,initial,100,1000,anchor) && !anchor.valid,"failed capture kept old anchor");
        Check(!CaptureGrenadeGripAnchor(key,{29,0,0},initial,100,1000,anchor),"reach guard relaxed");
        Check(!CaptureGrenadeGripAnchor(key,{nan,0,0},initial,100,1000,anchor),"nonfinite capture accepted");
        Check(!CaptureGrenadeGripAnchor(key,local,initial,100,0,anchor),"zero clock accepted");
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
