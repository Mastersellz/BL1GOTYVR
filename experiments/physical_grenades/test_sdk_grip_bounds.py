"""Conservative-bounds algebra + deferred-engine fake. No game/VR process."""
import math
import ast
from pathlib import Path
import unittest
import sdk_grenades as grenade
import test_sdk_grenades as fixtures


def observed(rotation=(0,0,0), scale=(1.,1.,1.), local=(2.,3.,1.), center=(.3,0.,4.)):
    axes = [grenade.rotate_offset(tuple(float(i==j) for j in range(3)),rotation) for i in range(3)]
    matrix = [tuple(v*scale[j] for v in row)+(0.,) for j,row in enumerate(axes)]
    translation = (100.,200.,300.)
    matrix.append(translation+(1.,))
    origin = tuple(translation[i]+sum(axes[j][i]*center[j] for j in range(3)) for i in range(3))
    extents = tuple(sum(abs(axes[j][i])*local[j] for j in range(3)) for i in range(3))
    return matrix,origin,extents,center,scale


class AlgebraTests(unittest.TestCase):
    def test_recovers_same_scaled_local_shape_across_observed_rotations(self):
        # Three nonuniform lengths prevent a sphere/cube assumption from passing.
        for rotation in ((0,0,0),(1729,13526,-12052),(764,10755,-11955),(1638,9855,-13179)):
            with self.subTest(rotation=rotation):
                local,condition = grenade.recover_grip_extents(*observed(rotation))
                for a,b in zip(local,(2.,3.,1.)):
                    self.assertAlmostEqual(a,b)
                self.assertLess(condition,100)

    def test_nonuniform_and_negative_scale_do_not_double_scale_bounds(self):
        for scale in ((2.,.5,3.),(-2.,.5,-3.)):
            local,_ = grenade.recover_grip_extents(*observed((1000,5000,-3000),scale))
            for a,b in zip(local,(2.,3.,1.)):
                self.assertAlmostEqual(a,b)

    def test_singular_rotation_is_not_inverted_or_guessed(self):
        for yaw in (8192,8191):
            with self.subTest(yaw=yaw), self.assertRaisesRegex(ValueError,"singular|ill-conditioned"):
                grenade.recover_grip_extents(*observed((0,yaw,0)))
        # One orientation from the actual log is also too ill-conditioned.
        # The guard must stay active; this is not a reason to raise its limit.
        with self.assertRaisesRegex(ValueError,"ill-conditioned"):
            grenade.recover_grip_extents(*observed((649,8652,-11775)))

    def test_rejects_mismatched_bounds_transform_center(self):
        args = list(observed())
        args[1] = (111.,200.,304.)
        with self.assertRaisesRegex(ValueError,"center-mismatch"):
            grenade.recover_grip_extents(*args)

    def test_rejects_invalid_sheared_scaled_and_nonfinite_data(self):
        for mode in ("shear","scale","nonfinite","affine","extent"):
            with self.subTest(mode=mode):
                args = list(observed())
                args[0] = [list(row) for row in args[0]]
                if mode == "shear": args[0][1] = [.6,.8,0.,0.]
                if mode == "scale": args[0][0][0] = 2.
                if mode == "nonfinite": args[0][1][2] = math.nan
                if mode == "affine": args[0][3][3] = 0.
                if mode == "extent": args[2] = (0.,2.,1.)
                with self.assertRaises(ValueError):
                    grenade.recover_grip_extents(*args)


class ObservationTests(unittest.TestCase):
    def fixture(self, rotation=(1000,5000,-3000)):
        sdk = fixtures.Sdk()
        native = fixtures.Native(sdk)
        native.command.rotation = rotation
        backend = grenade.GrenadeBackend(sdk,sdk.weak,native,lambda:sdk.clock)
        backend.install()
        native.command.mode = 1
        backend.tick(sdk.pc,None,None,None)
        self.assertEqual(native.acks[-1],(1,1))
        return sdk,native,backend,sdk.preview_components[0]

    def tick(self,sdk,backend):
        backend.tick(sdk.pc,None,None,None)

    def test_never_rotates_for_measurement_and_waits_for_confirmation(self):
        sdk,native,backend,comp = self.fixture()
        self.assertIsNone(backend.preview.grip_half_extents)
        before = len(sdk.events)
        self.tick(sdk,backend)
        self.assertEqual(backend.preview.grip_observations,1)
        self.assertIsNone(backend.preview.grip_half_extents)
        self.tick(sdk,backend)
        self.assertIsNotNone(backend.preview.grip_half_extents)
        self.assertEqual(len(sdk.events),before)
        self.assertEqual(vars(comp.rotation),{"Pitch":1000,"Yaw":5000,"Roll":-3000})
        rotations = [e[1]["NewRotation"] for e in sdk.events if isinstance(e,tuple) and e[0]=="SetRotation"]
        self.assertTrue(all((v.Pitch,v.Yaw,v.Roll)==native.command.rotation for v in rotations))

    def test_deferred_transform_uses_actual_matrix_not_latest_command(self):
        sdk,native,backend,comp = self.fixture()
        sdk.defer_transforms = True
        original_bounds = tuple(getattr(comp.Bounds.BoxExtent,a) for a in ("X","Y","Z"))
        self.tick(sdk,backend)  # First settled observation.
        native.command.rotation = (649,8652,-11775)
        native.command.position = (150.,230.,290.)
        self.tick(sdk,backend)  # Old matrix/Bounds, NEW requested rotation: still the same local size.
        self.assertIsNotNone(backend.preview.grip_half_extents)
        comp.update_bounds()  # The simulated engine processes deferred setters later.
        self.assertNotEqual(tuple(getattr(comp.Bounds.BoxExtent,a) for a in ("X","Y","Z")),original_bounds)
        self.tick(sdk,backend)
        for a,b in zip(backend.preview.grip_half_extents,sdk.asset_extents):
            self.assertAlmostEqual(a,b)
        self.assertFalse(backend.quarantined)
        self.assertEqual(sdk.throw_count,0)

    def test_verified_immutable_size_survives_singular_wrist_rotation(self):
        sdk,native,backend,comp = self.fixture()
        self.tick(sdk,backend); self.tick(sdk,backend)
        size = backend.preview.grip_half_extents
        native.command.rotation = (0,8192,0)
        self.tick(sdk,backend); self.tick(sdk,backend)
        self.assertEqual(backend.preview.grip_half_extents,size)

    def test_missing_matrix_schema_retains_visible_grenade(self):
        sdk,native,backend,comp = self.fixture()
        comp.Class.fields.pop("LocalToWorld")
        self.tick(sdk,backend)
        self.assertIsNone(native.grip_geometries[-1][-1])
        self.assertTrue(comp.bAttached)
        self.assertFalse(comp.HiddenGame)
        self.assertFalse(sdk.errors)
        self.assertEqual(native.acks[-1],(1,1))

    def test_mesh_or_scale_change_revokes_cached_shape_without_hiding_model(self):
        for mode in ("mesh","scale"):
            with self.subTest(mode=mode):
                sdk,native,backend,comp = self.fixture()
                self.tick(sdk,backend); self.tick(sdk,backend)
                self.assertIsNotNone(backend.preview.grip_half_extents)
                if mode == "mesh": comp.StaticMesh = sdk.weapon
                else: comp.Scale = 2.
                self.tick(sdk,backend)
                self.assertIsNone(native.grip_geometries[-1][-1])
                self.assertTrue(comp.bAttached)

    def test_inconsistent_extents_reset_confirmation(self):
        sdk,native,backend,comp = self.fixture()
        self.tick(sdk,backend)
        sdk.asset_extents = (3.,2.,1.)
        comp.update_bounds()
        self.tick(sdk,backend)
        self.assertIsNone(backend.preview.grip_half_extents)
        self.assertEqual(backend.preview.grip_observations,1)
        self.tick(sdk,backend)
        self.assertIsNotNone(backend.preview.grip_half_extents)

    def test_measurement_never_mutates_the_engine_or_uses_commanded_rotation(self):
        tree = ast.parse(Path(grenade.__file__).read_text(encoding="utf-8"))
        backend = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="GrenadeBackend")
        measure = next(n for n in backend.body if isinstance(n,ast.FunctionDef) and n.name=="measure_grip_bounds")
        calls = {n.func.attr for n in ast.walk(measure) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(calls & {"SetRotation","SetTranslation","SetScale3D","SetStaticMesh","SetSkeletalMesh",
                                  "AttachComponent","DetachComponent","SetAbsolute","construct_object"})
        names = {n.id for n in ast.walk(measure) if isinstance(n,ast.Name)}
        self.assertNotIn("command",names)


if __name__ == "__main__":
    unittest.main()
