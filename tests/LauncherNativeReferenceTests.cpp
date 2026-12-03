#include "../src/input/LauncherNativeReference.hpp"
#include <algorithm>
#include <cstdio>
#include <fstream>
#include <limits>
#include <stdexcept>
#include <string>

using namespace bl1gotyvr::input;
static void Check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
static constexpr LauncherBranchBone schema[] = {
    {"b_body",0},{"b_barrel",0},{"b_door1",0},{"b_door2",0},{"b_mag",0},{"b_handle",4}};
static void ReadView(std::istream& in,LauncherNativeBranchView& view) {
    for(auto& atom:view.atoms) {
        for(float& v:atom.rotation) Check(bool(in>>v),"truncated quaternion");
        for(float& v:atom.position) Check(bool(in>>v),"truncated translation");
        Check(bool(in>>atom.scale),"truncated scale");
    }
    for(auto& frame:view.componentFrames)
        for(float& v:frame) Check(bool(in>>v),"truncated component matrix");
}
static void Keys(LauncherNativeBranchView& a,LauncherNativeBranchView& b) {
    a.identity={{0x10000,0x20000,0x30000,0x40000,4,6},0x50000,1};a.localData=0x60000;
    b.identity={{0x10000,0x70000,0x30000,0x80000,4,6},0x50000,1};b.localData=0x90000;
}
static void Rebuild(LauncherNativeBranchView& view) {
    Check(LauncherAtomMatrix(view.atoms[0],view.componentFrames[0]),"bad body atom");
    float mag[16],handle[16];
    Check(LauncherAtomMatrix(view.atoms[4],mag) && LauncherAtomMatrix(view.atoms[5],handle),"bad branch atoms");
    MultiplyLauncherBranchFrames(mag,view.componentFrames[0],view.componentFrames[4]);
    MultiplyLauncherBranchFrames(handle,view.componentFrames[4],view.componentFrames[5]);
}
static void Verify(const LauncherNativeBranchView& target,const LauncherNativeBranchView& reference) {
    LauncherBranchPlan plan;
    Check(PlanLauncherBranchFromNativeReference(target,reference,schema,plan) && plan.valid,"native reference pair rejected");
    float expected[16],local[16];
    Check(LauncherAtomMatrix(reference.atoms[4],local),"bad reference mag atom");
    MultiplyLauncherBranchFrames(local,target.componentFrames[0],expected);
    Check(LauncherNativeFrameMatches(plan.componentFrames[0],expected),"reference native scale/pose not preserved");
    float child[16]; Check(LauncherAtomMatrix(reference.atoms[5],child),"bad reference handle atom");
    MultiplyLauncherBranchFrames(child,expected,local);
    Check(LauncherNativeFrameMatches(plan.componentFrames[1],local),"native child did not follow recovered mag");
    float palette[6][16];std::memcpy(palette,target.componentFrames,sizeof(palette));
    for(int i=0;i<2;++i) std::memcpy(palette[plan.bones[i]],plan.componentFrames[i],sizeof(palette[0]));
    Check(std::memcmp(palette,target.componentFrames,4*sizeof(palette[0]))==0,"recovery changed body/barrel/doors");
    LauncherBranchCapture capture;
    Check(CaptureLauncherBranch(target.identity,schema,plan.componentFrames[0],plan.componentFrames[1],capture),
        "recovered pair cannot enter the existing two-piece planner");
    LauncherBranchPlan restore;
    Check(BuildLauncherBranchRestore(capture,target.identity,restore),"recovered seated restore rejected");
    Check(std::memcmp(plan.componentFrames,restore.componentFrames,sizeof(plan.componentFrames))==0,
        "recovered seated pair restore not byte-exact");
}
int main(int argc,char** argv) {
    try {
        Check(argc==2,"need captured native paired fixture");
        std::ifstream in(argv[1]);std::string marker,digest;
        Check(bool(in>>marker>>digest) && marker=="BL1_NATIVE_LAUNCHER_PAIR_V1" && digest.size()==64,"bad native fixture header");
        LauncherNativeBranchView target,reference;Keys(target,reference);ReadView(in,target);ReadView(in,reference);
        in>>std::ws;Check(in.eof(),"unexpected fixture tail");
        Verify(target,reference);
        Check(LauncherReferenceHasOriginalSeatGeometry(reference),"captured original reference does not match original RefSkeleton");
        {
            auto negated=reference;
            for (int bone:{4,5}) for (auto& v:negated.atoms[bone].rotation) v=-v;
            Check(LauncherReferenceHasOriginalSeatGeometry(negated),"equivalent quaternion sign rejected");
        }
        {
            auto hidden=target;
            hidden.atoms[4].position[0]-=43.f;hidden.atoms[4].position[2]-=75.f;
            Rebuild(hidden);
            LauncherBranchPlan plan;
            Check(!PlanLauncherBranchFromNativeReference(hidden,reference,schema,plan),
                "strict unbound geometry comparison silently accepted a different pose");
            Check(PlanLauncherBranchFromNativeReference(hidden,reference,schema,plan,
                    LauncherReferencePosePolicy::ValidatedHiddenControlCanonical),
                "validated hidden animation could not restore the real reference branch");
            Check(LauncherNativeFrameMatches(plan.componentFrames[0],reference.componentFrames[4]),
                "hidden animation offset was used instead of the real canonical branch");
        }
        Check(target.atoms[4].scale==0 && reference.atoms[4].scale>0,"not the captured suppressed/native-valid pair");
        // A different positive measured source scale must survive. There is no
        // unit-scale repair or source-to-target world-position copy in the helper.
        for(float scale : {.65f,.864f,1.2f}) for(int step=0;step<18;++step) {
            auto a=target,b=reference;
            b.atoms[4].scale=scale;b.atoms[5].scale=1.3f;
            a.atoms[5].scale=b.atoms[5].scale;
            a.atoms[0].scale=1.14f;b.atoms[0].scale=.87f;
            a.atoms[0].position[0]+=step*3.f;b.atoms[0].position[1]-=step*2.f;
            const float half=step*.1f;
            a.atoms[0].rotation[0]=0;a.atoms[0].rotation[1]=0;
            a.atoms[0].rotation[2]=std::sin(half);a.atoms[0].rotation[3]=std::cos(half);
            Rebuild(a);Rebuild(b);Verify(a,b);
        }
        for(int fault=0;fault<15;++fault) {
            auto a=target,b=reference;
            switch(fault) {
            case 0:++b.identity.pose.weapon;break;
            case 1:++b.identity.pose.mesh;break;
            case 2:++b.identity.magazinePart;break;
            case 3:++b.identity.selectionGeneration;break;
            case 4:b.identity.pose.component=a.identity.pose.component;break;
            case 5:b.identity.pose.poseData=a.identity.pose.poseData;break;
            case 6:b.localData=a.localData;break;
            case 7:b.localData=a.identity.pose.poseData;break;
            case 8:b.atoms[4].scale=0;Rebuild(b);break;
            case 9:b.componentFrames[5][0]=0;break;
            case 10:a.atoms[4].position[0]+=.1f;Rebuild(a);break;
            case 11:a.atoms[4].rotation[0]=.5f;break;
            case 12:a.componentFrames[4][12]+=1;break;
            case 13:a.atoms[4].scale=.1f;Rebuild(a);break;
            case 14:b.componentFrames[4][0]=std::numeric_limits<float>::quiet_NaN();break;
            }
            LauncherBranchPlan plan;plan.valid=true;
            Check(!PlanLauncherBranchFromNativeReference(a,b,schema,plan) && !plan.valid,
                "invalid/foreign/aliased/different-pose native reference promoted");
        }
        std::printf("{\"nativeDistinctCapturedPairs\":1,\"syntheticScaleBodyCases\":54,"
            "\"measuredReferenceScalePreserved\":true,\"runtimeIntegrated\":false,\"targetWrites\":false}\n");
        return 0;
    } catch(const std::exception& error) {std::fprintf(stderr,"%s\n",error.what());return 1;}
}
