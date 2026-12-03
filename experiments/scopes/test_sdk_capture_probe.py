"""SDK/capture lifecycle simulation. No game, real SDK, DLL or INI is loaded."""

from types import SimpleNamespace as NS
import threading
import unittest

import sdk_capture_probe as capture


class FakePort:
    def __init__(self):
        self.in_tick = True
        self.context = capture.Context((1, 2, 3, 4, 5), 25.7, None, None)
        self.calls = []
        self.fail_preflight = self.fail_update = self.fail_create = False
        self.cleanup_ok = True
        self.during_create = self.during_update = None

    def inspect(self, pc):
        self.calls.append("inspect")
        return self.context

    def preflight(self, context):
        self.calls.append("preflight")
        if self.fail_preflight:
            raise capture.Unsupported("missing Create schema")

    def create(self, context, spec):
        self.calls.append("create")
        handle = object()
        if self.during_create:
            self.during_create()
        if self.fail_create:
            raise capture.PartialCreation("creation failed after spawn", handle)
        return handle

    def update(self, context, handle):
        self.calls.append("update")
        if self.during_update:
            self.during_update()
        if self.fail_update:
            raise capture.Unsupported("update failed")

    def release(self, handle):
        self.calls.append("release")
        return self.cleanup_ok


class LifecycleTests(unittest.TestCase):
    def session(self):
        port = FakePort()
        return port, capture.CaptureSession(port)

    def test_default_off_and_explicit_consent(self):
        port, session = self.session()
        session.tick(None)
        self.assertEqual(port.calls, [])
        with self.assertRaises(capture.Unsupported):
            session.request_start()
        with self.assertRaises(capture.Unsupported):
            session.request_start(allow_engine_creation=1)
        self.assertFalse(session.status()["vr_submission_enabled"])

    def test_preflight_only_does_not_allocate_or_update(self):
        port, session = self.session()
        session.request_preflight()
        self.assertEqual(port.calls, [])
        session.tick(None)
        self.assertEqual(port.calls, ["inspect", "preflight"])
        self.assertEqual(session.status()["readiness"], "schemas_supported_not_gpu_verified")
        self.assertFalse(session.desired)

    def test_unsupported_preflight_does_not_allocate(self):
        port, session = self.session()
        port.fail_preflight = True
        session.request_preflight()
        session.tick(None)
        self.assertIn("unsupported", session.status()["readiness"])
        self.assertNotIn("create", port.calls)

    def test_start_create_once_update_twice_stop_on_tick(self):
        port, session = self.session()
        session.request_start(allow_engine_creation=True)
        self.assertEqual(port.calls, [])
        session.tick(None)
        session.tick(None)
        self.assertEqual(port.calls.count("create"), 1)
        self.assertEqual(session.status()["update_requests_not_verified_frames"], 2)
        self.assertFalse(session.status()["gpu_pixels_verified"])
        session.request_stop()
        self.assertEqual(port.calls.count("release"), 0)
        session.tick(None)
        self.assertEqual(port.calls.count("release"), 1)
        self.assertFalse(session.status()["has_owned_actor"])

    def test_no_tick_outside_hook(self):
        port, session = self.session()
        port.in_tick = False
        with self.assertRaises(capture.Unsupported):
            session.tick(None)
        self.assertEqual(port.calls, [])

    def test_identity_change_releases_before_replacement(self):
        port, session = self.session()
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        port.calls.clear()
        port.context = capture.Context((1, 2, 6, 7, 8), 20, None, None)
        session.tick(None)
        self.assertEqual(port.calls, ["inspect", "release", "preflight", "create", "update"])

    def test_identity_loss_retires_capture(self):
        port, session = self.session()
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        port.context = None
        session.tick(None)
        self.assertFalse(session.status()["has_owned_actor"])

    def test_partial_allocation_is_released_and_no_automatic_retry(self):
        port, session = self.session()
        port.fail_create = True
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        session.tick(None)
        self.assertEqual(port.calls.count("create"), 1)
        self.assertEqual(port.calls.count("release"), 1)
        self.assertIsNotNone(session.status()["fault"])

    def test_cleanup_refusal_quarantines_and_blocks_allocations(self):
        port, session = self.session()
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        port.cleanup_ok = False
        session.request_stop()
        session.tick(None)
        self.assertTrue(session.status()["quarantined"])
        with self.assertRaises(capture.Unsupported):
            session.request_start(allow_engine_creation=True)
        before = port.calls[:]
        session.tick(None)
        self.assertEqual(port.calls, before)
        self.assertEqual(port.calls.count("release"), 1)

    def test_quarantine_cleanup_retry_requires_a_new_explicit_stop(self):
        port, session = self.session()
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        port.cleanup_ok = False
        session.request_stop()
        session.tick(None)
        port.cleanup_ok = True
        session.tick(None)
        self.assertTrue(session.status()["quarantined"])
        session.request_stop()
        session.tick(None)
        self.assertFalse(session.status()["quarantined"])
        self.assertFalse(session.status()["has_owned_actor"])

    def test_failed_update_releases(self):
        port, session = self.session()
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        port.fail_update = True
        session.tick(None)
        self.assertFalse(session.desired)
        self.assertEqual(port.calls.count("release"), 1)

    def test_stop_from_nested_callback_during_create_does_not_deadlock(self):
        port, session = self.session()
        port.during_create = session.request_stop
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        self.assertEqual(port.calls, ["inspect", "preflight", "create", "release"])

    def test_nested_update_does_not_reenter(self):
        port, session = self.session()
        port.during_update = lambda: session.tick(None)
        session.request_start(allow_engine_creation=True)
        session.tick(None)
        self.assertEqual(port.calls.count("update"), 1)

    def test_invalid_budget_is_rejected_before_engine_work(self):
        for spec in (capture.Spec(width=2048, height=2048), capture.Spec(width=512, height=256),
                     capture.Spec(fps=1000), capture.Spec(near=100, far=10)):
            with self.assertRaises(capture.Unsupported):
                capture.CaptureSession(FakePort(), spec)


class Meta:
    def __init__(self, name, path=None):
        self.Name = name
        self.path = path or name
        self.Class = NS(Name="Class")
        self.fields = {}
        self.ClassDefaultObject = None

    def _path_name(self):
        return self.path

    def _inherits(self, other):
        return self is other

    def _find(self, name):
        if name not in self.fields:
            raise capture.Unsupported(f"Missing reflected field: {self.Name}.{name}")
        return self.fields[name]

    def _find_prop(self, name):
        return self._find(name)


def prop(name, kind, size, offset=0, flags=0, structure=None):
    return NS(Name=name, Class=NS(Name=kind), ElementSize=size, ArrayDim=1,
              Offset_Internal=offset, PropertyFlags=flags, Struct=NS(Name=structure), Enum=None)


class Function(Meta):
    def __init__(self, name, inputs=(), returns=None, outputs=(), flags=capture.NATIVE, path=None):
        super().__init__(name, path)
        self.Class = NS(Name="Function")
        self.FunctionFlags = flags
        offset = 0
        for field_name, kind, size, structure in inputs:
            self.fields[field_name] = prop(field_name, kind, size, offset, capture.PARM, structure)
            offset += size
        for field_name, kind, size, structure in outputs:
            self.fields[field_name] = prop(field_name, kind, size, offset, capture.PARM | capture.OUT, structure)
            offset += size
        if returns:
            kind, size = returns
            self.fields["ReturnValue"] = prop("ReturnValue", kind, size, offset, capture.PARM | capture.RETURN)
            offset += size
        self.ParamsSize = offset

    def _properties(self):
        return iter(self.fields.values())


class Obj:
    next_address = 0x10000

    def __init__(self, cls, name, path=None):
        Obj.next_address += 0x1000
        self.pointer = Obj.next_address
        self.Class, self.Name = cls, name
        self.path = path or name
        self.dead = False

    def _get_address(self):
        return self.pointer

    def _path_name(self):
        return self.path


class FakeSdk:
    def __init__(self):
        paths = ("Engine.SceneCapture2DActor", "Engine.SceneCapture2DComponent", "Engine.TextureRenderTarget2D",
                 "WillowGame.WillowPlayerController", "WillowGame.WillowPlayerPawn", "WillowGame.WillowWeapon",
                 "Engine.LocalPlayer")
        self.classes = {path: Meta(path.rsplit(".", 1)[-1], path) for path in paths}
        self.events, self.errors = [], []
        self.notices = []
        self.targets = []
        self.destroy_ok = True
        self.bad_target_size = False
        self.after_spawn = None
        self.hooks = NS(Type=NS(POST="POST"), add_hook=self.add_hook, remove_hook=self.remove_hook,
                        has_hook=lambda *args: self.callback is not None and not self.removed)
        self.logging = NS(error=self.errors.append, info=self.notices.append)
        self.callback = None
        self.removed = False
        self._metadata()
        self.pc = Obj(self.classes["WillowGame.WillowPlayerController"], "WillowPlayerController_0")
        self.pc.Player = Obj(self.classes["Engine.LocalPlayer"], "LocalPlayer_0")
        self.pc.CachedFOVAngle = 100.0
        self.pc.Pawn = Obj(self.classes["WillowGame.WillowPlayerPawn"], "WillowPlayerPawn_0")
        self.pc.Pawn.Controller = self.pc
        self.weapon = Obj(self.classes["WillowGame.WillowWeapon"], "WillowWeapon_0")
        self.pc.Pawn.Weapon = self.weapon
        self.weapon.Owner, self.weapon.ZoomedEndFOV, self.weapon.ZoomState = self.pc.Pawn, 25.7, 0
        sight = Obj(Meta("WeaponPartDefinition"), "sight1", capture.SUPPORTED_SIGHT)
        sight.GestaltModeSkeletalMeshName = "sight2"
        kind = Obj(Meta("WeaponTypeDefinition"), "WeaponType", capture.SUPPORTED_TYPE)
        self.weapon.DefinitionData = NS(WeaponTypeDefinition=kind, SightPartDefinition=sight)
        self.weapon.GetZoomSocket = self.get_zoom_socket
        self.pc.Spawn = self.spawn
        self.bound_tick = NS(func=Function("PlayerTick", path="WillowGame.WillowPlayerController.PlayerTick"))

    @staticmethod
    def weak(obj):
        return lambda: obj if not obj.dead else None

    def find_class(self, path):
        return self.classes[path]

    def find_enum(self, path):
        if path != "Engine.Texture.EPixelFormat":
            raise capture.Unsupported("Wrong enum path")
        return NS(PF_A8R8G8B8=77)

    def find_all(self, path, exact=True):
        if path != "Engine.TextureRenderTarget2D":
            raise AssertionError("Unexpected global object scan")
        return iter(self.targets)

    def make_struct(self, name, **fields):
        if name not in ("Core.Object.Vector", "Core.Object.Rotator"):
            raise capture.Unsupported("Wrong struct")
        return NS(**fields)

    def _metadata(self):
        actor = self.classes["Engine.SceneCapture2DActor"]
        component = self.classes["Engine.SceneCapture2DComponent"]
        texture = self.classes["Engine.TextureRenderTarget2D"]
        actor.fields["SceneCapture"] = prop("SceneCapture", "ComponentProperty", 8)
        for name in ("bNoDelete", "bStatic"):
            actor.fields[name] = prop(name, "BoolProperty", 4)
        actor.ClassDefaultObject = NS(SceneCapture=NS(Class=component, TextureTarget=None),
                                     bNoDelete=False, bStatic=False)
        for name, kind, size in (("TextureTarget", "ObjectProperty", 8), ("FieldOfView", "FloatProperty", 4),
                                 ("NearPlane", "FloatProperty", 4), ("FarPlane", "FloatProperty", 4),
                                 ("FrameRate", "FloatProperty", 4), ("bAttached", "BoolProperty", 4),
                                 ("bUpdateMatrices", "BoolProperty", 4)):
            component.fields[name] = prop(name, kind, size)
        for name in ("SizeX", "SizeY"):
            texture.fields[name] = prop(name, "IntProperty", 4)
        self.classes["WillowGame.WillowWeapon"].fields["GetZoomSocket"] = Function("GetZoomSocket", outputs=(
            ("SocketLocation", "StructProperty", 12, "Vector"), ("SocketRotation", "StructProperty", 12, "Rotator")), flags=0x420500)
        component.fields["SetCaptureParameters"] = Function("SetCaptureParameters", inputs=(
            ("NewTextureTarget", "ObjectProperty", 8, None), ("NewFOV", "FloatProperty", 4, None),
            ("NewNearPlane", "FloatProperty", 4, None), ("NewFarPlane", "FloatProperty", 4, None)))
        component.fields["SetView"] = Function("SetView", inputs=(
            ("NewLocation", "StructProperty", 12, "Vector"), ("NewRotation", "StructProperty", 12, "Rotator")), flags=0x20401)
        component.fields["SetFrameRate"] = Function("SetFrameRate", inputs=(
            ("NewFrameRate", "FloatProperty", 4, None),), flags=0x20401)
        spawn = Function("Spawn", inputs=(
            ("SpawnClass", "ClassProperty", 8, None), ("SpawnOwner", "ObjectProperty", 8, None),
            ("SpawnTag", "NameProperty", 8, None), ("SpawnLocation", "StructProperty", 12, "Vector"),
            ("SpawnRotation", "StructProperty", 12, "Rotator"), ("ActorTemplate", "ObjectProperty", 8, None),
            ("bNoCollisionFail", "BoolProperty", 4, None)), returns=("ObjectProperty", 8), flags=0x24401)
        for name in ("SpawnOwner", "SpawnTag", "SpawnLocation", "SpawnRotation", "ActorTemplate", "bNoCollisionFail"):
            spawn.fields[name].PropertyFlags |= capture.OPTIONAL
        self.classes["WillowGame.WillowPlayerController"].fields["Spawn"] = spawn
        factory = Function("Create", inputs=(("InSizeX", "IntProperty", 4, None),
                                            ("InSizeY", "IntProperty", 4, None),
                                            ("InFormat", "ByteProperty", 1, None),
                                            ("InClearColor", "StructProperty", 16, "LinearColor"),
                                            ("bOnlyRenderOnce", "BoolProperty", 4, None)),
                           returns=("ObjectProperty", 8), flags=0x26401)
        # Real session 20048: one byte format then three bytes of padding.
        factory.fields["InClearColor"].Offset_Internal = 12
        factory.fields["bOnlyRenderOnce"].Offset_Internal = 28
        factory.fields["ReturnValue"].Offset_Internal = 32
        factory.ParamsSize = 40
        for name in ("InFormat", "InClearColor", "bOnlyRenderOnce"):
            factory.fields[name].PropertyFlags |= capture.OPTIONAL
        factory.fields["InFormat"].Enum = Meta("EPixelFormat", "Engine.Texture.EPixelFormat")
        texture.fields["Create"] = factory
        texture.ClassDefaultObject = NS(Create=self.create_texture)
        # ObjectProperty is also a valid reflected component pointer parameter.
        actor.fields["AttachComponent"] = Function("AttachComponent", inputs=(("NewComponent", "ObjectProperty", 8, None),))
        actor.fields["DetachComponent"] = Function("DetachComponent", inputs=(("ExComponent", "ObjectProperty", 8, None),))
        actor.fields["SetLocation"] = Function("SetLocation", inputs=(("NewLocation", "StructProperty", 12, "Vector"),), returns=("BoolProperty", 4))
        actor.fields["SetRotation"] = Function("SetRotation", inputs=(("NewRotation", "StructProperty", 12, "Rotator"),), returns=("BoolProperty", 4))
        actor.fields["Destroy"] = Function("Destroy", returns=("BoolProperty", 4))

    def add_hook(self, path, kind, identifier, callback):
        self.callback = callback
        self.removed = False
        return True

    def remove_hook(self, *args):
        self.removed = True
        return True

    def get_zoom_socket(self, SocketLocation, SocketRotation):
        if (vars(SocketLocation) != {"X": 0., "Y": 0., "Z": 0.} or
                vars(SocketRotation) != {"Pitch": 0, "Yaw": 0, "Roll": 0}):
            raise AssertionError("SDK output arguments must be initialized typed structs")
        self.events.append("GetZoomSocket")
        self.zoom_socket_arguments = (SocketLocation, SocketRotation)
        return Ellipsis, NS(X=1., Y=2., Z=3.), NS(Pitch=0, Yaw=-16384, Roll=0)

    def spawn(self, **kwargs):
        self.events.append("Spawn")
        actor = Obj(kwargs["SpawnClass"], "SceneCapture2DActor_0")
        actor.Owner, actor.Tag = kwargs["SpawnOwner"], kwargs["SpawnTag"]
        component = Obj(self.classes["Engine.SceneCapture2DComponent"], "SceneCapture2DComponent_0")
        component.Owner, component.bAttached, component.TextureTarget = actor, True, None
        component.bUpdateMatrices = True
        component.NearPlane, component.FarPlane = 1., 100000.
        actor.SceneCapture = component

        def detach(**args):
            self.events.append("DetachComponent")
            self.assert_component(component, args["ExComponent"])
            component.bAttached = False

        def attach(**args):
            self.events.append("AttachComponent")
            self.assert_component(component, args["NewComponent"])
            component.bAttached = True

        def set_parameters(**args):
            self.events.append("SetCaptureParameters")
            component.TextureTarget, component.FieldOfView = args["NewTextureTarget"], args["NewFOV"]
            component.NearPlane, component.FarPlane = args["NewNearPlane"], args["NewFarPlane"]

        def move(**args):
            self.events.append("SetTransform")
            return True

        def set_view(**args):
            self.events.append("SetView")
            component.last_view = args

        def set_rate(**args):
            self.events.append("SetFrameRate")
            component.FrameRate = args["NewFrameRate"]

        def destroy():
            self.events.append("Destroy")
            actor.dead = self.destroy_ok
            return self.destroy_ok

        actor.DetachComponent, actor.AttachComponent = detach, attach
        component.SetCaptureParameters = set_parameters
        component.SetView, component.SetFrameRate = set_view, set_rate
        actor.SetLocation = actor.SetRotation = move
        actor.Destroy = destroy
        self.actor, self.component = actor, component
        if self.after_spawn:
            self.after_spawn()
        return actor

    @staticmethod
    def assert_component(expected, actual):
        if actual is not expected:
            raise AssertionError("Mutated a foreign component")

    def create_texture(self, **kwargs):
        self.events.append("CreateTexture")
        if kwargs["InFormat"] != 77:
            raise AssertionError("Hardcoded/incorrect pixel format")
        texture = Obj(self.classes["Engine.TextureRenderTarget2D"], "TransientScopeTexture_0")
        texture.SizeX = 128 if self.bad_target_size else kwargs["InSizeX"]
        texture.SizeY = kwargs["InSizeY"]
        self.targets.append(texture)
        return texture


class AdapterTests(unittest.TestCase):
    def probe(self):
        sdk = FakeSdk()
        probe = capture.Probe(sdk, sdk.weak)
        probe.install()
        return sdk, probe

    def tick(self, sdk, probe, pc=None):
        probe._callback(pc or sdk.pc, None, None, sdk.bound_tick)

    def test_install_is_inert_preflight_is_read_only(self):
        sdk, probe = self.probe()
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])
        probe.request_preflight()
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])
        self.assertEqual(probe.session.status()["readiness"], "schemas_supported_not_gpu_verified")

    def test_duplicate_probe_is_rejected_without_registering_another_hook(self):
        sdk, first = self.probe()
        second = capture.Probe(sdk, sdk.weak)
        with self.assertRaises(capture.Unsupported):
            second.install()
        self.assertIs(sdk.callback.__self__, first)
        self.assertEqual(sdk.events, [])

    def test_actual_adapter_calls_factory_and_native_setter_only_on_owned_capture(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertIsNone(probe.session.status()["fault"])
        self.assertEqual(sdk.component.FieldOfView, 25.7)
        self.assertEqual(sdk.component.TextureTarget.SizeX, 512)
        self.assertEqual(sdk.component.FrameRate, 30.)
        self.assertFalse(sdk.component.bUpdateMatrices)
        self.assertEqual(sdk.events.count("SetFrameRate"), 1)
        self.assertIn("SetView", sdk.events)
        self.assertNotIn("SetTransform", sdk.events)
        self.assertTrue(sdk.component.bAttached)
        self.assertEqual(sdk.pc.CachedFOVAngle, 100.)
        self.assertEqual(sdk.weapon.ZoomState, 0)
        self.assertLess(sdk.events.index("DetachComponent"), sdk.events.index("CreateTexture"))
        self.assertLess(sdk.events.index("SetCaptureParameters"), sdk.events.index("AttachComponent"))
        self.tick(sdk, probe)
        self.assertEqual(len(sdk.notices), 1, "status logging must not run every frame")

    def test_stop_detaches_clears_target_and_destroys_owned_actor(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        probe.request_stop()
        self.tick(sdk, probe)
        self.assertFalse(sdk.component.bAttached)
        self.assertIsNone(sdk.component.TextureTarget)
        self.assertEqual(sdk.events.count("Destroy"), 1)
        self.assertFalse(probe.session.status()["has_owned_actor"])

    def test_missing_factory_fails_before_spawn(self):
        sdk, probe = self.probe()
        del sdk.classes["Engine.TextureRenderTarget2D"].fields["Create"]
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])
        self.assertIsNotNone(probe.session.status()["fault"])

    def test_missing_component_native_entry_points_fail_before_spawn(self):
        for name in ("SetView", "SetFrameRate"):
            with self.subTest(name=name):
                sdk, probe = self.probe()
                del sdk.classes["Engine.SceneCapture2DComponent"].fields[name]
                probe.request_start(allow_engine_creation=True)
                self.tick(sdk, probe)
                self.assertEqual(sdk.events, [])
                self.assertIsNotNone(probe.status()["fault"])

    def test_ignored_native_rate_request_retires_partial_capture(self):
        sdk, probe = self.probe()
        spawn = sdk.pc.Spawn

        def ignored_rate(**kwargs):
            actor = spawn(**kwargs)
            actor.SceneCapture.FrameRate = 5.
            actor.SceneCapture.SetFrameRate = lambda **args: None
            return actor

        sdk.pc.Spawn = ignored_rate
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertTrue(sdk.actor.dead)
        self.assertNotIn("SetView", sdk.events)
        self.assertIsNotNone(probe.status()["fault"])

    def test_native_view_failure_retires_owned_capture_without_moving_actor(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)

        def fail_view(**kwargs):
            raise RuntimeError("native view rejected")

        sdk.component.SetView = fail_view
        self.tick(sdk, probe)
        self.assertTrue(sdk.actor.dead)
        self.assertNotIn("SetTransform", sdk.events)
        self.assertIsNotNone(probe.status()["fault"])

    def test_changed_automatic_matrix_policy_stops_without_moving_an_actor(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        sdk.component.bUpdateMatrices = True
        views = sdk.events.count("SetView")
        self.tick(sdk, probe)
        self.assertTrue(sdk.actor.dead)
        self.assertEqual(sdk.events.count("SetView"), views)
        self.assertNotIn("SetTransform", sdk.events)

    def test_parameter_update_must_preserve_custom_matrix_policy(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        original = sdk.component.SetCaptureParameters

        def wrong_policy(**kwargs):
            original(**kwargs)
            sdk.component.bUpdateMatrices = True

        sdk.component.SetCaptureParameters = wrong_policy
        sdk.weapon.ZoomedEndFOV = 20.
        self.tick(sdk, probe)
        self.assertTrue(sdk.actor.dead)
        self.assertIn("independent-view policy", probe.status()["fault"])

    def test_shared_template_target_fails_before_spawn(self):
        sdk, probe = self.probe()
        sdk.classes["Engine.SceneCapture2DActor"].ClassDefaultObject.SceneCapture.TextureTarget = object()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])

    def test_non_disposable_template_is_rejected_before_spawn(self):
        sdk, probe = self.probe()
        sdk.classes["Engine.SceneCapture2DActor"].ClassDefaultObject.bNoDelete = True
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])

    def test_factory_returning_an_existing_target_is_not_bound(self):
        sdk, probe = self.probe()
        old = Obj(sdk.classes["Engine.TextureRenderTarget2D"], "ExistingTexture")
        old.SizeX = old.SizeY = 512
        sdk.targets.append(old)
        sdk.classes["Engine.TextureRenderTarget2D"].ClassDefaultObject.Create = lambda **kwargs: old
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertNotIn("SetCaptureParameters", sdk.events)
        self.assertIsNone(sdk.component.TextureTarget)
        self.assertTrue(sdk.actor.dead)

    def test_weak_reference_failure_after_spawn_does_not_lose_the_allocation(self):
        sdk, probe = self.probe()
        original = probe.port.weak

        def fail_actor(obj):
            if obj.Class.Name == "SceneCapture2DActor":
                raise RuntimeError("weak reference failed")
            return original(obj)

        probe.port.weak = fail_actor
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertTrue(probe.session.status()["quarantined"])
        self.assertTrue(probe.session.status()["has_owned_actor"])
        self.assertEqual(sdk.events.count("Spawn"), 1)
        self.assertNotIn("Destroy", sdk.events)

    def test_unknown_required_argument_fails_before_spawn(self):
        sdk, probe = self.probe()
        function = sdk.classes["Engine.TextureRenderTarget2D"].fields["Create"]
        function.fields["Extra"] = prop("Extra", "IntProperty", 4, function.ParamsSize, capture.PARM)
        function.ParamsSize += 4
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])

    def test_wrong_output_layout_fails_before_spawn(self):
        sdk, probe = self.probe()
        sdk.weapon.Class.fields["GetZoomSocket"].fields["SocketLocation"].Struct.Name = "Rotator"
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, [])

    def test_critical_schema_mismatches_all_fail_before_spawn(self):
        for mismatch in ("rpc", "not_static", "bounds", "unknown_output", "bool_size"):
            with self.subTest(mismatch=mismatch):
                sdk, probe = self.probe()
                factory = sdk.classes["Engine.TextureRenderTarget2D"].fields["Create"]
                if mismatch == "rpc":
                    sdk.weapon.Class.fields["GetZoomSocket"].FunctionFlags |= capture.NET
                elif mismatch == "not_static":
                    factory.FunctionFlags &= ~capture.STATIC
                elif mismatch == "bounds":
                    factory.fields["InSizeX"].Offset_Internal = factory.ParamsSize + 1
                elif mismatch == "unknown_output":
                    factory.fields["ExtraOut"] = prop("ExtraOut", "IntProperty", 4, factory.ParamsSize,
                                                       capture.PARM | capture.OUT)
                    factory.ParamsSize += 4
                else:
                    sdk.classes["Engine.SceneCapture2DActor"].fields["bNoDelete"].ElementSize = 8
                probe.request_start(allow_engine_creation=True)
                self.tick(sdk, probe)
                self.assertEqual(sdk.events, [])
                self.assertIsNotNone(probe.status()["fault"])

    def test_native_pose_getter_cannot_spawn_for_a_changed_weapon(self):
        sdk, probe = self.probe()
        original = sdk.weapon.GetZoomSocket

        def change_weapon(**kwargs):
            result = original(**kwargs)
            sdk.pc.Pawn.Weapon = None
            return result

        sdk.weapon.GetZoomSocket = change_weapon
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events, ["GetZoomSocket"])
        self.assertFalse(probe.status()["has_owned_actor"])

    def test_wrong_size_partial_creation_is_retired(self):
        sdk, probe = self.probe()
        sdk.bad_target_size = True
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertIn("Destroy", sdk.events)
        self.assertFalse(probe.session.status()["has_owned_actor"])
        self.assertIsNotNone(probe.session.status()["fault"])

    def test_destroy_refusal_does_not_change_native_flags_or_allocate_again(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        sdk.destroy_ok = False
        probe.request_stop()
        self.tick(sdk, probe)
        self.assertTrue(probe.session.status()["quarantined"])
        self.assertFalse(sdk.component.bAttached)
        self.assertIsNone(sdk.component.TextureTarget)
        with self.assertRaises(capture.Unsupported):
            probe.request_start(allow_engine_creation=True)
        self.assertEqual(sdk.events.count("Spawn"), 1)
        self.assertEqual(sdk.events.count("Destroy"), 1)

    def test_changed_actor_cookie_is_not_destroyed(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        sdk.actor.Tag = "another_mod"
        probe.request_stop()
        self.tick(sdk, probe)
        self.assertNotIn("Destroy", sdk.events)
        self.assertTrue(probe.session.status()["quarantined"])

    def test_foreign_target_is_not_cleared(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        foreign = Obj(sdk.classes["Engine.TextureRenderTarget2D"], "ForeignTexture")
        sdk.component.TextureTarget = foreign
        probe.request_stop()
        self.tick(sdk, probe)
        self.assertIs(sdk.component.TextureTarget, foreign)
        self.assertTrue(probe.session.status()["quarantined"])

    def test_remote_controller_tick_does_not_retire_local_capture(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        remote = Obj(sdk.pc.Class, "RemotePC")
        remote.Player = None
        before = sdk.events[:]
        self.tick(sdk, probe, remote)
        self.assertEqual(sdk.events, before)
        self.assertTrue(probe.session.status()["has_owned_actor"])

    def test_nested_native_tick_is_ignored(self):
        sdk, probe = self.probe()
        sdk.after_spawn = lambda: self.tick(sdk, probe)
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        self.assertEqual(sdk.events.count("Spawn"), 1)
        self.assertFalse(sdk.errors)

    def test_wrong_thread_never_mutates_engine(self):
        sdk, probe = self.probe()
        probe.request_preflight()
        self.tick(sdk, probe)  # Bind the genuine callback thread.
        probe.request_start(allow_engine_creation=True)
        thread = threading.Thread(target=lambda: self.tick(sdk, probe))
        thread.start()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(sdk.events, [])
        self.assertTrue(sdk.errors)

    def test_uninstall_keeps_cleanup_hook_until_next_native_tick(self):
        sdk, probe = self.probe()
        probe.request_start(allow_engine_creation=True)
        self.tick(sdk, probe)
        probe.request_uninstall()
        self.assertFalse(sdk.removed)
        self.tick(sdk, probe)
        self.assertTrue(sdk.removed)
        self.assertFalse(probe.installed)
        self.assertEqual(sdk.events.count("Destroy"), 1)
        with self.assertRaises(capture.Unsupported):
            probe.install()


if __name__ == "__main__":
    unittest.main()
