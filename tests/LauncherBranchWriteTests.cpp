#include "../src/input/LauncherBranchWrite.hpp"
#include <cstdio>
#include <stdexcept>

using namespace bl1gotyvr::input;
static void Check(bool value,const char* message) { if(!value) throw std::runtime_error(message); }
struct Harness {
    LauncherBranchWriteGate gate;
    LauncherBranchPlan plan;
    LauncherBranchPair resident,original;
    int writes=0,reads=0,gateReads=0;
    size_t prefix=128;
    bool firstOk=true,rollbackOk=true,corrupt=false,loseAfterWrite=false,readbackFails=false,snapshotChanges=false;
    Harness() {
        gate.target={{0x10000,0x20000,0x30000,0x40000,4,6},0x50000,1};
        gate.reference={{0x10000,0x70000,0x30000,0x80000,4,6},0x50000,1};
        gate.targetLocalData=0x60000;gate.referenceLocalData=0x90000;
        gate.animationTree=0xa0000;gate.scaleControl=0xb0000;gate.poseEpoch=1;
        plan.identity=gate.target;plan.valid=true;
        for(int i=0;i<2;++i) {
            resident.frames[i][12]=7;resident.frames[i][15]=1;
            auto& frame=plan.componentFrames[i];frame[0]=frame[5]=frame[10]=frame[15]=1;
            frame[12]=10+i;frame[13]=20;frame[14]=30;
        }
        original=resident;
    }
    LauncherBranchWriteReceipt Run(LauncherBranchWritePurpose purpose=LauncherBranchWritePurpose::PhysicalPiece) {
        return WriteLauncherBranchPair(gate,plan,
            [&](LauncherBranchWriteGate& out) {
                ++gateReads;out=gate;
                if(loseAfterWrite && writes) ++out.target.selectionGeneration;
                return true;
            },
            [&](uintptr_t address,LauncherBranchPair& out) {
                Check(address==gate.target.pose.poseData+4*64,"read escaped target mag/handle range");
                ++reads;
                if(readbackFails && writes) return false;
                out=resident;
                if(snapshotChanges && reads==2) out.frames[0][12]+=1;
                return true;
            },
            [&](uintptr_t address,const LauncherBranchPair& payload) {
                Check(address==gate.target.pose.poseData+4*64,"write escaped target mag/handle range");
                Check(address!=gate.reference.pose.poseData+4*64,"reference component was written");
                ++writes;
                const size_t count=writes==1 ? prefix : rollbackOk ? sizeof(payload) : 64;
                std::memcpy(&resident,&payload,count);
                if(corrupt && writes==1) resident.frames[1][14]=1234;
                return LauncherBranchWriteResult{writes==1 ? firstOk : rollbackOk,count};
            },purpose);
    }
};
int main() {
    try {
        {
            Harness h;const auto result=h.Run();
            Check(result.CommittedFor(h.gate) && h.writes==1,"complete pair not acknowledged");
            Check(std::memcmp(h.resident.frames,h.plan.componentFrames,sizeof(h.resident))==0,"ack without exact readback");
            auto changed=h.gate;++changed.poseEpoch;
            Check(!result.CommittedFor(changed),"receipt survived a pose epoch change");
            changed=h.gate;++changed.scaleControl;
            Check(!result.CommittedFor(changed),"receipt survived scale-control ownership change");
        }
        for(size_t prefix : {size_t(3),size_t(64),size_t(96),size_t(128)}) {
            Harness h;h.prefix=prefix;h.firstOk=false;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::RolledBack && !result.CommittedFor(h.gate),"failed prefix counted as commit");
            Check(h.writes==2 && std::memcmp(&h.resident,&h.original,sizeof(h.original))==0,"original pair not restored together");
        }
        {
            Harness h;h.prefix=0;h.firstOk=false;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::UnchangedAfterFailure && h.writes==1,"unchanged failure retried blindly");
        }
        {
            Harness h;h.loseAfterWrite=true;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::OwnershipChanged && h.writes==1,"new owner was acknowledged or rolled back");
        }
        {
            Harness h;h.corrupt=true;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::FailureNotRestored && h.writes==1,"foreign animation data overwritten");
        }
        {
            Harness h;h.prefix=64;h.firstOk=false;h.rollbackOk=false;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::FailureNotRestored && !result.CommittedFor(h.gate),"partial rollback acknowledged");
        }
        {
            Harness h;h.readbackFails=true;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::FailureNotRestored && h.writes==1,"unreadable result caused blind rollback");
        }
        {
            Harness h;h.snapshotChanges=true;const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::SnapshotChanged && h.writes==0,"unstable pre-write snapshot accepted");
        }
        for(int fault=0;fault<5;++fault) {
            Harness h;
            if(fault==0) h.gate.reference.pose.weapon++;
            if(fault==1) h.gate.referenceLocalData=h.gate.targetLocalData;
            if(fault==2) h.plan.identity.pose.poseData++;
            if(fault==3) h.plan.componentFrames[1][0]=0;
            if(fault==4) h.gate.poseEpoch=0;
            const auto result=h.Run();
            Check(result.status==LauncherBranchWriteStatus::Invalid && h.writes==0,"invalid plan/binding was written");
        }
        {
            Harness h;std::memcpy(h.plan.componentFrames,h.original.frames,sizeof(h.plan.componentFrames));
            Check(h.Run().status==LauncherBranchWriteStatus::Invalid && h.writes==0,"hidden pair promoted as physical piece");
            Check(h.Run(LauncherBranchWritePurpose::NativeHiddenRestore).CommittedFor(h.gate),"explicit native restore rejected");
        }
        for(int fault=0;fault<3;++fault) {
            Harness h;std::memcpy(h.plan.componentFrames,h.original.frames,sizeof(h.plan.componentFrames));
            if(fault==0) h.plan.componentFrames[1][0]=1;
            if(fault==1) h.plan.componentFrames[1][12]+=1;
            if(fault==2) h.plan.componentFrames[1][15]=0;
            Check(h.Run(LauncherBranchWritePurpose::NativeHiddenRestore).status==LauncherBranchWriteStatus::Invalid && h.writes==0,
                "invalid/noncollapsed pair accepted as native hidden restore");
        }
        std::puts("Launcher pair write/ack/rollback contracts passed; fake memory only, no runtime integration");
        return 0;
    } catch(const std::exception& error) {std::fprintf(stderr,"%s\n",error.what());return 1;}
}
