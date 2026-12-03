"""Opt-in SceneCapture2D diagnostic, NOT imported/installed by the VR mod.

Import is inert and does not import UnrealSDK. Install a hook explicitly, then
request_start(allow_engine_creation=True) explicitly to permit a capture test.
Only the verified PlayerTick callback may create/move/detach/destroy our actor.
No scope image is submitted to VR and no principal camera/HUD is modified.
"""

from contextlib import contextmanager
from dataclasses import dataclass
import importlib
import math
import threading
import uuid


PARM, OUT, RETURN, OPTIONAL = 0x80, 0x100, 0x400, 0x10
NATIVE, STATIC, NET = 0x400, 0x2000, 0x40
HOOK = "WillowGame.WillowPlayerController:PlayerTick"
HOOK_ID = "BL1VRScopeCaptureProbe_v1"
SUPPORTED_TYPE = "gd_weap_sniper_rifle_semiauto.A_Weapon.WeaponType_sniper_rifle_semiauto"
SUPPORTED_SIGHT = "gd_weap_sniper_rifle.Sight.sight1"


class Unsupported(RuntimeError):
    pass


class PartialCreation(RuntimeError):
    def __init__(self, message, handle):
        super().__init__(message)
        self.handle = handle


def address(obj):
    if obj is None:
        return 0
    result = int(obj._get_address())
    if result < 0x10000:
        raise Unsupported("Invalid UObject address; no Python-id fallback")
    return result


def field_kind(prop):
    return str(prop.Class.Name)


def property_schema(owner, name, kind, size, structure=None):
    prop = owner._find_prop(name)
    if (str(prop.Name) != name or field_kind(prop) != kind or
            int(prop.ElementSize) != size or int(prop.ArrayDim) != 1):
        raise Unsupported(f"Unsupported property layout: {name}")
    if structure is not None and str(prop.Struct.Name) != structure:
        raise Unsupported(f"Wrong struct type: {name}")
    return prop


def function_schema(owner, name, supplied, *, outputs=(), static=False, native=False):
    function = owner._find(name)
    if str(function.Class.Name) != "Function" or str(function.Name) != name:
        raise Unsupported(f"Not a UFunction: {name}")
    flags = int(function.FunctionFlags)
    if flags & NET or (static and not flags & STATIC) or (native and not flags & NATIVE):
        raise Unsupported(f"Wrong function flags: {name}")
    params = [p for p in function._properties() if int(p.PropertyFlags) & PARM]
    param_size = int(function.ParamsSize)
    if not 0 <= param_size <= 4096:
        raise Unsupported(f"Invalid parameter block: {name}")
    seen = {}
    for prop in params:
        key, offset, size = str(prop.Name), int(prop.Offset_Internal), int(prop.ElementSize)
        if key in seen or int(prop.ArrayDim) != 1 or offset < 0 or size <= 0 or offset + size > param_size:
            raise Unsupported(f"Invalid/duplicate parameter: {name}.{key}")
        seen[key] = prop
        pflags = int(prop.PropertyFlags)
        if pflags & (RETURN | OUT) and key not in dict(outputs):
            raise Unsupported(f"Unknown output parameter: {name}.{key}")
        if not pflags & (RETURN | OUT) and key not in supplied and not pflags & OPTIONAL:
            raise Unsupported(f"Unknown required input: {name}.{key}")
    for key, (kind, size, structure) in {**supplied, **dict(outputs)}.items():
        prop = seen.get(key)
        allowed = kind if isinstance(kind, tuple) else (kind,)
        if prop is None or field_kind(prop) not in allowed or int(prop.ElementSize) != size:
            raise Unsupported(f"Unsupported parameter: {name}.{key}")
        if structure and str(prop.Struct.Name) != structure:
            raise Unsupported(f"Wrong parameter struct: {name}.{key}")
        pflags = int(prop.PropertyFlags)
        if key in supplied and pflags & (RETURN | OUT):
            raise Unsupported(f"Expected input parameter: {name}.{key}")
        if key in dict(outputs) and not pflags & (RETURN | OUT):
            raise Unsupported(f"Expected output parameter: {name}.{key}")
    return function


@dataclass(frozen=True)
class Spec:
    width: int = 512
    height: int = 512
    near: float = 1.0  # UE3 world units, not tracking metres.
    far: float = 100000.0
    fps: float = 30.0

    def validate(self):
        if (type(self.width) is not int or type(self.height) is not int or
                self.width not in (256, 512, 1024) or self.height != self.width or
                not all(math.isfinite(x) for x in (self.near, self.far, self.fps)) or
                not 1 <= self.near < self.far <= 1000000 or not 1 <= self.fps <= 60):
            raise Unsupported("Unsupported bounded capture specification")


@dataclass(frozen=True)
class Context:
    identity: tuple
    fov: float
    pc: object
    weapon: object


@dataclass
class Handle:
    cookie: str
    pc_ref: object
    actor_ref: object = None
    component_ref: object = None
    target_ref: object = None
    actor_address: int = 0
    component_address: int = 0
    target_address: int = 0


class CaptureSession:
    """Lifecycle policy; fake ports test failures without loading UnrealSDK."""

    def __init__(self, port, spec=Spec()):
        spec.validate()
        self.port, self.spec = port, spec
        self.handle, self.identity = None, None
        self.desired = False
        self.fault = None
        self.quarantined = False
        self.update_requests = 0
        self.last_requested_fov = None
        self.readiness = "not_requested"
        self._preflight_requested = False
        self._cleanup_requested = False
        self._lock = threading.RLock()
        self._inside = False

    def request_start(self, *, allow_engine_creation=False):
        if allow_engine_creation is not True:
            raise Unsupported("Explicit engine-creation consent is required")
        with self._lock:
            if self.quarantined:
                raise Unsupported("Prior actor cleanup is unresolved; no new allocation")
            self.fault = None
            self.desired = True

    def request_stop(self):
        with self._lock:
            self.desired = False
            self._cleanup_requested = True

    def request_preflight(self):
        with self._lock:
            if self.quarantined:
                raise Unsupported("Cleanup is unresolved")
            self._preflight_requested = True
            self.readiness = "queued"

    def status(self):
        with self._lock:
            resources = self.handle is not None
            return {"desired": self.desired,
                    "has_owned_actor": resources and getattr(self.port, "owns_actor", True),
                    "has_owned_resources": resources,
                    "quarantined": self.quarantined, "fault": self.fault,
                    "readiness": self.readiness,
                    "update_requests_not_verified_frames": self.update_requests,
                    "last_requested_scope_fov": self.last_requested_fov,
                    "capture_size": (self.spec.width, self.spec.height), "fps_limit": self.spec.fps,
                    "vr_submission_enabled": False, "gpu_pixels_verified": False}

    def _release(self):
        self._cleanup_requested = False
        if self.handle is None:
            self.identity = None
            return
        try:
            retired = self.port.release(self.handle)
        except Exception:
            self.quarantined = True
            raise
        if not retired:
            self.quarantined = True
            raise Unsupported("Owned capture could not be fully retired; allocations blocked")
        self.handle, self.identity = None, None
        self.quarantined = False

    def tick(self, pc):
        if not self.port.in_tick:
            raise Unsupported("Engine work is allowed only inside PlayerTick POST")
        with self._lock:
            if self._inside or (self.quarantined and not self._cleanup_requested):
                return
            self._inside = True
            try:
                if self.quarantined:
                    self._release()  # One explicitly requested retirement retry.
                    return
                if self._preflight_requested:
                    self._preflight_requested = False
                    context = self.port.inspect(pc)
                    if context is None:
                        self.readiness = "no_supported_local_weapon"
                    else:
                        try:
                            self.port.preflight(context)
                            self.readiness = "schemas_supported_not_gpu_verified"
                        except Exception as error:
                            self.readiness = f"unsupported: {error}"
                            self.desired = False
                if not self.desired:
                    self._release()
                    return
                context = self.port.inspect(pc)
                if context is None:
                    self._release()
                    return
                if self.handle and self.identity != context.identity:
                    self._release()
                if self.handle is None:
                    self.port.preflight(context)
                    self.handle = self.port.create(context, self.spec)
                    self.identity = context.identity
                if not self.desired:  # A nested SDK callback may have requested stop.
                    self._release()
                    return
                self.port.update(context, self.handle)
                self.last_requested_fov = context.fov
                self.update_requests += 1
            except PartialCreation as error:
                self.handle = error.handle
                self.desired, self.fault = False, str(error)
                try:
                    self._release()
                except Exception as cleanup_error:
                    self.quarantined = True
                    self.fault += f"; cleanup: {cleanup_error}"
            except Exception as error:
                self.desired, self.fault = False, str(error)
                if not self.quarantined:
                    try:
                        self._release()
                    except Exception as cleanup_error:
                        self.quarantined = True
                        self.fault += f"; cleanup: {cleanup_error}"
            finally:
                self._inside = False


class SdkPort:
    def __init__(self, sdk, weak_pointer):
        self.sdk, self.weak = sdk, weak_pointer
        self.in_tick = False
        self.thread = None

    @contextmanager
    def player_tick(self, bound_function):
        path = bound_function.func._path_name()
        if path not in {"WillowGame.WillowPlayerController.PlayerTick", HOOK,
                        "Engine.PlayerController.PlayerTick", "Engine.PlayerController:PlayerTick"}:
            raise Unsupported("Unexpected callback identity")
        current = threading.get_ident()
        if self.thread is None:
            self.thread = current
        if current != self.thread or self.in_tick:
            raise Unsupported("Wrong-thread or recursive capture callback")
        self.in_tick = True
        try:
            yield
        finally:
            self.in_tick = False

    def _guard(self):
        if not self.in_tick or threading.get_ident() != self.thread:
            raise Unsupported("No engine calls outside the selected game-thread hook")

    def _is(self, obj, class_path):
        return obj is not None and obj.Class._inherits(self.sdk.find_class(class_path))

    def inspect(self, pc):
        self._guard()
        if not self.is_local_controller(pc):
            return None
        pawn = pc.Pawn
        if not self._is(pawn, "WillowGame.WillowPlayerPawn") or address(pawn.Controller) != address(pc):
            return None
        weapon = pawn.Weapon
        if not self._is(weapon, "WillowGame.WillowWeapon") or address(weapon.Owner) != address(pawn):
            return None
        definition = weapon.DefinitionData
        kind, sight = definition.WeaponTypeDefinition, definition.SightPartDefinition
        if (kind is None or sight is None or kind._path_name() != SUPPORTED_TYPE or
                sight._path_name() != SUPPORTED_SIGHT or
                str(sight.GestaltModeSkeletalMeshName).casefold() != "sight2"):
            return None
        fov = float(weapon.ZoomedEndFOV)
        if not math.isfinite(fov) or not 5 <= fov <= 90:
            raise Unsupported("Invalid equipped-weapon capture FOV")
        return Context((address(pc), address(pawn), address(weapon), address(kind), address(sight)), fov, pc, weapon)

    def is_local_controller(self, pc):
        self._guard()
        return (pc is not None and not str(pc.Name).startswith("Default__") and
                self._is(pc, "WillowGame.WillowPlayerController") and
                self._is(pc.Player, "Engine.LocalPlayer"))

    def preflight(self, context):
        self._guard()
        actor = self.sdk.find_class("Engine.SceneCapture2DActor")
        capture = self.sdk.find_class("Engine.SceneCapture2DComponent")
        target = self.sdk.find_class("Engine.TextureRenderTarget2D")
        property_schema(actor, "SceneCapture", "ComponentProperty", 8)
        for name in ("bNoDelete", "bStatic"):
            property_schema(actor, name, "BoolProperty", 4)
            if bool(getattr(actor.ClassDefaultObject, name)):
                raise Unsupported(f"Capture actor template forbids a disposable runtime probe: {name}")
        template = actor.ClassDefaultObject.SceneCapture
        if not self._is(template, "Engine.SceneCapture2DComponent") or template.TextureTarget is not None:
            raise Unsupported("Capture template has an unknown/shared texture target")
        for name, kind, size in (("TextureTarget", "ObjectProperty", 8), ("FieldOfView", "FloatProperty", 4),
                                 ("NearPlane", "FloatProperty", 4), ("FarPlane", "FloatProperty", 4),
                                 ("FrameRate", "FloatProperty", 4), ("bAttached", "BoolProperty", 4),
                                 ("bUpdateMatrices", "BoolProperty", 4)):
            property_schema(capture, name, kind, size)
        for name in ("SizeX", "SizeY"):
            property_schema(target, name, "IntProperty", 4)
        function_schema(context.weapon.Class, "GetZoomSocket", {}, outputs=(
            ("SocketLocation", ("StructProperty", 12, "Vector")),
            ("SocketRotation", ("StructProperty", 12, "Rotator"))), native=True)
        function_schema(capture, "SetCaptureParameters", {
            "NewTextureTarget": ("ObjectProperty", 8, None), "NewFOV": ("FloatProperty", 4, None),
            "NewNearPlane": ("FloatProperty", 4, None), "NewFarPlane": ("FloatProperty", 4, None)}, native=True)
        function_schema(capture, "SetView", {
            "NewLocation": ("StructProperty", 12, "Vector"),
            "NewRotation": ("StructProperty", 12, "Rotator")}, native=True)
        function_schema(capture, "SetFrameRate", {
            "NewFrameRate": ("FloatProperty", 4, None)}, native=True)
        # These APIs were NOT captured in the initial read. Require actual
        # runtime schemas; never guess alternate signatures or constructor RVAs.
        function_schema(context.pc.Class, "Spawn", {
            "SpawnClass": ("ClassProperty", 8, None), "SpawnOwner": ("ObjectProperty", 8, None),
            "SpawnTag": ("NameProperty", 8, None), "SpawnLocation": ("StructProperty", 12, "Vector"),
            "SpawnRotation": ("StructProperty", 12, "Rotator")}, outputs=(
                ("ReturnValue", ("ObjectProperty", 8, None)),))
        function_schema(target, "Create", {
            "InSizeX": ("IntProperty", 4, None), "InSizeY": ("IntProperty", 4, None),
            "InFormat": ("ByteProperty", 1, None)}, outputs=(
                ("ReturnValue", ("ObjectProperty", 8, None)),), static=True, native=True)
        component_kinds = ("ObjectProperty", "ComponentProperty")
        function_schema(actor, "AttachComponent", {"NewComponent": (component_kinds, 8, None)})
        function_schema(actor, "DetachComponent", {"ExComponent": (component_kinds, 8, None)})
        bool_return = (("ReturnValue", ("BoolProperty", 4, None)),)
        function_schema(actor, "Destroy", {}, outputs=bool_return)
        self._format()
        if address(self.weak(context.pc)()) != address(context.pc):
            raise Unsupported("SDK weak-pointer support is unavailable")

    def _format(self):
        target = self.sdk.find_class("Engine.TextureRenderTarget2D")
        enum = target._find("Create")._find_prop("InFormat").Enum
        if enum is None or str(enum.Name) != "EPixelFormat":
            raise Unsupported("Texture factory does not expose a verified pixel-format enum")
        return self.sdk.find_enum(enum._path_name()).PF_A8R8G8B8

    def _require_identity(self, context):
        current = self.inspect(context.pc)
        if current is None or current.identity != context.identity:
            raise Unsupported("Equipped identity changed during capture work")

    def _pose(self, context):
        # UE3 out parameters are still required SDK call arguments. Supply
        # separate, fully initialized structs; use the returned out values,
        # not an assumption that these arguments are mutated in place.
        location_out = self.sdk.make_struct("Core.Object.Vector", X=0., Y=0., Z=0.)
        rotation_out = self.sdk.make_struct("Core.Object.Rotator", Pitch=0, Yaw=0, Roll=0)
        result = context.weapon.GetZoomSocket(SocketLocation=location_out, SocketRotation=rotation_out)
        if not isinstance(result, tuple) or len(result) != 3 or result[0] not in (None, Ellipsis):
            raise Unsupported("Unexpected GetZoomSocket output convention")
        position, rotation = result[1:]
        xyz = tuple(float(getattr(position, name)) for name in ("X", "Y", "Z"))
        angles = tuple(int(getattr(rotation, name)) for name in ("Pitch", "Yaw", "Roll"))
        if not all(math.isfinite(value) and abs(value) < 10000000 for value in xyz):
            raise Unsupported("Invalid native scope reference position")
        if any(value < -2147483648 or value > 2147483647 for value in angles):
            raise Unsupported("Invalid native scope reference rotation")
        return (self.sdk.make_struct("Core.Object.Vector", X=xyz[0], Y=xyz[1], Z=xyz[2]),
                self.sdk.make_struct("Core.Object.Rotator", Pitch=angles[0], Yaw=angles[1], Roll=angles[2]))

    def _owned(self, handle):
        if handle.actor_address and handle.actor_ref is None:
            raise Unsupported("Actor allocation has no validated weak reference")
        actor = handle.actor_ref() if handle.actor_ref else None
        if actor is None:
            return None, None, None
        pc = handle.pc_ref()
        if (address(actor) != handle.actor_address or str(actor.Tag) != handle.cookie or
                not self._is(actor, "Engine.SceneCapture2DActor") or pc is None or
                address(actor.Owner) != address(pc)):
            raise Unsupported("Capture actor provenance changed; refusing mutations")
        if handle.component_address and handle.component_ref is None:
            raise Unsupported("Component allocation has no validated weak reference")
        component = handle.component_ref() if handle.component_ref else None
        if component is not None and (address(component) != handle.component_address or
                address(actor.SceneCapture) != address(component) or address(component.Owner) != address(actor)):
            raise Unsupported("Capture component provenance changed")
        if handle.target_address and handle.target_ref is None:
            raise Unsupported("Texture allocation has no validated weak reference")
        target = handle.target_ref() if handle.target_ref else None
        if target is not None and address(target) != handle.target_address:
            raise Unsupported("Capture texture provenance changed")
        return actor, component, target

    def create(self, context, spec):
        self._guard()
        spec.validate()
        handle = Handle("BL1VRScopeProbe_" + uuid.uuid4().hex, self.weak(context.pc))
        try:
            self._require_identity(context)
            position, rotation = self._pose(context)
            self._require_identity(context)
            actor = context.pc.Spawn(SpawnClass=self.sdk.find_class("Engine.SceneCapture2DActor"),
                                     SpawnOwner=context.pc, SpawnTag=handle.cookie,
                                     SpawnLocation=position, SpawnRotation=rotation)
            if actor is None:
                raise Unsupported("SceneCapture2DActor spawn returned no actor")
            handle.actor_address = address(actor)
            handle.actor_ref = self.weak(actor)
            if address(handle.actor_ref()) != handle.actor_address:
                raise Unsupported("Spawned actor is already invalid")
            if (str(actor.Tag) != handle.cookie or address(actor.Owner) != address(context.pc) or
                    not self._is(actor, "Engine.SceneCapture2DActor")):
                raise Unsupported("Spawn returned an unowned actor")
            component = actor.SceneCapture
            if not self._is(component, "Engine.SceneCapture2DComponent") or address(component.Owner) != address(actor):
                raise Unsupported("Spawned actor has no owned capture component")
            handle.component_address = address(component)
            handle.component_ref = self.weak(component)
            if address(handle.component_ref()) != handle.component_address:
                raise Unsupported("Spawned capture component is already invalid")
            if component.bAttached:
                actor.DetachComponent(ExComponent=component)
            if component.bAttached:
                raise Unsupported("Capture component failed to detach before configuration")
            target_class = self.sdk.find_class("Engine.TextureRenderTarget2D")
            existing_targets = {address(obj) for obj in self.sdk.find_all("Engine.TextureRenderTarget2D", exact=False)}
            target = target_class.ClassDefaultObject.Create(
                InSizeX=spec.width, InSizeY=spec.height,
                InFormat=self._format())
            if not self._is(target, "Engine.TextureRenderTarget2D"):
                raise Unsupported("Texture factory returned no valid target")
            if address(target) in existing_targets:
                raise Unsupported("Texture factory returned a pre-existing/shared target")
            handle.target_address = address(target)
            handle.target_ref = self.weak(target)
            if address(handle.target_ref()) != handle.target_address:
                raise Unsupported("New capture target is already invalid")
            if int(target.SizeX) != spec.width or int(target.SizeY) != spec.height:
                raise Unsupported("Texture factory returned unexpected dimensions")
            # Only our newly owned capture is changed. Retained native code
            # shows the attachment transform overwrites ViewMatrix while this
            # flag is true; SetView itself does not clear it. Use SDK bool
            # marshalling, never a raw native mask/flag write.
            component.bUpdateMatrices = False
            component.SetFrameRate(NewFrameRate=spec.fps)
            component.SetCaptureParameters(NewTextureTarget=target, NewFOV=context.fov,
                                           NewNearPlane=spec.near, NewFarPlane=spec.far)
            if (address(component.TextureTarget) != address(target) or
                    abs(float(component.FieldOfView)-context.fov) > .001 or
                    abs(float(component.FrameRate)-spec.fps) > .001 or component.bUpdateMatrices):
                raise Unsupported("Capture parameters did not bind the owned target/FOV")
            component.SetView(NewLocation=position, NewRotation=rotation)
            self._require_identity(context)
            self._owned(handle)
            if not component.bAttached:
                actor.AttachComponent(NewComponent=component)
            if not component.bAttached:
                raise Unsupported("Configured capture did not attach")
            if component.bUpdateMatrices:
                raise Unsupported("Attachment restored automatic capture matrices")
            return handle
        except Exception as error:
            raise PartialCreation(str(error), handle) from error

    def update(self, context, handle):
        self._guard()
        current = self.inspect(context.pc)
        if current is None or current.identity != context.identity:
            raise Unsupported("Equipped identity changed before capture update")
        actor, component, target = self._owned(handle)
        if actor is None or component is None or target is None or address(component.TextureTarget) != address(target):
            raise Unsupported("Owned capture target was lost/replaced")
        if component.bUpdateMatrices:
            raise Unsupported("Automatic owner transform would replace the requested scope view")
        if abs(float(component.FieldOfView)-context.fov) > .001:
            component.SetCaptureParameters(NewTextureTarget=target, NewFOV=context.fov,
                                           NewNearPlane=float(component.NearPlane), NewFarPlane=float(component.FarPlane))
            if component.bUpdateMatrices:
                raise Unsupported("Capture parameters did not preserve the independent-view policy")
        position, rotation = self._pose(context)
        self._require_identity(context)
        self._owned(handle)
        # Only the owned capture receives the diagnostic view. SetView's native
        # owner/transform/update behavior still needs a separately approved live
        # verification; a successful reflected call is not a rendered frame.
        component.SetView(NewLocation=position, NewRotation=rotation)

    def release(self, handle):
        self._guard()
        actor, component, target = self._owned(handle)
        if actor is None:
            return True  # Engine already removed our actor (e.g. world teardown).
        if component is not None:
            if component.bAttached:
                actor.DetachComponent(ExComponent=component)
            if component.bAttached:
                return False
            if component.TextureTarget is not None:
                if target is None or address(component.TextureTarget) != handle.target_address:
                    raise Unsupported("Unknown texture substituted; refusing to clear it")
                component.TextureTarget = None
        # Do not clear bNoDelete, alter native ObjectFlags, free native memory or
        # mutate another actor if Destroy refuses. Quarantine instead of leaking
        # an unbounded chain of captures on repeated start requests.
        return actor.Destroy() is True


class Probe:
    """Explicit bridge; no hook registration or engine calls at module import."""

    def __init__(self, sdk, weak_pointer, spec=Spec()):
        self.sdk = sdk
        self.port = SdkPort(sdk, weak_pointer)
        self.session = CaptureSession(self.port, spec)
        self.identifier = HOOK_ID
        self.installed = False
        self._uninstall_requested = False
        self._remove_attempted = False
        self._last_notice = None

    def install(self):
        if self.installed:
            return
        if self._uninstall_requested:
            raise Unsupported("A retired probe cannot be reinstalled; use a new instance")
        if self.sdk.hooks.has_hook(HOOK, self.sdk.hooks.Type.POST, self.identifier):
            raise Unsupported("A capture probe is already registered; retire that instance first")
        self.installed = bool(self.sdk.hooks.add_hook(HOOK, self.sdk.hooks.Type.POST,
                                                       self.identifier, self._callback))
        if not self.installed:
            raise Unsupported("Could not register the opt-in diagnostic hook")

    def request_start(self, *, allow_engine_creation=False):
        if not self.installed or self._uninstall_requested:
            raise Unsupported("Probe is not installed or is stopping")
        self.session.request_start(allow_engine_creation=allow_engine_creation)

    def request_stop(self):
        self.session.request_stop()

    def request_preflight(self):
        if not self.installed or self._uninstall_requested:
            raise Unsupported("Probe is not installed or is stopping")
        self.session.request_preflight()

    def status(self):
        return {**self.session.status(), "hook_installed": self.installed,
                "uninstall_requested": self._uninstall_requested}

    def request_uninstall(self):
        self._uninstall_requested = True
        self._remove_attempted = False
        self.session.request_stop()
        # Never remove the cleanup callback before its next safe native tick.

    def _callback(self, pc, args, result, function):
        if self.port.in_tick:
            return None  # Never re-enter engine work from a nested native call.
        try:
            with self.port.player_tick(function):
                if not self.port.is_local_controller(pc):
                    return None
                self.session.tick(pc)
                state = self.session.status()
                if self._uninstall_requested and not self._remove_attempted and not state["has_owned_resources"]:
                    self._remove_attempted = True
                    self.sdk.hooks.remove_hook(HOOK, self.sdk.hooks.Type.POST, self.identifier)
                    self.installed = bool(self.sdk.hooks.has_hook(HOOK, self.sdk.hooks.Type.POST, self.identifier))
                notice = (self.installed, self._uninstall_requested) + tuple(
                    state[key] for key in ("desired", "has_owned_resources", "quarantined", "fault", "readiness"))
                if notice != self._last_notice:
                    self.sdk.logging.info(f"[ScopeCaptureProbe] {self.status()}")
                    self._last_notice = notice
        except Exception as error:
            self.session.request_stop()
            self.sdk.logging.error(f"[ScopeCaptureProbe] callback rejected: {error}")
        return None  # Never block/replace PlayerTick or any principal view.


def make_probe(spec=Spec()):
    """Call manually inside the existing SDK, only after separate test approval."""
    sdk = importlib.import_module("unrealsdk")
    weak_pointer = importlib.import_module("unrealsdk.unreal").WeakPointer
    return Probe(sdk, weak_pointer, spec)
