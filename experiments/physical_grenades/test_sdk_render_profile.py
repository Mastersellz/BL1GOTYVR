"""Static-derived Bettie profile guards. Fake SDK only, no game or native load."""
from types import SimpleNamespace as NS
import unittest
import sdk_grenades as grenade
import test_sdk_grenades as fixtures

PATH="item_grenade_programmable.Mesh.Mesh_BouncingBettyGrenade"
VERTICES=(
    (-9.609701156616211,15.548099517822266,14.5556001663208),
    (10.158101081848145,-15.531399726867676,14.5556001663208),
    (10.158101081848145,15.548099517822266,14.5556001663208),
    (10.158101081848145,15.548099517822266,-6.050999641418457),
    (-9.609701156616211,-15.531399726867676,14.5556001663208),
    (-9.609701156616211,-15.531399726867676,-6.050999641418457),
    (10.158101081848145,-15.531399726867676,-6.050999641418457),
    (-9.609701156616211,15.548099517822266,-6.050999641418457),
)
COLLISION_CENTER=(.2741999626159668,.008349895477294922,4.252300262451172)
RENDER_CENTER=(0.,.3822002410888672,4.443950146436691)
RENDER_EXTENTS=(5.628699779510498,10.95359992980957,5.331550151109695)


class RenderProfileTests(unittest.TestCase):
    def fixture(self):
        sdk=fixtures.Sdk()
        sdk.asset.path=PATH
        sdk.asset.Class.fields["BodySetup"]=fixtures.prop("BodySetup","ObjectProperty",8)
        body=fixtures.Obj(fixtures.Meta("RB_BodySetup"),"RB_BodySetup_2",PATH+".RB_BodySetup_2")
        body.Outer=sdk.asset
        body.Class.fields["AggGeom"]=fixtures.prop("AggGeom","StructProperty",64,structure="KAggregateGeom")
        body.AggGeom=NS(BoxElems=[],SphereElems=[],SphylElems=[],
                        ConvexElems=[NS(VertexData=[NS(X=p[0],Y=p[1],Z=p[2]) for p in VERTICES])])
        sdk.asset.BodySetup=body
        sdk.asset_center=COLLISION_CENTER
        sdk.asset_extents=(9.883901119232178,15.53974962234497,10.303299903869629)
        sdk.bounds_radius=12.62
        native=fixtures.Native(sdk)
        native.command.rotation=(1729,13526,-12052)
        backend=grenade.GrenadeBackend(sdk,sdk.weak,native,lambda:sdk.clock)
        backend.install()
        return sdk,native,backend

    def tick(self,sdk,backend):
        backend.tick(sdk.pc,None,None,None)

    def test_profile_is_identity_checked_and_recentered_to_actual_render_bounds(self):
        sdk,native,backend=self.fixture()
        native.command.mode=1
        self.tick(sdk,backend)
        self.tick(sdk,backend)
        comp=sdk.preview_components[0]
        self.assertTrue(backend.preview.grip_render_profile)
        self.assertTrue(native.grip_profile_flags[-1])
        self.assertEqual(backend.preview.center_offset,RENDER_CENTER)
        self.assertEqual(backend.preview.grip_half_extents,RENDER_EXTENTS)
        delta=grenade.rotate_offset(RENDER_CENTER,native.command.rotation)
        for axis,value,target in zip(("X","Y","Z"),delta,native.command.position):
            self.assertAlmostEqual(getattr(comp.translation,axis)+value,target)
        self.assertTrue(comp.bIgnoreOwnerHidden)
        self.assertFalse(comp.HiddenGame)
        self.assertEqual(sdk.throw_count,0)

    def test_profile_is_rigid_under_full_wrist_turns(self):
        sdk,native,backend=self.fixture()
        native.command.mode=1
        self.tick(sdk,backend); self.tick(sdk,backend)
        comp=sdk.preview_components[0]
        for rotation in ((0,0,0),(16384,12000,16000),(-9000,-15000,-12000),(0,8192,0)):
            native.command.rotation=rotation
            self.tick(sdk,backend)
            delta=grenade.rotate_offset(RENDER_CENTER,rotation)
            for axis,value,target in zip(("X","Y","Z"),delta,native.command.position):
                self.assertAlmostEqual(getattr(comp.translation,axis)+value,target)
            self.assertEqual(backend.preview.grip_half_extents,RENDER_EXTENTS)
            self.assertTrue(native.grip_profile_flags[-1])

    def test_profile_recenter_waits_for_the_next_left_eye_pair(self):
        sdk,native,backend=self.fixture()
        native.render_phase=NS(active=True,pairSerial=10,eye=0)
        native.command.mode=1
        self.tick(sdk,backend)
        before=len(sdk.events)
        native.render_phase.eye=1
        self.tick(sdk,backend)
        self.assertEqual(len(sdk.events),before)
        self.assertFalse(backend.preview.grip_render_profile)
        native.render_phase=NS(active=True,pairSerial=11,eye=0)
        self.tick(sdk,backend)
        self.assertTrue(backend.preview.grip_render_profile)
        before=len(sdk.events)
        native.render_phase.eye=1
        self.tick(sdk,backend)
        self.assertEqual(len(sdk.events),before)

    def test_profile_rejected_on_mismatching_asset_body_vertices_or_center(self):
        for mode in ("body","vertices","count","extra","schema","center"):
            with self.subTest(mode=mode):
                sdk,native,backend=self.fixture()
                body=sdk.asset.BodySetup
                if mode=="body": body.Name="OtherBody"
                if mode=="vertices": body.AggGeom.ConvexElems[0].VertexData[0].X+=.01
                if mode=="count": body.AggGeom.ConvexElems[0].VertexData.append(NS(X=0.,Y=0.,Z=0.))
                if mode=="extra": body.AggGeom.BoxElems=[NS()]
                if mode=="schema": body.Class.fields["AggGeom"].Struct.Name="OtherStruct"
                if mode=="center": sdk.asset_center=(4.,0.,0.)
                native.command.mode=1
                for _ in range(4): self.tick(sdk,backend)
                self.assertFalse(backend.preview.grip_render_profile)
                self.assertFalse(any(native.grip_profile_flags))
                self.assertTrue(sdk.preview_components[0].bAttached)
                self.assertEqual(native.acks[-1],(1,1))
                self.assertFalse(sdk.errors)

    def test_other_asset_never_uses_bettie_dimensions(self):
        sdk,native,backend=self.fixture()
        sdk.asset.path="SomeOtherGrenade.Mesh"
        native.command.mode=1
        for _ in range(4): self.tick(sdk,backend)
        self.assertFalse(backend.preview.grip_render_profile)
        self.assertNotEqual(backend.preview.grip_half_extents,RENDER_EXTENTS)

    def test_profile_scale_is_applied_once_including_negative_axes(self):
        sdk,native,backend=self.fixture()
        comp=NS(StaticMesh=sdk.asset)
        scale=(-2.,.5,1.5)
        center=tuple(v*s for v,s in zip(COLLISION_CENTER,scale))
        c,e=grenade.verified_bettie_render_profile(comp,scale,center)
        self.assertEqual(c,tuple(v*s for v,s in zip(RENDER_CENTER,scale)))
        self.assertEqual(e,tuple(v*abs(s) for v,s in zip(RENDER_EXTENTS,scale)))
        with self.assertRaisesRegex(ValueError,"size-unsupported"):
            grenade.verified_bettie_render_profile(comp,(100.,100.,100.),tuple(v*100 for v in COLLISION_CENTER))


if __name__=="__main__":
    unittest.main()
