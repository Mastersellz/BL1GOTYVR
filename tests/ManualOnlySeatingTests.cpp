#include <cstdio>
#include <cstdarg>
#include <stdexcept>
#include <vector>
#include <cstdint>
static bool refillOk=false;
static int refillCalls=0;
static bool launcher=false,launcherSeatOk=false;
static int launcherSeatCalls=0;
static std::vector<int> holds;
struct ShotgunReloadSequencer {
    enum class Phase { Idle,MagOut,NewMag,NeedMag };
    Phase phase=Phase::NewMag;
    uint64_t cooldownUntilMs=0,enteredPhaseMs=0;
    bool wellAnchorValid=true;
};
struct WeaponAimSystem {
    static WeaponAimSystem& Instance() { static WeaponAimSystem instance; return instance; }
    bool RefillEquippedWeaponClip() { ++refillCalls; return refillOk; }
    bool IsEquippedWeaponLauncher() { return launcher; }
};
struct Haptics { void SendHaptic(int,float,float) {} };
static void PublishMagHold(int mode) { holds.push_back(mode); }
static void Log(const char*,...) {}
static bool TrySeatLauncherMagazine() { ++launcherSeatCalls;return launcherSeatOk; }
static void Check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
int main() {
    try {
        ShotgunReloadSequencer seq;
        Haptics xrInput;
        const uint64_t nowMs=2000;
        // This lambda is extracted from the ACTUAL runtime InputHook.cpp at
        // configure time; tests do not reimplement its commit/failure policy.
#include "ManualOnlySeating.inc"
        refillOk=false;
        seatMag(true);
        Check(refillCalls==1 && seq.phase==ShotgunReloadSequencer::Phase::NewMag,
              "failed refill committed insertion or discarded manual ownership");
        Check(holds.empty() && seq.wellAnchorValid && seq.cooldownUntilMs==0,
              "failed refill detached magazine or committed seated state");
        refillOk=true;
        seatMag(true);
        Check(refillCalls==2 && seq.phase==ShotgunReloadSequencer::Phase::Idle,
              "fresh-mag manual retry did not commit after success");
        Check(holds==std::vector<int>{0} && !seq.wellAnchorValid && seq.cooldownUntilMs==2500,
              "successful insertion did not restore seated pose/cooldown");
        seq={}; seq.phase=ShotgunReloadSequencer::Phase::MagOut;
        refillCalls=0; holds.clear(); refillOk=false;
        seatMag(false);
        Check(refillCalls==0 && seq.phase==ShotgunReloadSequencer::Phase::Idle && holds==std::vector<int>{0},
              "same magazine tried to refill instead of seating unchanged");
        launcher=true;launcherSeatOk=false;launcherSeatCalls=0;
        seq={};refillCalls=0;holds.clear();refillOk=true;
        seatMag(true);
        Check(launcherSeatCalls==1 && refillCalls==0 && holds.empty() && seq.phase==ShotgunReloadSequencer::Phase::NewMag,
              "launcher refilled/advanced without acknowledgement of both seated pieces");
        launcherSeatOk=true;refillOk=false;
        seatMag(true);
        Check(refillCalls==1 && holds.empty() && seq.phase==ShotgunReloadSequencer::Phase::NewMag,
              "launcher lost fresh magazine on refill failure after seating acknowledgement");
        refillOk=true;seatMag(true);
        Check(refillCalls==2 && holds==std::vector<int>{0} && seq.phase==ShotgunReloadSequencer::Phase::Idle,
              "launcher fresh-mag retry did not complete after acknowledged seating/refill");
        seq={};seq.phase=ShotgunReloadSequencer::Phase::MagOut;holds.clear();refillCalls=0;
        launcherSeatOk=false;seatMag(false);
        Check(holds.empty() && refillCalls==0 && seq.phase==ShotgunReloadSequencer::Phase::MagOut,
              "same launcher magazine seated without paired write acknowledgement");
        launcherSeatOk=true;seatMag(false);
        Check(refillCalls==0 && holds==std::vector<int>{0} && seq.phase==ShotgunReloadSequencer::Phase::Idle,
              "same launcher magazine did not seat unchanged after retry");
        return 0;
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
}
