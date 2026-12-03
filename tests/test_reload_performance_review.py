"""Source-bound regressions; no game, SDK registration or process access."""
import hashlib
import ast
import json
from pathlib import Path
import unittest
from world_center_projection import project

ROOT=Path(__file__).resolve().parents[1]
def text(path): return (ROOT/path).read_text(encoding="utf-8-sig")
def sha(value): return hashlib.sha256(value.encode()).hexdigest()

VB_DIAGNOSTIC='''    // TEMP DIAG SteamVR hand-cut: VB hook heartbeat.
    {
        static std::atomic<uint64_t> vbHookCalls{0};
        const uint64_t vbCall = vbHookCalls.fetch_add(1, std::memory_order_relaxed) + 1;
        if (vbCall % 50000 == 1) {
            Log("[VanillaHands] VB hook alive: calls=%llu", vbCall);
        }
    }
'''
IB_DIAGNOSTIC='''    // TEMP DIAG SteamVR hand-cut: hook heartbeat independent of all gates.
    {
        static std::atomic<uint64_t> ibHookCalls{0};
        const uint64_t ibCall = ibHookCalls.fetch_add(1, std::memory_order_relaxed) + 1;
        if (ibCall % 50000 == 1) {
            Log("[VanillaHands] IB hook alive: calls=%llu", ibCall);
        }
    }
'''
GATE_DIAGNOSTIC='''    // TEMP DIAG SteamVR hand-cut: capture raw gate inputs before any filter so
    // the rejecting condition is visible even when no probe fires.
    {
        static std::atomic<uint32_t> gateProbe{0};
        const uint32_t probe = gateProbe.fetch_add(1, std::memory_order_relaxed);
        if (probe < 25 || probe % 500 == 0) {
            D3D11_BUFFER_DESC gateDesc = {};
            if (indexBuffer) indexBuffer->GetDesc(&gateDesc);
            Log("[VanillaHands] IB gate #%u: insidePresent=%d gameCtx=%d enabled=%d buf=%p fmt=%u off=%u bytes=%u ctx=%p s_gameCtx=%p s_gameDev=%p caller=%p",
                probe + 1, (int)s_insidePresent, (int)gameContext,
                (int)s_vanillaHandsFilterEnabled.load(std::memory_order_relaxed),
                static_cast<void*>(indexBuffer), static_cast<unsigned>(format), offset,
                gateDesc.ByteWidth, static_cast<void*>(context),
                static_cast<void*>(s_gameContext), static_cast<void*>(s_gameDevice),
                caller);
        }
    }
'''

class ReloadPerformanceReviewTests(unittest.TestCase):
    def test_draw_source_diff_is_only_three_removed_diagnostics(self):
        source=text("src/d3d11/D3D11Hooks.cpp")
        for anchor,block in (
            ("    if (!IsGameDeviceContext(context) || startSlot != 0 ||",VB_DIAGNOSTIC),
            ("    const bool gameContext = IsGameDeviceContext(context);",IB_DIAGNOSTIC),
            ("    // The game executes its frame draws inside some present paths (SteamVR",GATE_DIAGNOSTIC)):
            self.assertEqual(source.count(anchor),1)
            source=source.replace(anchor,block+anchor,1)
        self.assertEqual(sha(source),"eb24abb2828c4c903dcbdb578562f1172328c483c2dd6fccad6c6550abd6da6f")

    def test_unbounded_bind_diagnostics_are_absent(self):
        source=text("src/d3d11/D3D11Hooks.cpp")
        for needle in ("vbHookCalls","ibHookCalls","gateProbe","IB gate #%u"):
            self.assertNotIn(needle,source)
        self.assertIn("QueueHandOnlyIndexBuffer(",source)
        self.assertIn("s_vanillaHandsFilterEnabled.load",source)

    def test_sdk_grenade_depth_pose_and_throw_unchanged_outside_manual_guard(self):
        tree=ast.parse(text("experiments/physical_grenades/sdk_grenades.py"))
        for node in tree.body:
            if isinstance(node,ast.ClassDef) and node.name=="GrenadeBackend":
                node.body=[n for n in node.body if not isinstance(n,ast.FunctionDef) or n.name not in ("reload_pre","install_reload_guard")]
        digest=hashlib.sha256(ast.dump(tree,include_attributes=False).encode()).hexdigest()
        # reload_tick now keeps retrying a failed guard; source-bound SDK tests
        # cover that change. Everything outside these three guard methods must
        # still match the prior manual-only baseline, including grenade paths.
        self.assertEqual(digest,"33025c61c60c7397a226fe89cf2962667fd6b3027975b0e45a77253bb804e045")
        baseline=ast.parse((ROOT/'tests/baselines/manual_only/experiments/physical_grenades/sdk_grenades.py').read_text(encoding='utf-8-sig'))
        for candidate in (tree,baseline):
            backend=next(n for n in candidate.body if isinstance(n,ast.ClassDef) and n.name=='GrenadeBackend')
            backend.body=[n for n in backend.body if not isinstance(n,ast.FunctionDef) or n.name not in ('reload_pre','install_reload_guard','reload_tick')]
        self.assertEqual(ast.dump(tree,include_attributes=False),ast.dump(baseline,include_attributes=False))
        self.assertEqual(sha(text("experiments/physical_grenades/sdk_grenade_launch.py")),"ed885edd0fb17cfef9375b2bd040afa25f0493761a7a77eb290799dc6cee9cbe")

    def test_protected_sources_match_accepted_or_explicitly_reviewed_changes(self):
        accepted=json.loads(text("tests/accepted-interactions.json"))["nativeFiles"]
        review=json.loads(text("tests/natural-grip-review.json"))["overrides"]
        for path in ("src/player/ArmIKSystem.cpp","src/player/ArmIKSystem.hpp",
                     "src/input/GrenadeHandPose.hpp","src/input/ManualGrenadeBridge.cpp",
                     "src/input/ManualGrenadeBridge.hpp","src/input/XRInput.cpp",
                     "src/xr/FrameLoop.cpp","src/camera/CameraHook.cpp","src/render/HudBlitter.cpp"):
            expected=review[path]["after"] if path in review else accepted[path]
            self.assertEqual(sha(project(path,text(path))),expected,path)

    def test_readiness_consumer_has_no_process_reads_or_engine_calls(self):
        source=text("src/input/WeaponAimSystem.cpp")
        method=source.split("bool WeaponAimSystem::IsPhysicalReloadReady() const {",1)[1].split("\n}\n",1)[0]
        self.assertIn("ManualReloadPoseAvailable(",method)
        self.assertIn("m_reloadMetadataLock",method)
        for forbidden in ("ReadProcessMemory(","ReadMagazinePose(","ProcessEvent(","WriteMem("):
            self.assertNotIn(forbidden,method)

    def test_contact_trace_is_only_in_the_existing_lt_edge(self):
        source=text("src/input/InputHook.cpp")
        block=source.split("// RELOAD_CONTACT_TRACE_BEGIN",1)[1].split("// RELOAD_CONTACT_TRACE_END",1)[0]
        self.assertIn("if (gripPressed)",block)
        self.assertEqual(block.count("[ReloadContact]"),1)
        for field in ("distance=","bodyHeld=","cooldown=","captured=","aim=","center=","clipWorld=","frameAnchor=","referenceQ="):
            self.assertIn(field,block)
        for forbidden in ("WriteProcessMemory(","PublishMagHold(","RefillEquippedWeaponClip(","xrLocateSpace("):
            self.assertNotIn(forbidden,block)

    def test_rejected_launcher_matrix_is_complete_read_only_and_in_existing_throttle(self):
        source=text("src/input/InputHook.cpp")
        block=source.split("// RELOAD_REJECTED_MATRIX_TRACE_BEGIN",1)[1].split("// RELOAD_REJECTED_MATRIX_TRACE_END",1)[0]
        for index in range(16):
            self.assertEqual(block.count(f"view.boneMatrix[{index}]"),1)
        for field in ("poseStampMs=","weapon=","component=","mesh=","palette=","bone=","NOT pixels"):
            self.assertIn(field,block)
        for forbidden in ("ReadProcessMemory(","WriteProcessMemory(","PublishMagHold(","return ","RefillEquippedWeaponClip("):
            self.assertNotIn(forbidden,block)
        throttle=source.split("static std::atomic<uint64_t> nextInvalidLauncherPoseLog",1)[1].split("return false;",1)[0]
        self.assertIn("nextInvalidLauncherPoseLog.store(now + 2000",throttle)
        self.assertIn(block,throttle)

if __name__=="__main__": unittest.main()
