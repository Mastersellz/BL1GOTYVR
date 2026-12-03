"""Bounded read-only pose observations; fake SDK, not rendered validation."""
import json
import math
from types import SimpleNamespace as NS
import unittest
import test_sdk_render_profile as profile
import test_sdk_grenades as fixtures


class PoseTraceTests(unittest.TestCase):
    fixture=profile.RenderProfileTests.fixture
    tick=profile.RenderProfileTests.tick

    def held(self):
        sdk,native,backend=self.fixture()
        native.command.mode=1
        self.tick(sdk,backend); self.tick(sdk,backend)
        self.assertTrue(backend.preview.grip_render_profile)
        return sdk,native,backend

    def traces(self,sdk):
        return [line for line in sdk.notices if line.startswith("[GripPoseSDK]")]

    def payload(self,sdk):
        return json.loads(self.traces(sdk)[-1].split(" ",1)[1].split("; pre-setter",1)[0])

    def test_observed_previous_and_requested_poses_remain_separate(self):
        sdk,native,backend=self.held()
        previous=backend.preview.pose_key
        native.command.position=(500.,600.,700.)
        native.command.updatedMs=1234
        phase=NS(pairSerial=22,eye=0,updatedMs=1250)
        before=list(sdk.events)
        backend.trace_preview_pose(native.command,phase)
        data=self.payload(sdk)
        self.assertEqual(sdk.events,before)
        self.assertEqual(data["previousPose"][0],list(previous[0]))
        self.assertEqual(data["requestedCenter"],[500.,600.,700.])
        for a,b in zip(data["observedRenderCenter"],previous[0]): self.assertAlmostEqual(a,b)
        self.assertAlmostEqual(data["actualVsPreviousUU"],0.)
        self.assertEqual((data["pair"],data["phaseMs"],data["commandMs"]),(22,1250,1234))
        self.assertEqual(data["arms"]["status"],"unavailable")

    def test_deferred_transform_is_observed_not_overwritten_or_claimed_current(self):
        sdk,native,backend=self.held()
        sdk.defer_transforms=True
        old=backend.preview.pose_key[0]
        native.command.position=(500.,600.,700.)
        backend.place_preview(native.command)
        before=list(sdk.events)
        backend.trace_preview_pose(native.command,native.render_phase)
        data=self.payload(sdk)
        self.assertEqual(sdk.events,before)
        for a,b in zip(data["observedRenderCenter"],old): self.assertAlmostEqual(a,b)
        self.assertAlmostEqual(data["actualVsPreviousUU"],math.dist(old,native.command.position))

    def test_bounded_and_throttled_per_token(self):
        sdk,native,backend=self.held()
        for _ in range(100): backend.trace_preview_pose(native.command,native.render_phase)
        self.assertEqual(len(self.traces(sdk)),1)
        for _ in range(100):
            sdk.clock+=.25
            backend.trace_preview_pose(native.command,native.render_phase)
        self.assertEqual(len(self.traces(sdk)),40)
        native.command.token+=1
        backend.trace_preview_pose(native.command,native.render_phase)
        self.assertEqual(len(self.traces(sdk)),41)

    def test_observation_failure_keeps_preview_and_readiness(self):
        sdk,native,backend=self.held()
        comp=sdk.preview_components[0]
        comp.LocalToWorld.XPlane.X=float("nan")
        before=list(sdk.events)
        self.tick(sdk,backend)
        self.assertEqual(sdk.events,before)
        self.assertIn("observation unavailable",self.traces(sdk)[-1])
        self.assertTrue(comp.bAttached)
        self.assertEqual(native.acks,[(1,1)])
        self.assertTrue(native.heartbeats[-1][1])
        self.assertFalse(sdk.errors)
        self.assertFalse(backend.quarantined)

    def test_trace_does_not_run_between_eyes(self):
        sdk,native,backend=self.held()
        native.render_phase=NS(active=True,pairSerial=25,eye=1)
        self.tick(sdk,backend)
        self.assertEqual(self.traces(sdk),[])
        native.render_phase.eye=0
        self.tick(sdk,backend)
        self.assertEqual(len(self.traces(sdk)),1)

    def test_optional_arms_are_observed_without_changes(self):
        sdk,native,backend=self.held()
        comp=sdk.preview_components[0]
        sdk.pc.Pawn.Class.fields["Arms"]=fixtures.prop("Arms","ComponentProperty",8)
        sdk.pc.Pawn.Arms=comp
        comp.SkeletalMesh=sdk.asset
        before=list(sdk.events)
        backend.trace_preview_pose(native.command,native.render_phase)
        self.assertEqual(sdk.events,before)
        data=self.payload(sdk)
        self.assertEqual(data["arms"]["status"],"observed")
        self.assertEqual(data["arms"]["depthGroup"],comp.DepthPriorityGroup)


if __name__=="__main__": unittest.main()
