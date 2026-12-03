#include "../src/input/ManualReloadReadiness.hpp"
#include "../src/input/ManualReloadGuard.hpp"
#include <array>
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <string>
using namespace bl1gotyvr::input;
static void Check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
static const MagazinePoseKey key{0x10000,0x20000,0x30000,0x40000,2,9};
static bool Ready(const ManualReloadReadiness& state,uint64_t now) {
    return ManualReloadPoseAvailable(state,key.weapon,key.mesh,key.bone,key.count,now);
}
static void Matrices() {
    std::array<float,16> matrix{1,0,0,0,0,1,0,0,0,0,1,0,30,20,-10,1};
    Check(UsableReloadPieceMatrix(matrix.data()),"visible SMG matrix rejected");
    auto scaled=matrix; scaled[0]=.864f; scaled[5]=.918f;
    Check(UsableReloadPieceMatrix(scaled.data()),"native equip scale rejected");
    for(int mode=0;mode<5;++mode) {
        auto bad=matrix;
        if(mode==0) bad[0]=bad[5]=bad[10]=0;
        if(mode==1) bad[0]=std::numeric_limits<float>::quiet_NaN();
        if(mode==2) bad[15]=0;
        if(mode==3) { bad[4]=1; bad[5]=0; } // nonzero but collinear rows
        if(mode==4) bad[3]=.5f; // perspective matrix, not an affine bone
        Check(!UsableReloadPieceMatrix(bad.data()),"invalid/hidden/singular piece accepted");
    }
}
static void Freshness() {
    auto state=ObserveReloadPose({},key,true,true,false,1000,1000);
    Check(Ready(state,1000) && Ready(state,1500),"valid freshness boundary rejected");
    Check(!Ready(state,1501) && !Ready(state,999),"stale/future proof accepted");
    Check(!Ready(ObserveReloadPose(state,key,false,true,false,1001,1001),1001),"read failure kept old readiness");
    Check(!Ready(ObserveReloadPose(state,key,true,false,false,1001,1001),1001),"invalid piece kept old readiness");
    Check(!Ready(ObserveReloadPose({},key,true,true,false,0,1000),1000),"missing writer timestamp accepted");
    Check(!Ready(ObserveReloadPose({},key,true,true,false,1001,1000),1001),"future writer timestamp accepted");
    Check(!Ready(ObserveReloadPose({},key,true,true,false,499,1000),1000),"stale render pose promoted");
    auto invalid=state; invalid.observedMs=0;
    Check(!Ready(invalid,1000),"unpublished input sample accepted");
}
static void Identity() {
    const auto state=ObserveReloadPose({},key,true,true,false,1000,1000);
    Check(!ManualReloadPoseAvailable(state,key.weapon+8,key.mesh,key.bone,key.count,1000),"weapon swap reused proof");
    Check(!ManualReloadPoseAvailable(state,key.weapon,key.mesh+8,key.bone,key.count,1000),"mesh swap reused proof");
    Check(!ManualReloadPoseAvailable(state,key.weapon,key.mesh,key.bone+1,key.count,1000),"bone swap reused proof");
    Check(!ManualReloadPoseAvailable(state,key.weapon,key.mesh,key.bone,key.count+1,1000),"count mismatch reused proof");
    Check(!Ready({},1000),"missing piece blocked native reload");
    const auto invalid=ObserveReloadPose({},key,true,false,false,1000,1000);
    Check(!Ready(invalid,1000) && SuppressLocalVanillaReload(true,true,key.weapon,key.weapon),
          "invalid physical piece permitted vanilla reload");
    Check(Ready(state,1000) && SuppressLocalVanillaReload(true,true,key.weapon,key.weapon),
          "valid physical piece permitted vanilla reload");
}
static void Sequence() {
    auto state=ObserveReloadPose({},key,true,true,false,1000,1000);
    // Extract -> drop -> empty-well/pouch -> fresh insertion: visual overrides
    // may hide the bone; readiness belongs to the proven original piece/key.
    for(uint64_t time=1010;time<=4010;time+=10) {
        state=ObserveReloadPose(state,key,true,false,true,time,time);
        Check(Ready(state,time) && state.status==ReloadPoseStatus::OwnedSequence,
              "hidden owned magazine reset extraction/pouch sequence");
    }
    Check(!Ready(ObserveReloadPose({},key,true,false,true,1000,1000),1000),"idle invalid piece bypassed validation via owned phase");
    for(int field=0;field<6;++field) {
        auto other=key;
        switch(field) {
        case 0: ++other.weapon; break; case 1: ++other.component; break;
        case 2: ++other.mesh; break; case 3: ++other.poseData; break;
        case 4: ++other.bone; break; case 5: ++other.count; break;
        }
        const auto changed=ObserveReloadPose(state,other,true,false,true,4020,4020);
        Check(!ReloadPoseFresh(changed,4020),"owned sequence followed replaced piece");
    }
    Check(!Ready(ObserveReloadPose(state,key,true,false,true,4520,4520),4520),"expired ownership was resurrected");
    // Returning to idle always rechecks actual bone visibility, even same key.
    Check(!Ready(ObserveReloadPose(state,key,true,false,false,4020,4020),4020),"idle reused hidden owned proof");
    Check(Ready(ObserveReloadPose(state,key,true,true,false,4020,4020),4020),"valid seated SMG did not recover");
}
int main(int argc,char** argv) {
    try {
        Check(argc==2,"test case required");
        const std::string test=argv[1];
        if(test=="matrix") Matrices(); else if(test=="freshness") Freshness();
        else if(test=="identity") Identity(); else if(test=="sequence") Sequence();
        else Check(false,"unknown readiness case");
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
