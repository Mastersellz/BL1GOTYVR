#include "../src/input/ManualGrenadeBridge.hpp"
#include <cmath>
#include <cstdio>
#include <limits>
#include <stdexcept>

using namespace bl1gotyvr::input;
static void Check(bool value, const char* message) { if (!value) throw std::runtime_error(message); }
int main() {
    try {
        GrenadeRenderPhase phase;
        Check(BL1VRGrenadeRenderPhase(&phase, sizeof(phase)) == 1 && phase.abi == 1 && phase.bytes == 32 && !phase.active,
              "stereo-phase startup is not inactive ABI 1");
        Check(!BL1VRGrenadeRenderPhase(nullptr, sizeof(phase)) && !BL1VRGrenadeRenderPhase(&phase, sizeof(phase)-1),
              "invalid stereo-phase destination accepted");
        SetManualGrenadeRenderPhase(0x100000001ull, 0, true);
        BL1VRGrenadeRenderPhase(&phase, sizeof(phase));
        Check(phase.active && phase.pairSerial == 0x100000001ull && phase.eye == 0 && phase.updatedMs,
              "left-eye phase lost full 64-bit pair identity");
        SetManualGrenadeRenderPhase(0x100000001ull, 1, true);
        BL1VRGrenadeRenderPhase(&phase, sizeof(phase));
        Check(phase.active && phase.eye == 1 && phase.pairSerial == 0x100000001ull, "right-eye phase lost pair identity");
        SetManualGrenadeRenderPhase(0, 0, false);
        BL1VRGrenadeRenderPhase(&phase, sizeof(phase));
        Check(!phase.active && !phase.pairSerial, "abort retained an active stereo phase");
        SetManualGrenadeRenderPhase(100, 2, true);
        BL1VRGrenadeRenderPhase(&phase, sizeof(phase));
        Check(!phase.active, "invalid eye activated stereo phase");
        GrenadeCommand read;
        Check(BL1VRGrenadeRead(&read, sizeof(read)) == 1 && read.abi == 1 && read.mode == 0, "startup command is not neutral");
        Check(!BL1VRGrenadeRead(nullptr, sizeof(read)) && !BL1VRGrenadeRead(&read, sizeof(read) - 1), "invalid destination accepted");
        Check(!ManualGrenadeBackendReady(0x10000, 0x20000, 0x30000), "unavailable backend enabled");
        Check(BL1VRGrenadeHeartbeat(0x10000, 0x20000, 0x30000, 1) == 1, "heartbeat rejected");
        Check(ManualGrenadeBackendReady(0x10000, 0x20000, 0x30000), "valid backend not ready");
        const auto backend = ReadManualGrenadeBackendStatus();
        Check(backend.ready && backend.controller == 0x10000 && backend.pawn == 0x20000 &&
              backend.weapon == 0x30000 && backend.updatedMs != 0, "backend gate diagnostics lost provenance");
        Check(!ManualGrenadeBackendReady(0x10000, 0x20000, 0x40000), "weapon identity mismatch accepted");
        const auto token = BeginManualGrenade();
        GrenadeCommand command;
        command.token = token;
        command.controller = 0x10000;
        command.pawn = 0x20000;
        command.weapon = 0x30000;
        command.mode = 1;
        command.position[0] = 15;
        PublishManualGrenade(command);
        BL1VRGrenadeRead(&read, sizeof(read));
        Check(read.token == token && read.mode == 1 && read.position[0] == 15, "held data not published");
        Check(!IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x30000), "unacknowledged pickup closed the fingers");
        GrenadeGripGeometry geometry, shape;
        shape.token=token; shape.controller=command.controller; shape.pawn=command.pawn; shape.weapon=command.weapon;
        shape.valid=1; shape.halfExtents[0]=2; shape.halfExtents[1]=3; shape.halfExtents[2]=1;
        shape.abi=1;
        Check(!BL1VRGrenadeGripGeometry(&shape,sizeof(shape)),"ABI-1 geometry accepted by ABI-2 native");
        shape.abi=2; shape.valid=3;
        Check(!BL1VRGrenadeGripGeometry(&shape,sizeof(shape)),"unknown geometry kind accepted");
        shape.valid=1;
        Check(!BL1VRGrenadeGripGeometry(nullptr,sizeof(shape)) && !BL1VRGrenadeGripGeometry(&shape,sizeof(shape)-1),
              "invalid grip ABI accepted");
        Check(BL1VRGrenadeGripGeometry(&shape,sizeof(shape))==1,"owned grip geometry rejected");
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "unacknowledged preview used object geometry");
        Check(BL1VRGrenadeAck(token, 1) == 1 && ManualGrenadeAcknowledgment(token) == GrenadeAck::PreviewReady, "ack failed");
        Check(ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry) &&
              geometry.halfExtents[1]==3 && geometry.updatedMs,"confirmed geometry was not readable");
        shape.valid=2;
        Check(BL1VRGrenadeGripGeometry(&shape,sizeof(shape)) &&
              ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry) && geometry.valid==2,
              "verified render-profile kind lost");
        shape.valid=1; BL1VRGrenadeGripGeometry(&shape,sizeof(shape));
        shape.token=token+1;
        Check(!BL1VRGrenadeGripGeometry(&shape,sizeof(shape)),"wrong token changed held geometry");
        shape.token=token; shape.weapon++;
        Check(!BL1VRGrenadeGripGeometry(&shape,sizeof(shape)),"wrong identity changed held geometry");
        shape.weapon=command.weapon; shape.halfExtents[0]=std::numeric_limits<float>::quiet_NaN();
        Check(!BL1VRGrenadeGripGeometry(&shape,sizeof(shape)),"NaN bound accepted");
        shape.halfExtents[0]=2;
        Check(IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x30000), "confirmed preview did not enable grenade grasp");
        Check(!IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x40000), "different weapon inherited grenade grasp");
        BL1VRGrenadeHeartbeat(0, 0, 0, 0);
        Check(!IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x30000), "disabled backend retained grenade grasp");
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "disabled backend retained geometry");
        BL1VRGrenadeHeartbeat(0x10000, 0x20000, 0x30000, 1);
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "backend restart revived old geometry");
        BL1VRGrenadeGripGeometry(&shape,sizeof(shape));
        BL1VRGrenadeAck(token, 2);
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "rejected preview used geometry");
        Check(!IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x30000), "rejected preview retained grenade grasp");
        BL1VRGrenadeAck(token, 1);
        command.mode = 2;
        PublishManualGrenade(command);
        Check(!IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x30000), "release packet retained grenade grasp");
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "throw retained geometry closure");
        command.mode = 1;
        PublishManualGrenade(command);
        Check(ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),"fresh held geometry missing");
        // Sleep(510) can still land on exactly 500 ms of GetTickCount64's
        // quantized clock. Wait for the actual packet deadline; do not relax TTL.
        while (GetTickCount64() <= geometry.updatedMs + 500) Sleep(10);
        BL1VRGrenadeHeartbeat(command.controller,command.pawn,command.weapon,1);
        PublishManualGrenade(command);
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "stale shape inherited fresh command/heartbeat");
        BL1VRGrenadeGripGeometry(&shape,sizeof(shape));
        shape.valid=0;
        Check(BL1VRGrenadeGripGeometry(&shape,sizeof(shape)) &&
              !ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "explicit shape invalidation ignored");
        shape.valid=1; BL1VRGrenadeGripGeometry(&shape,sizeof(shape));
        Check(!BL1VRGrenadeAck(token + 1, 3) && !BL1VRGrenadeAck(token, 9), "unrelated/invalid ack accepted");
        command.position[0] = std::numeric_limits<float>::quiet_NaN();
        PublishManualGrenade(command);
        BL1VRGrenadeRead(&read, sizeof(read));
        Check(read.position[0] == 15, "nonfinite data entered mailbox");
        CancelManualGrenade();
        BL1VRGrenadeRead(&read, sizeof(read));
        Check(read.mode == 0, "cancel lost");
        Check(!IsManualGrenadePreviewHeld(0x10000, 0x20000, 0x30000), "cancel retained grenade grasp");
        Check(!ReadHeldGrenadeGripGeometry(command.controller,command.pawn,command.weapon,geometry),
              "cancel retained geometry");
        BeginManualGrenade();
        command.position[0] = 40;
        PublishManualGrenade(command); // Previous token must not overwrite the new cycle.
        BL1VRGrenadeRead(&read, sizeof(read));
        Check(read.mode == 0 && read.position[0] == 15, "stale gesture replayed");
        BL1VRGrenadeHeartbeat(0, 0, 0, 0);
        Check(!ManualGrenadeBackendReady(0x10000, 0x20000, 0x30000), "disabled backend remained ready");
        return 0;
    } catch (const std::exception& error) { std::fprintf(stderr, "%s\n", error.what()); return 1; }
}
