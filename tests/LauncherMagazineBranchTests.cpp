#include "../src/input/LauncherMagazineBranch.hpp"
#include <algorithm>
#include <array>
#include <cstdio>
#include <fstream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

using namespace bl1gotyvr::input;
using namespace bl1gotyvr::player;
static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
static constexpr LauncherBranchBone schema[] = {
    {"b_body",0},{"b_barrel",0},{"b_door1",0},{"b_door2",0},{"b_mag",0},{"b_handle",4}};
static LauncherBranchIdentity Identity() {
    return {{0x10000,0x20000,0x30000,0x40000,4,6},0x50000,1};
}
static void Frame(const Quat& q, const Vec3& position, const Vec3& scale, float (&out)[16]) {
    std::memset(out,0,sizeof(out));
    const Vec3 axes[] = {{scale.x,0,0},{0,scale.y,0},{0,0,scale.z}};
    for (int row=0;row<3;++row) {
        const auto axis=RotateByQuat(q,axes[row]);
        out[row*4]=axis.x; out[row*4+1]=axis.y; out[row*4+2]=axis.z;
    }
    out[12]=position.x; out[13]=position.y; out[14]=position.z; out[15]=1;
}
static void CheckRejections(const float (&root)[16], const float (&handle)[16]) {
    LauncherBranchCapture capture;
    const auto key=Identity();
    Check(CaptureLauncherBranch(key,schema,root,handle,capture),"usable pair rejected");
    LauncherBranchPlan plan;
    for (int field=0;field<9;++field) {
        auto other=key;
        switch(field) {
        case 0: ++other.pose.weapon; break;
        case 1: ++other.pose.component; break;
        case 2: ++other.pose.mesh; break;
        case 3: ++other.pose.poseData; break;
        case 4: --other.pose.bone; break;
        case 5: ++other.pose.count; break;
        case 6: ++other.magazinePart; break;
        case 7: ++other.selectionGeneration; break;
        case 8: other.selectionGeneration=0; break;
        }
        Check(!BuildLauncherBranchMove(capture,other,root,plan) && !plan.valid,
            "changed weapon/component/mesh/palette/part/generation accepted");
        Check(!BuildLauncherBranchRestore(capture,other,plan) && !plan.valid,
            "stale restore accepted");
    }
    for (int fault=0;fault<9;++fault) {
        float bad[16]; std::memcpy(bad,root,sizeof(bad));
        switch(fault) {
        case 0: for(int i=0;i<12;++i) bad[i]=0; break;
        case 1: bad[4]=bad[0]; bad[5]=bad[1]; bad[6]=bad[2]; break;
        case 2: for(int i=0;i<3;++i) bad[i]=-bad[i]; break;
        case 3: bad[0]=std::numeric_limits<float>::quiet_NaN(); break;
        case 4: bad[12]=std::numeric_limits<float>::infinity(); break;
        case 5: bad[3]=.1f; break;
        case 6: bad[15]=0; break;
        case 7: bad[7]=.0001f; break;
        case 8: bad[15]=1.01f; break;
        }
        Check(!BuildLauncherBranchMove(capture,key,bad,plan) && !plan.valid,
            "invalid target produced a plan");
        LauncherBranchCapture rejected=capture;
        Check(!CaptureLauncherBranch(key,schema,bad,handle,rejected) && !rejected.valid,
            "invalid magazine promoted or stale capture retained");
        rejected=capture;
        Check(!CaptureLauncherBranch(key,schema,root,bad,rejected) && !rejected.valid,
            "invalid handle promoted or stale capture retained");
    }
    LauncherBranchBone wrong[6]; std::copy(std::begin(schema),std::end(schema),wrong);
    wrong[5].parent=0;
    Check(!CaptureLauncherBranch(key,wrong,root,handle,capture) && !capture.valid,
        "non-descendant handle accepted");
    std::copy(std::begin(schema),std::end(schema),wrong); wrong[4].name="b_body";
    Check(!CaptureLauncherBranch(key,wrong,root,handle,capture),"body substituted for magazine");
    Check(CaptureLauncherBranch(key,schema,root,handle,capture),"valid recapture/retry failed");
    Check(BuildLauncherBranchMove(capture,key,root,plan),"valid retry failed");
}

struct Vertex { int bone; Vec3 point; };
int main(int argc, char** argv) {
    try {
        Check(argc==2,"need pinned offline CPU fixture");
        std::ifstream input(argv[1]);
        std::string marker,digest;
        int bones=0,count=0;
        Check(bool(input>>marker>>digest>>bones>>count),"truncated fixture header");
        Check(marker=="BL1_LAUNCHER_CPU_V1" && bones==6 && count==1023 &&
            digest=="514d7ee0958d60562e412889e15a2f1610abd99ac831149bf2d66750d3e160aa",
            "wrong fixture identity");
        float seated[6][16] = {};
        for(int bone=0;bone<6;++bone) {
            std::string name; int parent=-1; Quat q; Vec3 position;
            Check(bool(input>>name>>parent>>q.x>>q.y>>q.z>>q.w>>position.x>>position.y>>position.z),
                "truncated reference skeleton");
            Check(name==schema[bone].name && parent==schema[bone].parent,"reference topology mismatch");
            float local[16]; Frame(q.normalized(),position,{1,1,1},local);
            if(bone==0) std::memcpy(seated[bone],local,sizeof(local));
            else MultiplyLauncherBranchFrames(local,seated[parent],seated[bone]);
        }
        std::vector<Vertex> vertices;
        int weights[6] = {};
        for(int i=0;i<count;++i) {
            int index=-1; Vertex v;
            Check(bool(input>>index>>v.bone>>v.point.x>>v.point.y>>v.point.z),"truncated CPU vertex");
            Check(index==i && v.bone>=0 && v.bone<6,"bad CPU vertex identity");
            ++weights[v.bone]; vertices.push_back(v);
        }
        input>>std::ws; Check(input.eof(),"unexpected fixture tail");
        Check(weights[4]==245 && weights[5]==24,"original magazine/handle weights changed");
        CheckRejections(seated[4],seated[5]);
        float worst=0;
        unsigned samples=0;
        // Controlled affine replay, NOT observations of native animation or GPU pixels.
        // Reconstructing reference frames here does not authorize zero-scale recovery.
        for(int equip=0;equip<3;++equip) for(int step=0;step<36;++step) {
            const float scale= equip==0 ? .864f : equip==1 ? 1.f : 1.2f;
            float component[16];
            Frame(QuatFromAxisAngle({.2f,.5f,.7f},step*.11f),{50,-100,30},
                {scale,scale*.9f,scale*1.1f},component);
            float resident[6][16];
            for(int b=0;b<6;++b) MultiplyLauncherBranchFrames(seated[b],component,resident[b]);
            LauncherBranchCapture capture;
            Check(CaptureLauncherBranch(Identity(),schema,resident[4],resident[5],capture),
                "scaled/rotated pair rejected");
            float target[16];
            // Carried, extracted, thrown and return locations/rotations, in component
            // coordinates. No controller/contact offsets or live motion are inferred.
            Frame(QuatFromAxisAngle({.3f,.8f,.2f},step*.19f),
                {float(step*4),float(-step*2),float(70-step*step*.1f)},
                {scale,scale*.9f,scale*1.1f},target);
            LauncherBranchPlan plan;
            Check(BuildLauncherBranchMove(capture,Identity(),target,plan),"branch move rejected");
            float moved[6][16]; std::memcpy(moved,resident,sizeof(moved));
            for(int i=0;i<2;++i)
                std::memcpy(moved[plan.bones[i]],plan.componentFrames[i],sizeof(moved[0]));
            Check(std::memcmp(resident,moved,4*sizeof(moved[0]))==0,"body/barrel/doors moved");
            for(const auto& v:vertices) {
                const auto original=TransformPosePoint(component,v.point);
                Vec3 vertexLocal;
                Check(InversePosePoint(resident[v.bone],original,vertexLocal),"bad original frame");
                const auto actual=TransformPosePoint(moved[v.bone],vertexLocal);
                Vec3 expected=original;
                if(v.bone==4 || v.bone==5) {
                    Vec3 rootLocal;
                    Check(InversePosePoint(resident[4],original,rootLocal),"bad magazine frame");
                    expected=TransformPosePoint(target,rootLocal);
                }
                const float error=(actual-expected).length();
                worst=std::max(worst,error);
                Check(error<.002f,"vertex did not follow whole magazine branch or fixed geometry moved");
            }
            Check(BuildLauncherBranchRestore(capture,Identity(),plan),"branch restore rejected");
            for(int i=0;i<2;++i)
                std::memcpy(moved[plan.bones[i]],plan.componentFrames[i],sizeof(moved[0]));
            Check(std::memcmp(resident,moved,sizeof(moved))==0,"restore not byte-exact for both pieces");
            // Each subsequent carry/drop plan derives from the same pristine capture,
            // not the already displaced palette: no accumulating drift.
            Check(BuildLauncherBranchMove(capture,Identity(),target,plan),"repeat move rejected");
            ++samples;
        }
        std::printf("{\"offlineAffineSamples\":%u,\"cpuVertices\":1023,\"magazineVertices\":245,"
            "\"handleVertices\":24,\"maxVertexErrorUU\":%.9g,\"restoreByteExact\":true,"
            "\"runtimeIntegrated\":false,\"nativePoseRecoveryVerified\":false}\n",samples,worst);
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
