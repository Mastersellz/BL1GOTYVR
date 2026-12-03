#include "../src/input/LauncherMagazineRuntime.hpp"
#include "../src/camera/UE3Scanner.hpp"
#include <cstdio>
#include <fstream>
#include <stdexcept>
#include <string>

namespace bl1gotyvr::camera { UE3Globals GetUE3GlobalsSnapshot() {return {};} }
namespace bl1gotyvr::input {
WeaponAimSystem& WeaponAimSystem::Instance() {static WeaponAimSystem system;return system;}
PlayerIdentitySnapshot WeaponAimSystem::GetPlayerIdentity() {return {};}
}
using namespace bl1gotyvr::input;
static void Check(bool value,const char* message) {if(!value) throw std::runtime_error(message);}
static void ReadView(std::istream& in,LauncherNativeBranchView& view) {
    for(auto& atom:view.atoms) {
        for(float& v:atom.rotation) Check(bool(in>>v),"truncated q");
        for(float& v:atom.position) Check(bool(in>>v),"truncated p");
        Check(bool(in>>atom.scale),"truncated scale");
    }
    for(auto& frame:view.componentFrames) for(float& v:frame) Check(bool(in>>v),"truncated matrix");
}
struct Fake {
    LauncherNativeBranchView target,reference,original;
    LauncherPoseContext context;
    uint64_t now=2000,epoch=0;
    int writes=0,reads=0,failWrite=0;
    bool bound=true,changeOwnerAfterWrite=false;
    Fake(const char* fixture) {
        std::ifstream in(fixture);std::string marker,sha;in>>marker>>sha;
        Check(marker=="BL1_NATIVE_LAUNCHER_PAIR_V1","bad fixture");
        ReadView(in,target);ReadView(in,reference);
        target.identity={{0x10000,0x20000,0x30000,0x40000,4,6},0x50000,1};target.localData=0x60000;
        reference.identity={{0x10000,0x70000,0x30000,0x80000,4,6},0x50000,1};reference.localData=0x90000;
        original=target;
        context.local={0xa0000,0xb0000,0x10000,1,true,true};context.key=target.identity.pose;
        context.matrixOffset=0xa0;context.poseMs=context.nowMs=now;
        context.componentMatrix[0]=context.componentMatrix[5]=context.componentMatrix[10]=context.componentMatrix[15]=1;
    }
    void NativeTick() {std::memcpy(target.componentFrames,original.componentFrames,sizeof(target.componentFrames));}
    LauncherBranchWriteGate Gate() const {
        return {target.identity,reference.identity,target.localData,reference.localData,0xc0000,0xd0000,epoch};
    }
    LauncherMagazineIo Io() {
        return {this,
            [](void* state,const PlayerIdentitySnapshot& local,const MagazinePoseKey& key,uint64_t now,LauncherRuntimeSnapshot& out) {
                auto& f=*static_cast<Fake*>(state);
                if(!f.bound || local.weapon!=f.target.identity.pose.weapon || !(key==f.context.key)) return false;
                ++f.epoch;out.target=f.target;out.reference=f.reference;out.gate=f.Gate();out.observedMs=now;return true;
            },
            [](void* state,const LauncherRuntimeSnapshot& expected,uint64_t now,LauncherBranchWriteGate& out) {
                auto& f=*static_cast<Fake*>(state);
                if(!f.bound || now<expected.observedMs || now-expected.observedMs>500 || expected.gate!=f.Gate()) return false;
                out=f.Gate();return true;
            },
            [](void* state,uintptr_t address,void* out,size_t size) {
                auto& f=*static_cast<Fake*>(state);++f.reads;
                if(address==f.context.key.poseData+4*64 && size==128) {
                    std::memcpy(out,f.target.componentFrames+4,size);return true;
                }
                if(address==f.context.key.component+f.context.matrixOffset && size==64) {
                    std::memcpy(out,f.context.componentMatrix,size);return true;
                }
                throw std::runtime_error("unexpected runtime read range");
            },
            [](void* state,uintptr_t address,const LauncherBranchPair& pair) {
                auto& f=*static_cast<Fake*>(state);++f.writes;
                Check(address==f.context.key.poseData+4*64,"runtime wrote outside first-person branch");
                const bool failed=f.failWrite==f.writes;
                const size_t count=failed ? 64 : 128;
                std::memcpy(f.target.componentFrames+4,&pair,count);
                if(f.changeOwnerAfterWrite) f.bound=false;
                return LauncherBranchWriteResult{!failed,count};
            },
            [](void* state) {return static_cast<Fake*>(state)->now;}};
    }
};
int main(int argc,char** argv) {
    try {
        Check(argc==2,"need captured paired fixture");
        Fake f(argv[1]);LauncherMagazineRuntime runtime(f.Io());
        float bone[16];LauncherBranchCapture capture;
        Check(!runtime.ReadPhysicalPose(f.context,bone,capture),"unknown/hidden piece became ready before write");
        Check(runtime.Paint(f.context) && runtime.SeatedReceipt(f.context),"idle branch could not materialize/acknowledge");
        Check(runtime.ReadPhysicalPose(f.context,bone,capture) && capture.valid,"painted pair not available");
        const auto seated=capture;
        Check(LauncherNativeFrameMatches(bone,f.reference.componentFrames[4]),"native reference seat altered");
        // Same callback can run twice before the engine recomputes; only our
        // exactly attributable previous pair is normalized to its saved native pose.
        Check(runtime.Paint(f.context),"owned pair could not reapply without a native tick");
        f.NativeTick();
        Check(!runtime.ReadPhysicalPose(f.context,bone,capture),"old receipt survived the native reset of the pair");
        Check(runtime.Paint(f.context) && runtime.ReadPhysicalPose(f.context,bone,capture),"native tick recovery failed");
        float carried[16];std::memcpy(carried,seated.seated[0],sizeof(carried));carried[12]+=35;carried[14]+=10;
        Check(runtime.Paint(f.context,carried,&seated,1),"carried pair paint failed");
        Check(runtime.ReadPhysicalPose(f.context,bone,capture) && LauncherNativeFrameMatches(bone,carried),
            "carried position reader returned the well instead of the actual mag");
        Check(!runtime.SeatedReceipt(f.context),"carry receipt accepted for seating/refill");
        Check(std::memcmp(f.target.componentFrames,f.original.componentFrames,4*64)==0,"body/barrel/doors changed");
        Check(std::memcmp(f.target.atoms,f.original.atoms,sizeof(f.target.atoms))==0,"LocalAtoms/control scale was written");
        float thrown[16];std::memcpy(thrown,carried,sizeof(thrown));thrown[13]-=70;
        Check(runtime.Paint(f.context,thrown,&seated,2),"thrown pair paint failed");
        Check(runtime.ReadPhysicalPose(f.context,bone,capture) && LauncherNativeFrameMatches(bone,thrown),"throw did not transport both pieces");
        Check(runtime.Paint(f.context,nullptr,&seated,0) && runtime.SeatedReceipt(f.context),"paired same/fresh seating not acknowledged");
        f.NativeTick();f.failWrite=f.writes+1;
        Check(!runtime.Paint(f.context,carried,&seated,1),"partial launcher write counted as available");
        Check(!runtime.ReadPhysicalPose(f.context,bone,capture) && !runtime.SeatedReceipt(f.context),"partial write receipt reached readiness/refill");
        Check(std::memcmp(f.target.componentFrames,f.original.componentFrames,sizeof(f.target.componentFrames))==0,"partial write did not roll back exactly");
        Check(runtime.Paint(f.context,carried,&seated,1),"paired write could not retry after failure");
        f.now+=501;f.context.nowMs=f.now;
        Check(!runtime.ReadPhysicalPose(f.context,bone,capture),"stale receipt survived freshness limit");
        f.context.poseMs=f.now;f.NativeTick();
        Check(runtime.Paint(f.context),"fresh proof not recovered after timeout");
        ++f.target.identity.selectionGeneration;++f.reference.identity.selectionGeneration;f.NativeTick();
        const int before=f.writes;
        Check(!runtime.Paint(f.context,carried,&seated,1) && f.writes==before,"old carried magazine crossed part/binding generation");
        Check(runtime.Paint(f.context),"new binding could not rebuild idle reference");
        f.NativeTick();f.changeOwnerAfterWrite=true;
        Check(!runtime.Paint(f.context),"ownership change after write accepted");
        Check(!runtime.ReadPhysicalPose(f.context,bone,capture),"lost owner remained available");
        Fake blocked(argv[1]);auto partial=blocked.Io();partial.read=nullptr;
        LauncherMagazineRuntime closed(partial);
        Check(!closed.Paint(blocked.context) && blocked.writes==0 && blocked.reads==0,"partial test override fell through to native I/O");
        {
            Fake idle(argv[1]);LauncherMagazineRuntime nativeIdle(idle.Io());
            Check(nativeIdle.RestoreNative(idle.context),"untouched idle restoration failed");
            Check(nativeIdle.ReadContactPose(idle.context,bone,capture) && capture.valid,"native idle lacks validated contact geometry");
            Check(idle.writes==0 && std::memcmp(idle.target.componentFrames,idle.original.componentFrames,sizeof(idle.target.componentFrames))==0,
                "idle contact preparation materialized/shifted native hidden geometry");
            Check(!nativeIdle.ReadPhysicalPose(idle.context,bone,capture),"virtual idle contact issued a physical receipt");
            Check(nativeIdle.ReadContactPose(idle.context,bone,capture),"acquisition reference disappeared");
            const auto grabbed=capture;
            Check(nativeIdle.Paint(idle.context,nullptr,&grabbed,1),"explicit grab not materialized");
            Check(nativeIdle.ReadPhysicalPose(idle.context,bone,capture),"grab lacked paired physical readback");
            idle.failWrite=idle.writes+1;
            Check(!nativeIdle.RestoreNative(idle.context),"partial native restore reported success");
            Check(!nativeIdle.ReadPhysicalPose(idle.context,bone,capture),"failed native restore retained a physical receipt");
            Check(nativeIdle.RestoreNative(idle.context),"own pair did not restore the actual native hidden state after retry");
            Check(!nativeIdle.ReadPhysicalPose(idle.context,bone,capture) && !nativeIdle.SeatedReceipt(idle.context),
                "native hidden restore counted as usable/seated receipt");
            Check(LauncherNativeFrameMatches(idle.target.componentFrames[4],idle.original.componentFrames[4]) &&
                LauncherNativeFrameMatches(idle.target.componentFrames[5],idle.original.componentFrames[5]),"native idle pair changed");
            const int count=idle.writes;
            for(int repeat=0;repeat<8;++repeat) Check(nativeIdle.RestoreNative(idle.context),"idle retry failed");
            Check(idle.writes==count,"repeated idle callbacks kept writing the branch");
            Check(nativeIdle.ReadContactPose(idle.context,bone,capture),"restored native contact not reacquirable");
        }
        for (int fault=0;fault<3;++fault) {
            Fake posed(argv[1]);LauncherMagazineRuntime runtimePosed(posed.Io());
            if(fault<2) posed.reference.atoms[4].position[1]+=2.f;
            if(fault==1) {
                posed.target.atoms[4].position[1]+=2.f;
                float mag[16],handle[16];
                Check(LauncherAtomMatrix(posed.target.atoms[4],mag) && LauncherAtomMatrix(posed.target.atoms[5],handle),"posed target atoms");
                MultiplyLauncherBranchFrames(mag,posed.target.componentFrames[0],posed.target.componentFrames[4]);
                MultiplyLauncherBranchFrames(handle,posed.target.componentFrames[4],posed.target.componentFrames[5]);
            }
            if(fault==2) {
                posed.reference.atoms[5].rotation[0]=posed.reference.atoms[5].rotation[1]=0;
                posed.reference.atoms[5].rotation[2]=std::sin(.1f);posed.reference.atoms[5].rotation[3]=std::cos(.1f);
            }
            float mag[16],handle[16];
            Check(LauncherAtomMatrix(posed.reference.atoms[4],mag) && LauncherAtomMatrix(posed.reference.atoms[5],handle),"posed reference atoms");
            MultiplyLauncherBranchFrames(mag,posed.reference.componentFrames[0],posed.reference.componentFrames[4]);
            MultiplyLauncherBranchFrames(handle,posed.reference.componentFrames[4],posed.reference.componentFrames[5]);
            Check(!runtimePosed.ReadContactPose(posed.context,bone,capture) && posed.writes==0,
                "arbitrary animated third-person pose was promoted to a canonical seat");
        }
        {
            Fake scaled(argv[1]);LauncherMagazineRuntime scaledRuntime(scaled.Io());
            scaled.reference.atoms[4].scale=.864f;
            float mag[16],handle[16];
            Check(LauncherAtomMatrix(scaled.reference.atoms[4],mag) && LauncherAtomMatrix(scaled.reference.atoms[5],handle),"scaled reference");
            MultiplyLauncherBranchFrames(mag,scaled.reference.componentFrames[0],scaled.reference.componentFrames[4]);
            MultiplyLauncherBranchFrames(handle,scaled.reference.componentFrames[4],scaled.reference.componentFrames[5]);
            Check(scaledRuntime.ReadContactPose(scaled.context,bone,capture) && scaled.writes==0,"measured nonunit scale lost in idle preparation");
            Check(scaledRuntime.Paint(scaled.context,nullptr,&capture,1),"nonunit branch acquisition failed");
            Check(LauncherNativeFrameMatches(scaled.target.componentFrames[4],scaled.reference.componentFrames[4]),"reference scale replaced at acquisition");
        }
        {
            Fake moving(argv[1]);LauncherMagazineRuntime animated(moving.Io());
            Check(animated.Paint(moving.context),"animated baseline paint");
            Check(animated.ReadPhysicalPose(moving.context,bone,capture),"animated baseline capture");
            const auto held=capture;
            float desired[16];std::memcpy(desired,bone,sizeof(desired));desired[12]+=20;
            Check(animated.Paint(moving.context,desired,&held,1),"first animated carry paint");
            // Another native callback can alter LocalAtoms/root while leaving
            // the pair we wrote resident. It must not strand the held piece.
            moving.target.atoms[2].position[1]+=.25f;
            moving.target.atoms[5].position[2]+=.1f;
            moving.target.atoms[0].position[0]+=2.f;
            Check(LauncherAtomMatrix(moving.target.atoms[0],moving.target.componentFrames[0]),"new animated root");
            desired[12]+=10;
            Check(animated.Paint(moving.context,desired,&held,1),"exact owned pair stranded by a new native atom/body sample");
            Check(animated.ReadPhysicalPose(moving.context,bone,capture) && LauncherNativeFrameMatches(bone,desired),
                "animated carry failed to retain hand pose");
            desired[12]+=1;moving.failWrite=moving.writes+1;
            Check(!animated.Paint(moving.context,desired,&held,1),"partial carried write acknowledged");
            Check(!animated.ReadPhysicalPose(moving.context,bone,capture),"failed carry kept a physical receipt");
            desired[12]+=1;
            Check(animated.Paint(moving.context,desired,&held,1),"attributable rolled-back own pair could not retry without a native tick");
            // The same normalization must NEVER bless an unfamiliar pair.
            moving.target.componentFrames[4][12]+=3;
            const int writesBefore=moving.writes;
            Check(!animated.Paint(moving.context,desired,&held,1) && moving.writes==writesBefore,
                "unfamiliar resident override was normalized as our own");
        }
        std::puts("Launcher runtime capture/carry/throw/seat/readback/retry isolation passed on fake I/O; no game/runtime execution");
        return 0;
    } catch(const std::exception& error) {std::fprintf(stderr,"%s\n",error.what());return 1;}
}
