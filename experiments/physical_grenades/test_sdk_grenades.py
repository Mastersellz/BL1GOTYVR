"""Fake SDK/native bridge tests. No game process or projectile is created."""
from pathlib import Path
import sys
import ast
from types import SimpleNamespace as NS
import unittest
import ctypes
import native_bridge

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scopes"))
from test_sdk_capture_probe import FakeSdk, Meta, Obj, Function, prop
import sdk_grenades as grenade


class Native:
    def __init__(self, sdk):
        self.command = NS(token=1, controller=sdk.pc.pointer, pawn=sdk.pc.Pawn.pointer, weapon=sdk.weapon.pointer,
                          mode=0, position=(100., 200., 300.), rotation=(0, 0, 0), velocity=(120., -250., 400.))
        self.acks, self.heartbeats = [], []
        self.reload_heartbeats = []
        self.grip_geometries = []
        self.grip_profile_flags = []
        self.allow_block = True
        self.render_phase = NS(active=False, pairSerial=0, eye=0)

    def read(self):
        return self.command

    def phase(self):
        return self.render_phase

    def grip_geometry(self, token, identity, half_extents=None, render_profile=False):
        self.grip_geometries.append((token, identity, half_extents))
        self.grip_profile_flags.append(render_profile)

    def ack(self, token, result):
        self.acks.append((token, result))

    def heartbeat(self, identity, available):
        self.heartbeats.append((identity, available))

    def reload_heartbeat(self, weapon, ready):
        self.reload_heartbeats.append((weapon, ready))

    def block_reload(self, weapon):
        return self.allow_block


class Sdk(FakeSdk):
    def __init__(self):
        super().__init__()
        self.clock = 100.
        self.callbacks, self.preview_components = {}, []
        self.available = True
        self.throw_count = 0
        self.detach_ok = True
        self.simulate_init = True
        self.other_instigator = False
        self.other_definition = False
        self.location_ok = True
        self.asset_center = (2., 0., 0.)
        self.asset_extents = (2., 2., 1.)
        self.bounds_radius = 3.
        self.defer_transforms = False
        self.depth_groups = NS(SDPG_UnrealEdBackground=0, SDPG_World=1, SDPG_Foreground=2)
        self.enum_lookups = []
        for path in ("WillowGame.ProjectileDefinition", "WillowGame.WillowProjectile", "Engine.StaticMeshComponent", "Engine.SkeletalMeshComponent"):
            self.classes[path] = Meta(path.rsplit(".", 1)[-1], path)
        self.hooks = NS(Type=NS(PRE="pre", POST="post"), add_hook=self.add, remove_hook=self.remove,
                        has_hook=lambda path, kind, identifier: (path, kind, identifier) in self.callbacks, Block=object())
        self.pc.Pawn.Role = 3
        self.pc.Pawn.bHidden = True
        self.pc.Pawn.WorldInfo = NS(Pauser=None)
        self.pc.Pawn.Velocity = NS(X=5., Y=0., Z=0.)
        self.pc.Pawn.Location = NS(X=1., Y=2., Z=3.)
        self.definition = Obj(self.classes["WillowGame.ProjectileDefinition"], "SelectedGrenade")
        self.template = Obj(self.classes["Engine.StaticMeshComponent"], "NativeGrenadeMeshTemplate")
        self.definition.Mesh = self.template
        self.asset = Obj(Meta("StaticMesh", "Engine.StaticMesh"), "GrenadeAsset")
        self.template.StaticMesh = self.asset
        self.template.Scale = 1.
        self.template.DepthPriorityGroup = 1
        self.definition.Scale = NS(X=1., Y=1., Z=1.)
        self.template.Scale3D = NS(X=1., Y=1., Z=1.)
        self.template.Owner, self.template.bAttached = None, False
        self.template.bIgnoreOwnerHidden = False
        self.template.HiddenGame, self.template.bOwnerNoSee, self.template.bOnlyOwnerSee = True, True, False
        self.pc.GetCurrentProjectileDefinition = lambda bHasMOD: (self.definition, 0)
        self.pc.CanThrowGrenade = lambda ProjectileDefinition: self.available
        self.pc.LastProjectileDefinition = None
        self.pc.Behavior_SpawnCurrentProjectile = self.spawn_current_projectile
        self.pc.ThrowGrenade = lambda **kwargs: self.fail_vanilla_animation()
        self.pc.Pawn.AttachComponent = self.attach
        self.pc.Pawn.DetachComponent = self.detach
        self.schemas()

    def schemas(self):
        pc, pawn = self.pc.Class, self.pc.Pawn.Class
        for name in ("StartReload", "BeginReload"):
            self.weapon.Class.fields[name] = Function(name, inputs=(("FireModeNum", "ByteProperty", 1, None),))
        pc.fields["GetCurrentProjectileDefinition"] = Function("GetCurrentProjectileDefinition",
            outputs=(("bHasMOD", "ByteProperty", 1, None),), returns=("ObjectProperty", 8))
        pc.fields["CanThrowGrenade"] = Function("CanThrowGrenade", inputs=(("ProjectileDefinition", "ObjectProperty", 8, None),), returns=("BoolProperty", 4))
        pc.fields["ThrowGrenade"] = Function("ThrowGrenade", inputs=(("ProjectileDefinition", "ObjectProperty", 8, None),))
        pc.fields["Behavior_SpawnCurrentProjectile"] = Function("Behavior_SpawnCurrentProjectile", returns=("ObjectProperty", 8))
        pc.fields["LastProjectileDefinition"] = prop("LastProjectileDefinition", "ObjectProperty", 8)
        self.definition.Class.fields["Mesh"] = prop("Mesh", "ComponentProperty", 8)
        self.definition.Class.fields["Scale"] = prop("Scale", "StructProperty", 12, structure="Vector")
        mesh = self.template.Class
        mesh.fields["StaticMesh"] = prop("StaticMesh", "ObjectProperty", 8)
        mesh.fields["Scale"] = prop("Scale", "FloatProperty", 4)
        mesh.fields["DepthPriorityGroup"] = prop("DepthPriorityGroup", "ByteProperty", 1)
        mesh.fields["DepthPriorityGroup"].Enum = Meta("ESceneDepthPriorityGroup", "Engine.Scene.ESceneDepthPriorityGroup")
        mesh.fields["Bounds"] = prop("Bounds", "StructProperty", 28, structure="BoxSphereBounds")
        mesh.fields["LocalToWorld"] = prop("LocalToWorld", "StructProperty", 64, structure="Matrix")
        mesh.fields["SetStaticMesh"] = Function("SetStaticMesh", inputs=(("NewMesh", "ObjectProperty", 8, None), ("bForce", "BoolProperty", 4, None)), returns=("BoolProperty", 4))
        mesh.fields["Scale3D"] = prop("Scale3D", "StructProperty", 12, structure="Vector")
        for name in ("HiddenGame", "bOwnerNoSee", "bOnlyOwnerSee", "bAttached", "bIgnoreOwnerHidden"):
            mesh.fields[name] = prop(name, "BoolProperty", 4)
        for name in ("Owner", "Outer"):
            mesh.fields[name] = prop(name, "ObjectProperty", 8)
        for name, fields in (("SetTranslation", (("NewTranslation", "StructProperty", 12, "Vector"),)),
                             ("SetRotation", (("NewRotation", "StructProperty", 12, "Rotator"),)),
                             ("SetScale3D", (("NewScale3D", "StructProperty", 12, "Vector"),)),
                             ("SetAbsolute", tuple((key, "BoolProperty", 4, None) for key in ("NewAbsoluteTranslation", "NewAbsoluteRotation", "NewAbsoluteScale"))),
                             ("SetActorCollision", tuple((key, "BoolProperty", 4, None) for key in ("NewCollideActors", "NewBlockActors", "NewAlwaysCheckCollision"))),
                             ("SetTraceBlocking", tuple((key, "BoolProperty", 4, None) for key in ("NewBlockZeroExtent", "NewBlockNonZeroExtent"))),
                             ("SetBlockRigidBody", (("bNewBlockRigidBody", "BoolProperty", 4, None),))):
            mesh.fields[name] = Function(name, inputs=fields)
        pawn.fields["AttachComponent"] = Function("AttachComponent", inputs=(("NewComponent", "ObjectProperty", 8, None),))
        pawn.fields["DetachComponent"] = Function("DetachComponent", inputs=(("ExComponent", "ObjectProperty", 8, None),))
        pawn.fields["bHidden"] = prop("bHidden", "BoolProperty", 4)
        projectile = self.classes["WillowGame.WillowProjectile"]
        projectile.fields["InitWithVelocity"] = Function("InitWithVelocity", inputs=(("StartingVelocity", "StructProperty", 12, "Vector"),))
        projectile.fields["SetLocation"] = Function("SetLocation", inputs=(("NewLocation", "StructProperty", 12, "Vector"),), returns=("BoolProperty", 4))
        projectile.fields["GetVelocity"] = Function("GetVelocity", outputs=(("ProjectileVelocity", "StructProperty", 12, "Vector"),), returns=("BoolProperty", 4))
        projectile.fields["SetVelocity"] = Function("SetVelocity", inputs=(("ProjectileVelocity", "StructProperty", 12, "Vector"),), returns=("BoolProperty", 4))
        projectile.fields["Definition"], projectile.fields["Instigator"] = prop("Definition", "ObjectProperty", 8), prop("Instigator", "ObjectProperty", 8)

    def add(self, path, kind, identifier, callback):
        key = (path, kind, identifier)
        if key in self.callbacks:
            return False
        self.callbacks[key] = callback
        return True

    def find_enum(self, path):
        self.enum_lookups.append(path)
        if path != self.template.Class.fields["DepthPriorityGroup"].Enum._path_name():
            raise AssertionError("Unexpected grenade depth-group enum")
        return self.depth_groups

    def remove(self, path, kind, identifier):
        self.callbacks.pop((path, kind, identifier), None)

    def construct_object(self, cls, outer, name, flags, template_obj=None):
        if flags or template_obj is not None or outer is not self.pc.Pawn:
            raise AssertionError("Preview must be fresh, never cloned from projectile component state")
        self.events.append("construct_preview")
        comp = Obj(cls, name)
        comp.Outer, comp.Owner, comp.bAttached = outer, None, False
        comp.StaticMesh = None
        comp.translation = NS(X=0., Y=0., Z=0.)
        comp.rotation = NS(Pitch=0, Yaw=0, Roll=0)
        comp.scale = NS(X=1., Y=1., Z=1.)
        comp.Scale, comp.Scale3D = 1., comp.scale
        comp.Bounds = NS(Origin=NS(X=0., Y=0., Z=0.), BoxExtent=NS(X=2., Y=2., Z=1.), SphereRadius=self.bounds_radius)
        def update_bounds():
            local = [value * getattr(comp.scale, axis) for value, axis in zip(self.asset_center, ("X", "Y", "Z"))]
            rotation = (comp.rotation.Pitch, comp.rotation.Yaw, comp.rotation.Roll)
            delta = grenade.rotate_offset(local, rotation)
            comp.Bounds.Origin = NS(**{axis: getattr(comp.translation, axis)+value for axis, value in zip(("X", "Y", "Z"), delta)})
            axes = [grenade.rotate_offset(tuple(1. if j==i else 0. for j in range(3)), rotation) for i in range(3)]
            lengths = [getattr(comp.scale, name) for name in ("X","Y","Z")]
            comp.Bounds.BoxExtent = NS(**{axis: sum(abs(axes[j][i]*lengths[j])*self.asset_extents[j] for j in range(3))
                                          for i,axis in enumerate(("X","Y","Z"))})
            rows = [tuple(v*lengths[i] for v in axes[i])+(0.,) for i in range(3)]
            rows.append((comp.translation.X,comp.translation.Y,comp.translation.Z,1.))
            comp.LocalToWorld = NS(**{plane: NS(**dict(zip(("X","Y","Z","W"),row)))
                                     for plane,row in zip(("XPlane","YPlane","ZPlane","WPlane"),rows)})
        comp.update_bounds = update_bounds
        def set_mesh(NewMesh, bForce):
            comp.StaticMesh = NewMesh
            self.events.append(("SetStaticMesh", {"NewMesh": NewMesh}))
            return True
        comp.SetStaticMesh = set_mesh
        for function in ("SetActorCollision", "SetTraceBlocking", "SetBlockRigidBody", "SetAbsolute", "SetTranslation", "SetRotation", "SetScale3D"):
            def setter(function=function, **values):
                self.events.append((function, values))
                if function == "SetTranslation":
                    comp.translation = values["NewTranslation"]
                if function == "SetRotation":
                    comp.rotation = values["NewRotation"]
                if function == "SetScale3D":
                    comp.scale = values["NewScale3D"]
                    comp.Scale3D = comp.scale
                if comp.bAttached and not self.defer_transforms:
                    comp.update_bounds()
            setattr(comp, function, setter)
        self.preview_components.append(comp)
        return comp

    def attach(self, NewComponent):
        self.events.append("attach")
        NewComponent.Owner, NewComponent.bAttached = self.pc.Pawn, True
        NewComponent.update_bounds()

    def detach(self, ExComponent):
        self.events.append("detach")
        if self.detach_ok:
            ExComponent.Owner, ExComponent.bAttached = None, False

    def fail_vanilla_animation(self):
        raise AssertionError("Manual mode must not call the vanilla animated ThrowGrenade")

    def spawn_current_projectile(self):
        self.throw_count += 1
        self.events.append("native_throw")
        if not self.simulate_init:
            return None
        obj = Obj(self.classes["WillowGame.WillowProjectile"], "NativeGrenadeProjectile")
        obj.Definition = self.pc.LastProjectileDefinition if not self.other_definition else self.weapon
        obj.Instigator = self.pc.Pawn if not self.other_instigator else self.weapon
        obj.SetLocation = lambda NewLocation: self.location_ok
        args = NS(StartingVelocity=NS(X=1000., Y=0., Z=1000.))
        obj.GetVelocity = lambda ProjectileVelocity: (True, args.StartingVelocity)
        def set_velocity(ProjectileVelocity):
            args.StartingVelocity = ProjectileVelocity
            self.actual_velocity = vars(ProjectileVelocity).copy()
            return True
        obj.SetVelocity = set_velocity
        self.actual_velocity = vars(args.StartingVelocity).copy()
        return obj


class BackendTests(unittest.TestCase):
    def fixture(self):
        sdk = Sdk()
        native = Native(sdk)
        backend = grenade.GrenadeBackend(sdk, sdk.weak, native, lambda: sdk.clock)
        backend.install()
        return sdk, native, backend

    def tick(self, sdk, backend):
        backend.tick(sdk.pc, None, None, None)

    def hold(self, sdk, native, backend):
        native.command.mode = 1
        self.tick(sdk, backend)
        self.assertEqual(native.acks[-1], (1, 1))

    def test_stereo_pair_never_moves_preview_before_right_eye(self):
        sdk, native, backend = self.fixture()
        native.render_phase = NS(active=True, pairSerial=10, eye=0)
        self.hold(sdk, native, backend)
        component = sdk.preview_components[0]
        position = vars(component.translation).copy()
        event_count = len(sdk.events)
        native.command.position = (150., 230., 290.)
        native.command.rotation = (8000, 12000, 4000)
        native.render_phase.eye = 1
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.events), event_count, "right-eye tick mutated the engine component")
        self.assertEqual(vars(component.translation), position)
        # A second tick before eye zero of the same pair must also stay frozen.
        native.render_phase.eye = 0
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.events), event_count)
        native.render_phase.pairSerial = 11
        self.tick(sdk, backend)
        self.assertNotEqual(vars(component.translation), position)
        self.assertEqual(len(sdk.preview_components), 1)

    def test_stereo_grab_on_right_waits_for_next_left_eye(self):
        sdk, native, backend = self.fixture()
        native.render_phase = NS(active=True, pairSerial=10, eye=1)
        native.command.mode = 1
        self.tick(sdk, backend)
        self.assertEqual(sdk.preview_components, [])
        native.render_phase = NS(active=True, pairSerial=11, eye=0)
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.preview_components), 1)
        self.assertEqual(native.acks[-1], (1, 1))

    def test_stereo_cancel_and_safe_release_do_not_detach_between_eyes(self):
        for mode in (0, 2):
            with self.subTest(mode=mode):
                sdk, native, backend = self.fixture()
                native.render_phase = NS(active=True, pairSerial=10, eye=0)
                self.hold(sdk, native, backend)
                component = sdk.preview_components[0]
                native.command.mode = mode
                native.render_phase.eye = 1
                self.tick(sdk, backend)
                self.assertTrue(component.bAttached)
                native.render_phase = NS(active=True, pairSerial=11, eye=0)
                self.tick(sdk, backend)
                self.assertFalse(component.bAttached)
                self.assertEqual(sdk.throw_count, 0)

    def test_stationary_preview_does_not_recreate_render_state_every_tick(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        event_count = len(sdk.events)
        for _ in range(8):
            self.tick(sdk, backend)
        self.assertEqual(len(sdk.events), event_count, "unchanged pose still dirties component render state")

    def test_stereo_identity_mismatch_still_cleans_up_immediately(self):
        sdk, native, backend = self.fixture()
        native.render_phase = NS(active=True, pairSerial=10, eye=0)
        self.hold(sdk, native, backend)
        native.render_phase.eye = 1
        native.command.pawn = 0x12345000
        self.tick(sdk, backend)
        self.assertIsNone(backend.preview)
        self.assertEqual(native.acks[-1], (1, 2))

    def test_stereo_abort_clears_pair_latch_without_losing_preview(self):
        sdk, native, backend = self.fixture()
        native.render_phase = NS(active=True, pairSerial=10, eye=0)
        self.hold(sdk, native, backend)
        native.render_phase = NS(active=False, pairSerial=0, eye=0)
        native.command.position = (120., 200., 300.)
        self.tick(sdk, backend)
        native.render_phase = NS(active=True, pairSerial=11, eye=0)
        native.command.position = (130., 200., 300.)
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.preview_components), 1)
        self.assertAlmostEqual(sdk.preview_components[0].Bounds.Origin.X, 130.)

    def test_unchanged_pose_across_new_stereo_pairs_has_no_transform_writes(self):
        sdk, native, backend = self.fixture()
        native.render_phase = NS(active=True, pairSerial=10, eye=0)
        self.hold(sdk, native, backend)
        count = len(sdk.events)
        for pair in (11, 12, 13):
            native.render_phase.pairSerial = pair
            self.tick(sdk, backend)
        self.assertEqual(len(sdk.events), count)

    def test_ctypes_phase_layout_matches_native_abi(self):
        self.assertEqual(ctypes.sizeof(native_bridge.Command), 96)
        self.assertEqual(ctypes.sizeof(native_bridge.RenderPhase), 32)
        self.assertEqual(native_bridge.RenderPhase.pairSerial.offset, 8)
        self.assertEqual(native_bridge.RenderPhase.eye.offset, 24)
        self.assertEqual(native_bridge.RenderPhase.active.offset, 28)

    def test_grip_geometry_layout_and_bridge_serialization(self):
        self.assertEqual(ctypes.sizeof(native_bridge.GripGeometry), 64)
        self.assertEqual(native_bridge.GripGeometry.token.offset, 8)
        self.assertEqual(native_bridge.GripGeometry.halfExtents.offset, 48)
        self.assertEqual(native_bridge.GripGeometry.valid.offset, 60)
        bridge = native_bridge.NativeBridge.__new__(native_bridge.NativeBridge)
        seen = []
        def capture(pointer, size):
            value = ctypes.cast(pointer, ctypes.POINTER(native_bridge.GripGeometry)).contents
            seen.append((value.abi, size, value.token, value.controller, value.pawn, value.weapon,
                         tuple(value.halfExtents), value.valid))
            return 1
        bridge._grip_geometry = capture
        bridge.grip_geometry(2**40+1, (0x10000, 0x20000, 0x30000), (2, 3, 1))
        self.assertEqual(seen[-1], (2, 64, 2**40+1, 0x10000, 0x20000, 0x30000, (2., 3., 1.), 1))
        bridge.grip_geometry(2**40+1, (0x10000, 0x20000, 0x30000), (2, 3, 1), render_profile=True)
        self.assertEqual(seen[-1][-1],2)
        bridge.grip_geometry(2**40+1, (0x10000, 0x20000, 0x30000))
        self.assertEqual(seen[-1][-1], 0)

    def test_grip_observation_retains_rotation_and_visible_center(self):
        sdk, native, backend = self.fixture()
        native.command.rotation = (1729, 13526, -12052)
        self.hold(sdk, native, backend)
        self.tick(sdk, backend)
        self.tick(sdk, backend)
        component = sdk.preview_components[0]
        self.assertEqual(vars(component.rotation), dict(zip(("Pitch", "Yaw", "Roll"), native.command.rotation)))
        for axis, expected in zip(("X", "Y", "Z"), native.command.position):
            self.assertAlmostEqual(getattr(component.Bounds.Origin, axis), expected)
        self.assertIsNotNone(backend.preview.grip_half_extents)
        for observed,expected in zip(backend.preview.grip_half_extents,(2.,2.,1.)):
            self.assertAlmostEqual(observed,expected)
        self.assertEqual(native.grip_geometries[-1][0:2], (1,(sdk.pc.pointer,sdk.pc.Pawn.pointer,sdk.weapon.pointer)))
        self.assertTrue(component.bIgnoreOwnerHidden)
        self.assertFalse(component.HiddenGame)

    def test_bad_grip_bounds_fall_back_without_removing_preview(self):
        for bad in (None, NS(X=float("nan"), Y=2., Z=1.), NS(X=200., Y=2., Z=1.)):
            with self.subTest(bad=bad):
                sdk, native, backend = self.fixture()
                native.command.rotation = (1024, 2048, 4096)
                self.hold(sdk, native, backend)
                sdk.preview_components[0].Bounds.BoxExtent = bad
                self.tick(sdk, backend)
                self.assertIsNone(backend.preview.grip_half_extents)
                self.assertIsNone(native.grip_geometries[-1][-1])
                self.assertTrue(sdk.preview_components[0].bAttached)
                self.assertEqual(vars(sdk.preview_components[0].rotation), {"Pitch": 1024, "Yaw": 2048, "Roll": 4096})

    def test_stationary_grip_refreshes_geometry_without_scene_writes(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        event_count, data_count = len(sdk.events), len(native.grip_geometries)
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.events), event_count)
        self.assertGreater(len(native.grip_geometries), data_count)
        native.command.mode = 0
        self.tick(sdk, backend)
        self.assertIsNone(native.grip_geometries[-1][-1])

    def test_startup_and_idle_never_allocate_or_throw(self):
        sdk, native, backend = self.fixture()
        self.assertEqual(sdk.events, [])
        self.tick(sdk, backend)
        self.assertEqual(sdk.events, [])
        self.assertEqual(sdk.throw_count, 0)

    def test_launcher_guard_uses_official_non_rpc_entries_and_local_weapon_only(self):
        sdk, native, backend = self.fixture()
        self.tick(sdk, backend)
        self.assertEqual(set(backend.reload_hooks), {"WillowGame.WillowWeapon:StartReload", "WillowGame.WillowWeapon:BeginReload"})
        self.assertEqual(native.reload_heartbeats[-1], (sdk.weapon.pointer, True))
        fn = sdk.weapon.Class.fields["StartReload"]
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, fn), sdk.hooks.Block)
        remote = Obj(sdk.weapon.Class, "RemoteWeapon")
        self.assertIsNone(backend.reload_pre(remote, None, None, fn))
        native.allow_block = False  # Explicit native manual-mode configuration, never missing geometry.
        self.assertIsNone(backend.reload_pre(sdk.weapon, None, None, fn))

    def test_missing_guard_reports_incomplete_coverage_without_claiming_vanilla_fallback(self):
        sdk = Sdk()
        sdk.weapon.Class.fields.pop("BeginReload")
        native = Native(sdk)
        backend = grenade.GrenadeBackend(sdk, lambda obj: lambda: obj, native, clock=lambda: sdk.clock)
        backend.install()
        self.assertEqual(backend.reload_hooks, [])
        self.hold(sdk, native, backend)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertIsNone(backend.reload_pre(sdk.weapon, None, None, None))
        self.assertTrue(any("coverage INCOMPLETE" in line for line in sdk.errors))

    def test_launcher_partial_registration_rolls_back_only_own_hooks(self):
        sdk = Sdk()
        original = sdk.hooks.add_hook
        sdk.hooks.add_hook = lambda path, *args: False if path.endswith(":BeginReload") else original(path, *args)
        native = Native(sdk)
        backend = grenade.GrenadeBackend(sdk, lambda obj: lambda: obj, native)
        backend.install()
        self.assertEqual(backend.reload_hooks, [])
        self.assertEqual(len(sdk.callbacks), 1)  # Grenade PlayerTick remains installed.

    def test_local_manual_guard_does_not_fail_open_with_grenade_disable_or_pause(self):
        for mode in ("disable", "pause", "client", "switch", "quarantine"):
            with self.subTest(mode=mode):
                sdk, native, backend = self.fixture()
                self.tick(sdk, backend)
                if mode == "disable": backend.set_enabled(False)
                if mode == "pause": sdk.pc.Pawn.WorldInfo.Pauser = sdk.pc
                if mode == "client": sdk.pc.Pawn.Role = 2
                if mode == "switch": sdk.pc.Pawn.Weapon = Obj(sdk.weapon.Class, "OtherWeapon")
                if mode == "quarantine": backend.quarantined = True
                result=backend.reload_pre(sdk.weapon, None, None, None)
                if mode=="switch": self.assertIsNone(result)
                else: self.assertIs(result,sdk.hooks.Block)

    def test_bridge_failure_revokes_readiness_but_still_blocks_verified_local_vanilla(self):
        sdk, native, backend = self.fixture()
        self.tick(sdk, backend)
        native.block_reload = lambda weapon: (_ for _ in ()).throw(RuntimeError("bridge error"))
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, None),sdk.hooks.Block)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.tick(sdk, backend)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertTrue(backend.reload_fault)
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, None),sdk.hooks.Block)
        remote=Obj(sdk.weapon.Class,"RemoteWeapon")
        self.assertIsNone(backend.reload_pre(remote,None,None,None))

    def test_launcher_guard_does_not_depend_on_available_grenades(self):
        sdk, native, backend = self.fixture()
        sdk.available = False
        self.tick(sdk, backend)
        self.assertEqual(native.reload_heartbeats[-1], (sdk.weapon.pointer, True))
        self.assertFalse(native.heartbeats[-1][1])

    def test_verified_local_reload_stays_blocked_if_bridge_heartbeat_and_logger_all_fail(self):
        sdk,native,backend=self.fixture()
        self.tick(sdk,backend)
        def fail(*args): raise RuntimeError("guard/reporting unavailable")
        native.block_reload=fail
        native.reload_heartbeat=fail
        sdk.logging.error=fail
        self.assertIs(backend.reload_pre(sdk.weapon,None,None,None),sdk.hooks.Block)

    def test_missing_local_identity_does_not_block_an_unrelated_actor(self):
        sdk,native,backend=self.fixture()
        self.tick(sdk,backend)
        sdk.pc.Pawn.Controller=None
        self.assertIsNone(backend.reload_pre(sdk.weapon,None,None,None))

    def test_holding_backend_keeps_projectile_calls_in_separate_release_launcher(self):
        tree = ast.parse(Path(grenade.__file__).read_text(encoding="utf-8"))
        forbidden = {"Spawn", "ThrowGrenade", "Behavior_SpawnCurrentProjectile", "ConsumeProjectileResource",
                     "SetLocation", "SetVelocity", "Init", "InitWithVelocity"}
        calls = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        self.assertFalse(calls & forbidden, f"Unsafe game call returned: {calls & forbidden}")

    def test_holding_uses_only_owned_collision_free_preview(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        self.assertEqual(len(sdk.preview_components), 1)
        self.assertEqual(sdk.throw_count, 0)
        self.assertFalse(sdk.template.bAttached)
        copy = sdk.preview_components[0]
        self.assertFalse(copy.HiddenGame)
        self.assertFalse(copy.bOwnerNoSee)
        self.assertFalse(copy.bOnlyOwnerSee, "owner-only preview may be culled by the VR view actor")
        self.assertTrue(copy.bIgnoreOwnerHidden, "first-person owner hiding must not cull the owned cosmetic model")
        self.assertTrue(sdk.pc.Pawn.bHidden, "test must not unhide the pawn or disturb body filtering")
        self.assertFalse(sdk.template.bIgnoreOwnerHidden, "shared projectile template was mutated")
        self.assertTrue(sdk.template.HiddenGame, "template visibility was mutated")
        self.assertTrue(sdk.template.bOwnerNoSee, "shared template owner mask was mutated")
        self.assertEqual(vars(sdk.pc.Pawn.Location), {"X": 1., "Y": 2., "Z": 3.})
        self.assertEqual(sdk.events[1][0], "SetActorCollision")
        self.assertFalse(any(sdk.events[1][1].values()))
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.preview_components), 1)

    def test_fresh_preview_uses_mesh_asset_not_projectile_render_state(self):
        sdk, native, backend = self.fixture()
        sdk.template.ReplacementPrimitive = sdk.weapon
        self.hold(sdk, native, backend)
        copy = sdk.preview_components[0]
        self.assertIs(copy.StaticMesh, sdk.asset)
        self.assertFalse(hasattr(copy, "ReplacementPrimitive"))
        self.assertEqual(copy.DepthPriorityGroup, sdk.depth_groups.SDPG_World)
        self.assertNotEqual(copy.DepthPriorityGroup, sdk.depth_groups.SDPG_UnrealEdBackground)
        self.assertEqual(sdk.template.DepthPriorityGroup, 1)
        self.assertIs(sdk.template.ReplacementPrimitive, sdk.weapon)

    def test_depth_group_comes_from_reflected_enum_not_a_guessed_number(self):
        sdk, native, backend = self.fixture()
        sdk.depth_groups.SDPG_World = 4  # A different mock layout must resolve by name.
        self.hold(sdk, native, backend)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup, 4)

    def test_depth_enum_uses_sdk_path_verbatim_including_subobject_separator(self):
        sdk, native, backend = self.fixture()
        path = "Engine.Scene:ESceneDepthPriorityGroup"
        sdk.template.Class.fields["DepthPriorityGroup"].Enum = Meta("ESceneDepthPriorityGroup", path)
        self.tick(sdk, backend)  # Startup must publish ready without allocating.
        self.assertEqual(native.heartbeats[-1], ((sdk.pc.pointer, sdk.pc.Pawn.pointer, sdk.weapon.pointer), True))
        self.assertFalse(sdk.errors)
        self.assertEqual(sdk.preview_components, [])
        self.assertEqual(sdk.enum_lookups[-1], path)
        self.assertEqual(sum("Preview render schema:" in line and path in line for line in sdk.notices), 1)
        self.hold(sdk, native, backend)
        self.assertEqual(sdk.preview_components[0].DepthPriorityGroup, sdk.depth_groups.SDPG_World)
        self.assertEqual(sum("Preview render schema:" in line for line in sdk.notices), 1)

    def test_missing_or_wrong_depth_enum_fails_before_allocating(self):
        for enum in (None, Meta("WrongEnum", "Engine.Scene.WrongEnum")):
            with self.subTest(enum=enum):
                sdk, native, backend = self.fixture()
                sdk.template.Class.fields["DepthPriorityGroup"].Enum = enum
                native.command.mode = 1
                self.tick(sdk, backend)
                self.assertEqual(sdk.preview_components, [])
                self.assertNotIn("attach", sdk.events)
                self.assertEqual(sdk.throw_count, 0)

    def test_mesh_center_stays_in_palm_when_full_wrist_roll_changes(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        comp = sdk.preview_components[0]
        self.assertIsNotNone(backend.preview.center_offset)
        native.command.rotation = (8192, 16384, 12288)
        native.command.position = (120., 210., 290.)
        self.tick(sdk, backend)
        for axis, value in zip(("X", "Y", "Z"), native.command.position):
            self.assertAlmostEqual(getattr(comp.Bounds.Origin, axis), value, places=5)
        self.assertEqual(comp.rotation.Roll, 12288)

    def test_safe_release_never_creates_projectile_or_spends_ammo(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        native.command.mode = 2
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)
        self.assertFalse(hasattr(sdk, "actual_velocity"))
        self.assertEqual(native.acks[-1], (1, 2))
        self.assertIsNone(backend.preview)
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)
        self.assertEqual({path for path, _, _ in sdk.callbacks},
                         {grenade.TICK, "WillowGame.WillowWeapon:StartReload", "WillowGame.WillowWeapon:BeginReload"},
                         "No projectile Init/InitWithVelocity hooks should be installed")

    def test_multiple_unsupported_launches_retire_tokens_without_disabling_pickup(self):
        sdk, native, backend = self.fixture()
        for token in (1, 2, 3):
            native.command.token, native.command.mode = token, 1
            self.tick(sdk, backend)
            self.assertEqual(native.acks[-1], (token, 1))
            native.command.mode = 2
            self.tick(sdk, backend)
            self.assertEqual(native.acks[-1], (token, 2))
            self.assertFalse(backend.quarantined)
            self.assertIsNone(sdk.pc.LastProjectileDefinition)
            sdk.clock += .6  # Unsupported release schema has the normal safe retry cooldown.
        self.assertEqual(sdk.throw_count, 0)
        self.assertEqual(len(sdk.preview_components), 3)
        self.assertTrue(all(not component.bAttached for component in sdk.preview_components))
        self.assertEqual(len(sdk.callbacks), 3)

    def test_safe_release_does_not_touch_native_last_projectile_definition(self):
        sdk, native, backend = self.fixture()
        previous = sdk.weapon
        sdk.pc.LastProjectileDefinition = previous
        sdk.simulate_init = False
        self.hold(sdk, native, backend)
        native.command.mode = 2
        self.tick(sdk, backend)
        self.assertIs(sdk.pc.LastProjectileDefinition, previous)
        self.assertFalse(backend.quarantined)
        self.assertEqual(sdk.throw_count, 0)

    def test_return_to_pouch_or_tracking_cancel_spends_nothing(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        native.command.mode = 0
        self.tick(sdk, backend)
        self.assertIsNone(backend.preview)
        self.assertEqual(sdk.throw_count, 0)

    def test_release_without_preview_cannot_throw(self):
        sdk, native, backend = self.fixture()
        native.command.mode = 2
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)

    def test_wrong_pawn_or_weapon_cannot_pickup(self):
        for field in ("controller", "pawn", "weapon"):
            with self.subTest(field=field):
                sdk, native, backend = self.fixture()
                setattr(native.command, field, getattr(native.command, field) + 8)
                native.command.mode = 1
                self.tick(sdk, backend)
                self.assertEqual(sdk.events, [])
                self.assertEqual(sdk.throw_count, 0)

    def test_remote_client_or_paused_world_not_enabled(self):
        for paused in (False, True):
            sdk, native, backend = self.fixture()
            if paused:
                sdk.pc.Pawn.WorldInfo.Pauser = sdk.pc
            else:
                sdk.pc.Pawn.Role = 2
            native.command.mode = 1
            self.tick(sdk, backend)
            self.assertEqual(sdk.events, [])
            self.assertFalse(native.heartbeats[-1][1])

    def test_safe_mode_never_creates_or_mutates_unrelated_projectiles(self):
        for field in ("other_instigator", "other_definition"):
            with self.subTest(field=field):
                sdk, native, backend = self.fixture()
                setattr(sdk, field, True)
                self.hold(sdk, native, backend)
                native.command.mode = 2
                self.tick(sdk, backend)
                self.assertFalse(hasattr(sdk, "actual_velocity"))
                sdk.clock += 2.
                self.tick(sdk, backend)
                self.assertEqual(sdk.throw_count, 0)

    def test_native_rejection_at_release_never_consumes_or_retries(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        sdk.available = False
        native.command.mode = 2
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)
        self.assertEqual(native.acks[-1], (1, 2))

    def test_failed_detach_quarantines_without_destroy_or_more_allocations(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        sdk.detach_ok = False
        native.command.mode = 0
        self.tick(sdk, backend)
        self.assertTrue(backend.quarantined)
        native.command.mode = 1
        native.command.token = 2
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.preview_components), 1)
        self.assertEqual(sdk.throw_count, 0)

    def test_unknown_preview_schema_fails_before_construction(self):
        sdk, native, backend = self.fixture()
        del sdk.template.Class.fields["SetAbsolute"]
        native.command.mode = 1
        self.tick(sdk, backend)
        self.assertEqual(sdk.events, [])
        self.assertEqual(sdk.throw_count, 0)

    def test_visual_mode_does_not_need_projectile_or_spawn_function_abis(self):
        sdk, native, backend = self.fixture()
        cls = sdk.classes["WillowGame.WillowProjectile"]
        # The shipped package has bool return + Vector OUT, not Vector return.
        cls.fields["GetVelocity"] = Function("GetVelocity", returns=("StructProperty", 12))
        del sdk.pc.Class.fields["Behavior_SpawnCurrentProjectile"]
        del sdk.pc.Class.fields["LastProjectileDefinition"]
        self.hold(sdk, native, backend)
        native.command.mode = 2
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)
        self.assertEqual(native.acks[-1], (1, 2))

    def test_zero_definition_scale_is_native_no_override_not_invisible_mesh(self):
        sdk, native, backend = self.fixture()
        sdk.definition.Scale = NS(X=0., Y=0., Z=0.)
        sdk.template.Scale3D = NS(X=.75, Y=1.25, Z=2.)
        self.hold(sdk, native, backend)
        scaling = next(values for name, values in (entry for entry in sdk.events if isinstance(entry, tuple)) if name == "SetScale3D")
        self.assertEqual(vars(scaling["NewScale3D"]), {"X": .75, "Y": 1.25, "Z": 2.})
        self.assertEqual(vars(sdk.definition.Scale), {"X": 0., "Y": 0., "Z": 0.})
        self.assertEqual(sdk.throw_count, 0)

    def test_explicit_definition_scale_composes_with_mesh_scale(self):
        self.assertEqual(grenade.grenade_preview_scale((.5, 2, 1), (2, .25, 3)), (1., .5, 3.))
        self.assertEqual(grenade.grenade_preview_scale((-1, 1, 1), (0, 0, 0)), (-1., 1., 1.))

    def test_invalid_scale_is_rejected_before_any_engine_allocation(self):
        for values in ((0, 1, 1), (float("nan"), 1, 1), (float("inf"), 1, 1), (101, 1, 1)):
            with self.subTest(values=values):
                sdk, native, backend = self.fixture()
                sdk.definition.Scale = NS(X=values[0], Y=values[1], Z=values[2])
                native.command.mode = 1
                self.tick(sdk, backend)
                self.assertEqual(sdk.events, [])
                self.assertEqual(sdk.throw_count, 0)
                self.assertFalse(native.heartbeats[-1][1])

    def test_menu_disable_queues_cleanup_until_player_tick(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        before = list(sdk.events)
        backend.set_enabled(False)
        self.assertEqual(sdk.events, before)
        self.tick(sdk, backend)
        self.assertIsNone(backend.preview)
        self.assertEqual(sdk.throw_count, 0)
        self.assertFalse(native.heartbeats[-1][1])

    def test_cancelled_token_never_reallocates_on_replay(self):
        sdk, native, backend = self.fixture()
        self.hold(sdk, native, backend)
        native.command.mode = 0
        self.tick(sdk, backend)
        native.command.mode = 1
        self.tick(sdk, backend)
        self.assertEqual(len(sdk.preview_components), 1)

    def test_safe_mode_never_calls_native_spawn_even_if_legacy_helper_is_broken(self):
        sdk, native, backend = self.fixture()
        sdk.simulate_init = False
        self.hold(sdk, native, backend)
        native.command.mode = 2
        self.tick(sdk, backend)
        sdk.clock += 2
        self.tick(sdk, backend)
        self.assertFalse(backend.quarantined)
        self.assertEqual(len(sdk.callbacks), 3)
        native.command.token, native.command.mode = 2, 1
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)
        self.assertEqual(len(sdk.preview_components), 2)

    def test_safe_release_never_reaches_blocked_actor_set_location(self):
        sdk, native, backend = self.fixture()
        sdk.location_ok = False
        self.hold(sdk, native, backend)
        native.command.mode = 2
        self.tick(sdk, backend)
        self.assertFalse(backend.quarantined)
        self.assertEqual(sdk.throw_count, 0)
        self.assertFalse(hasattr(sdk, "actual_velocity"))
        self.tick(sdk, backend)
        self.assertEqual(sdk.throw_count, 0)


if __name__ == "__main__":
    unittest.main()
