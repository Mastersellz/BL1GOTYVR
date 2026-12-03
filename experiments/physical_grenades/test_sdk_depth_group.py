"""Held preview depth policy; fake components, no GPU or game process."""
from types import SimpleNamespace as NS
import unittest
import test_sdk_grenades as fixtures


class HeldDepthTests(unittest.TestCase):
    fixture=fixtures.BackendTests.fixture
    tick=fixtures.BackendTests.tick
    hold=fixtures.BackendTests.hold

    def arms(self,sdk,depth=2):
        pawn=sdk.pc.Pawn
        pawn.Class.fields["Arms"]=fixtures.prop("Arms","ComponentProperty",8)
        cls=sdk.classes["Engine.SkeletalMeshComponent"]
        for name in ("Outer","Owner","SkeletalMesh"):
            cls.fields[name]=fixtures.prop(name,"ObjectProperty",8)
        cls.fields["bAttached"]=fixtures.prop("bAttached","BoolProperty",4)
        cls.fields["DepthPriorityGroup"]=fixtures.prop("DepthPriorityGroup","ByteProperty",1)
        cls.fields["DepthPriorityGroup"].Enum=sdk.template.Class.fields["DepthPriorityGroup"].Enum
        hand=fixtures.Obj(cls,"LocalArms")
        hand.Outer,hand.Owner,hand.bAttached=pawn,pawn,True
        hand.SkeletalMesh=sdk.asset
        hand.DepthPriorityGroup=depth
        pawn.Arms=hand
        return hand

    def test_matches_validated_foreground_arms_only_on_fresh_preview(self):
        sdk,native,backend=self.fixture()
        hand=self.arms(sdk)
        before=vars(hand).copy()
        template=vars(sdk.template).copy()
        self.hold(sdk,native,backend)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup,2)
        self.assertEqual(vars(hand),before)
        self.assertEqual(vars(sdk.template),template)
        self.assertEqual(sdk.template.DepthPriorityGroup,1)
        self.assertTrue(any("depthSource=local-arms:" in line and "SDPG_Foreground" in line for line in sdk.notices))
        self.assertEqual(sdk.throw_count,0)

    def test_matches_validated_world_arms(self):
        sdk,native,backend=self.fixture()
        self.arms(sdk,1)
        self.hold(sdk,native,backend)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup,1)

    def test_no_arms_or_bad_schema_retains_world_and_ready_preview(self):
        for mode in ("missing","none","property","class","owner","outer","detached","mesh","enum","enum-name","editor","max"):
            with self.subTest(mode=mode):
                sdk,native,backend=self.fixture()
                hand=self.arms(sdk)
                if mode=="missing": del sdk.pc.Pawn.Class.fields["Arms"]
                if mode=="none": sdk.pc.Pawn.Arms=None
                if mode=="property": sdk.pc.Pawn.Class.fields["Arms"].ElementSize=4
                if mode=="class": hand.Class=fixtures.Meta("UnrelatedComponent")
                if mode=="owner": hand.Owner=sdk.weapon
                if mode=="outer": hand.Outer=sdk.weapon
                if mode=="detached": hand.bAttached=False
                if mode=="mesh": hand.SkeletalMesh=None
                if mode=="enum": hand.Class.fields["DepthPriorityGroup"].Enum=fixtures.Meta("ESceneDepthPriorityGroup","Wrong.Path")
                if mode=="enum-name": hand.Class.fields["DepthPriorityGroup"].Enum=fixtures.Meta("WrongEnum","Wrong.Path")
                if mode=="editor": hand.DepthPriorityGroup=0
                if mode=="max": hand.DepthPriorityGroup=7
                self.hold(sdk,native,backend)
                self.assertEqual(sdk.preview_components[0].DepthPriorityGroup,1)
                self.assertTrue(sdk.preview_components[0].bAttached)
                self.assertFalse(backend.quarantined)
                self.assertFalse(sdk.errors)
                self.assertTrue(any("depthSource=world-fallback:" in line for line in sdk.notices))

    def test_reflected_names_not_numeric_constants_select_groups(self):
        sdk,native,backend=self.fixture()
        sdk.depth_groups=NS(SDPG_World=4,SDPG_Foreground=6)
        self.arms(sdk,6)
        enum=sdk.template.Class.fields["DepthPriorityGroup"].Enum
        enum.path="Engine.Scene:ESceneDepthPriorityGroup"
        self.hold(sdk,native,backend)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup,6)
        self.assertTrue(all(path==enum.path for path in sdk.enum_lookups))

    def test_selection_does_not_add_scene_writes_to_stationary_ticks(self):
        sdk,native,backend=self.fixture()
        self.arms(sdk)
        self.hold(sdk,native,backend)
        before=list(sdk.events)
        for _ in range(10): self.tick(sdk,backend)
        self.assertEqual(sdk.events,before)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup,2)

    def test_initial_right_eye_does_not_allocate_or_change_arms(self):
        sdk,native,backend=self.fixture()
        hand=self.arms(sdk)
        before=vars(hand).copy()
        native.render_phase=NS(active=True,pairSerial=30,eye=1)
        native.command.mode=1
        self.tick(sdk,backend)
        self.assertEqual(sdk.preview_components,[])
        self.assertEqual(vars(hand),before)
        native.render_phase=NS(active=True,pairSerial=31,eye=0)
        self.tick(sdk,backend)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup,2)

    def test_existing_held_pose_frozen_between_eyes(self):
        sdk,native,backend=self.fixture()
        self.arms(sdk)
        native.render_phase=NS(active=True,pairSerial=30,eye=0)
        self.hold(sdk,native,backend)
        comp=sdk.preview_components[0]
        before=dict(vars(comp))
        events=list(sdk.events)
        native.render_phase.eye=1
        native.command.position=(700.,800.,900.)
        self.tick(sdk,backend)
        self.assertEqual(vars(comp),before)
        self.assertEqual(sdk.events,events)

    def test_full_wrist_roll_preserves_requested_center_and_rotation(self):
        sdk,native,backend=self.fixture()
        self.arms(sdk)
        self.hold(sdk,native,backend)
        comp=sdk.preview_components[0]
        for rotation in ((0,0,0),(8192,16000,12000),(-9000,-15000,-12000)):
            native.command.rotation=rotation
            self.tick(sdk,backend)
            self.assertEqual(comp.DepthPriorityGroup,2)
            self.assertEqual((comp.rotation.Pitch,comp.rotation.Yaw,comp.rotation.Roll),rotation)
            for axis,target in zip(("X","Y","Z"),native.command.position):
                self.assertAlmostEqual(getattr(comp.Bounds.Origin,axis),target)

    def test_new_pickup_revalidates_local_arms_layer(self):
        sdk,native,backend=self.fixture()
        hand=self.arms(sdk)
        self.hold(sdk,native,backend)
        native.command.mode=0
        self.tick(sdk,backend)
        hand.DepthPriorityGroup=1
        native.command.token,native.command.mode=2,1
        self.tick(sdk,backend)
        self.assertEqual(sdk.preview_components[-1].DepthPriorityGroup,1)
        self.assertEqual(native.acks[-1],(2,1))


if __name__=="__main__": unittest.main()
