"""Single-use component-only capture diagnostic; no VR image/lens is published.

No Spawn, Destroy, raw vtable call, ObjectFlags mutation, forced GC or principal
camera change. Stop delegates unregistration to Actor.DetachComponent; native GC
and render-resource retirement remain engine-owned, NOT verified by this probe.
"""

from dataclasses import dataclass
import importlib
import time
import uuid

if __package__:
    from . import sdk_capture_probe as shared
else:
    import sdk_capture_probe as shared


PREFIX = "BL1VRScopeComponentProbe_"
DEFAULT_SPEC = shared.Spec(width=256, height=256, fps=10.)
MAX_DURATION_SECONDS = 30.


@dataclass
class ComponentHandle:
    cookie: str
    owner_ref: object
    owner_address: int
    component_ref: object = None
    component_address: int = 0
    target_ref: object = None
    target_address: int = 0
    fov: float = 0.
    deadline: float = 0.
    next_resource_sample: float = 0.


def sample_resource_pointer(target):
    """Read eight reflected opaque-pointer bytes, never dereference/call them."""
    import ctypes as c
    from ctypes import wintypes as w
    prop = shared.property_schema(target.Class, "Resource", "StructProperty", 8, "Pointer")
    offset = int(prop.Offset_Internal)
    if not 0 <= offset <= 4096:
        raise shared.Unsupported("Unvalidated resource-field offset")
    api = c.WinDLL("kernel32", use_last_error=True)
    api.GetCurrentProcess.argtypes, api.GetCurrentProcess.restype = [], w.HANDLE
    api.ReadProcessMemory.argtypes = [w.HANDLE, c.c_void_p, c.c_void_p, c.c_size_t, c.POINTER(c.c_size_t)]
    api.ReadProcessMemory.restype = w.BOOL
    data, count = c.c_uint64(), c.c_size_t()
    if not api.ReadProcessMemory(api.GetCurrentProcess(), shared.address(target) + offset,
                                 c.byref(data), 8, c.byref(count)) or count.value != 8:
        raise shared.Unsupported("Resource pointer could not be sampled safely")
    return int(data.value)


class ComponentPort(shared.SdkPort):
    owns_actor = False

    def __init__(self, sdk, weak_pointer, clock=time.monotonic, resource_sampler=sample_resource_pointer):
        super().__init__(sdk, weak_pointer)
        self.clock, self.resource_sampler = clock, resource_sampler
        self.allocation_attempted = False
        self.retirement = "not_allocated"
        self.audit = {}
        self.pixel_bridge = None  # Constructed only by the separate explicit pixels action.

    def _owner(self, context):
        self._require_identity(context)
        owner = context.pc.Pawn
        if shared.address(owner) != context.identity[1]:
            raise shared.Unsupported("Original pawn owner changed")
        return owner

    def _instances(self, path):
        result = set()
        for index, obj in enumerate(self.sdk.find_all(path, exact=False)):
            if index >= 4096:
                raise shared.Unsupported("Component/target inventory exceeds diagnostic bound")
            if path == "Engine.SceneCapture2DComponent" and str(obj.Name).startswith(PREFIX):
                raise shared.Unsupported("An earlier diagnostic component still exists; no new allocation")
            result.add(shared.address(obj))
        return result

    def preflight(self, context):
        self._guard()
        owner = self._owner(context)
        capture = self.sdk.find_class("Engine.SceneCapture2DComponent")
        target = self.sdk.find_class("Engine.TextureRenderTarget2D")
        template = capture.ClassDefaultObject
        if (not self._is(template, "Engine.SceneCapture2DComponent") or template.TextureTarget is not None or
                template.Owner is not None or template.bAttached):
            raise shared.Unsupported("Capture component default is not an unattached, target-free template")
        for name, kind, size in (("TextureTarget", "ObjectProperty", 8), ("Owner", "ObjectProperty", 8),
                                 ("Outer", "ObjectProperty", 8), ("FieldOfView", "FloatProperty", 4),
                                 ("NearPlane", "FloatProperty", 4), ("FarPlane", "FloatProperty", 4),
                                 ("FrameRate", "FloatProperty", 4), ("bAttached", "BoolProperty", 4),
                                 ("bUpdateMatrices", "BoolProperty", 4)):
            shared.property_schema(capture, name, kind, size)
        for name in ("SizeX", "SizeY"):
            shared.property_schema(target, name, "IntProperty", 4)
        shared.function_schema(context.weapon.Class, "GetZoomSocket", {}, outputs=(
            ("SocketLocation", ("StructProperty", 12, "Vector")),
            ("SocketRotation", ("StructProperty", 12, "Rotator"))), native=True)
        shared.function_schema(capture, "SetView", {
            "NewLocation": ("StructProperty", 12, "Vector"), "NewRotation": ("StructProperty", 12, "Rotator")}, native=True)
        shared.function_schema(capture, "SetFrameRate", {"NewFrameRate": ("FloatProperty", 4, None)}, native=True)
        shared.function_schema(capture, "SetCaptureParameters", {
            "NewTextureTarget": ("ObjectProperty", 8, None), "NewFOV": ("FloatProperty", 4, None),
            "NewNearPlane": ("FloatProperty", 4, None), "NewFarPlane": ("FloatProperty", 4, None)}, native=True)
        shared.function_schema(target, "Create", {
            "InSizeX": ("IntProperty", 4, None), "InSizeY": ("IntProperty", 4, None),
            "InFormat": ("ByteProperty", 1, None)}, outputs=(("ReturnValue", ("ObjectProperty", 8, None)),),
            static=True, native=True)
        kinds = ("ObjectProperty", "ComponentProperty")
        shared.function_schema(owner.Class, "AttachComponent", {"NewComponent": (kinds, 8, None)}, native=True)
        shared.function_schema(owner.Class, "DetachComponent", {"ExComponent": (kinds, 8, None)}, native=True)
        self._format()
        self._instances("Engine.SceneCapture2DComponent")
        if shared.address(self.weak(owner)()) != shared.address(owner) or not callable(self.sdk.construct_object):
            raise shared.Unsupported("SDK construction/weak-reference support is unavailable")

    def _owned(self, handle):
        if handle.component_address and handle.component_ref is None:
            raise shared.Unsupported("Allocated component has no validated weak reference")
        component = handle.component_ref() if handle.component_ref else None
        owner = handle.owner_ref()
        target = handle.target_ref() if handle.target_ref else None
        if component is None:
            return owner, None, target
        if (shared.address(component) != handle.component_address or str(component.Name) != handle.cookie or
                not self._is(component, "Engine.SceneCapture2DComponent")):
            raise shared.Unsupported("Diagnostic component provenance changed")
        if owner is None:
            if component.bAttached or component.Owner is not None:
                raise shared.Unsupported("Original owner expired while the component remains attached")
        elif (shared.address(owner) != handle.owner_address or shared.address(component.Outer) != handle.owner_address or
              shared.address(component.Owner) not in (0, handle.owner_address)):
            raise shared.Unsupported("Component owner/Outer was replaced; refusing mutations")
        if handle.target_address and handle.target_ref is None:
            raise shared.Unsupported("Allocated texture has no validated weak reference")
        if target is not None and shared.address(target) != handle.target_address:
            raise shared.Unsupported("Diagnostic texture identity changed")
        if component.TextureTarget is not None and shared.address(component.TextureTarget) != handle.target_address:
            raise shared.Unsupported("A foreign capture target was substituted")
        return owner, component, target

    def create(self, context, spec):
        self._guard()
        spec.validate()
        if self.allocation_attempted:
            raise shared.Unsupported("Single-use diagnostic allocation budget exhausted")
        if spec.width != 256 or spec.height != 256 or spec.fps != 10.:
            raise shared.Unsupported("Diagnostic is fixed at 256x256 and requested 10 fps")
        owner = self._owner(context)
        position, rotation = self._pose(context)
        self._require_identity(context)
        previous_components = self._instances("Engine.SceneCapture2DComponent")
        previous_targets = self._instances("Engine.TextureRenderTarget2D")
        handle = ComponentHandle(PREFIX + uuid.uuid4().hex, self.weak(owner), shared.address(owner), fov=context.fov)
        try:
            self.allocation_attempted = True
            self.retirement = "allocation_attempted"
            cls = self.sdk.find_class("Engine.SceneCapture2DComponent")
            component = self.sdk.construct_object(cls=cls, outer=owner, name=handle.cookie,
                                                   flags=0, template_obj=cls.ClassDefaultObject)
            handle.component_address = shared.address(component)
            handle.component_ref = self.weak(component)
            if shared.address(handle.component_ref()) != handle.component_address or handle.component_address in previous_components:
                raise shared.Unsupported("Constructor returned a stale/shared component")
            self._owned(handle)
            if component.bAttached or component.Owner is not None or component.TextureTarget is not None:
                raise shared.Unsupported("New component unexpectedly has an owner/attachment/target")
            component.bUpdateMatrices = False
            target = self.sdk.find_class("Engine.TextureRenderTarget2D").ClassDefaultObject.Create(
                InSizeX=spec.width, InSizeY=spec.height, InFormat=self._format())
            if not self._is(target, "Engine.TextureRenderTarget2D") or shared.address(target) in previous_targets:
                raise shared.Unsupported("Texture factory returned a missing/shared target")
            handle.target_address = shared.address(target)
            handle.target_ref = self.weak(target)
            if shared.address(handle.target_ref()) != handle.target_address:
                raise shared.Unsupported("Created target is already invalid")
            # Retain the newly created texture in its actual reflected owning
            # property immediately. This does NOT replace factory initialization.
            component.TextureTarget = target
            if int(target.SizeX) != spec.width or int(target.SizeY) != spec.height:
                raise shared.Unsupported("Texture factory returned unexpected dimensions")
            component.SetFrameRate(NewFrameRate=spec.fps)
            component.SetCaptureParameters(NewTextureTarget=target, NewFOV=context.fov,
                                           NewNearPlane=spec.near, NewFarPlane=spec.far)
            if (component.bUpdateMatrices or abs(float(component.FieldOfView)-context.fov) > .001 or
                    abs(float(component.FrameRate)-spec.fps) > .001):
                raise shared.Unsupported("Native configuration did not preserve the diagnostic policy")
            component.SetView(NewLocation=position, NewRotation=rotation)
            self._require_identity(context)
            self._owned(handle)
            if shared.address(owner) != shared.address(self._owner(context)):
                raise shared.Unsupported("Pawn changed before attachment")
            owner.AttachComponent(NewComponent=component)
            if not component.bAttached or shared.address(component.Owner) != handle.owner_address or component.bUpdateMatrices:
                raise shared.Unsupported("Engine did not attach the owned independent-view component")
            handle.deadline = self.clock() + MAX_DURATION_SECONDS
            self.retirement = "attached_engine_reference_chain_not_gc_proof"
            self.audit = {"component_address": hex(handle.component_address), "component_name": handle.cookie,
                          "target_address": hex(handle.target_address), "target_name": str(target.Name),
                          "owner_address": hex(handle.owner_address), "requested_fov": context.fov,
                          "requested_fps": spec.fps, "duration_limit_seconds": MAX_DURATION_SECONDS}
            return handle
        except Exception as error:
            raise shared.PartialCreation(str(error), handle) from error

    def update(self, context, handle):
        self._guard()
        self._require_identity(context)
        owner, component, target = self._owned(handle)
        if owner is None or component is None or target is None or not component.bAttached or component.bUpdateMatrices:
            raise shared.Unsupported("Capture attachment, target or matrix policy was lost")
        if shared.address(component.TextureTarget) != handle.target_address:
            raise shared.Unsupported("Owned target was cleared")
        if abs(context.fov-handle.fov) > .001:
            raise shared.Unsupported("Trial FOV changed; no parameter setter is called on the attached pawn owner")
        position, rotation = self._pose(context)
        self._require_identity(context)
        self._owned(handle)
        component.SetView(NewLocation=position, NewRotation=rotation)
        now = self.clock()
        if now >= handle.next_resource_sample:
            handle.next_resource_sample = now + 1.
            try:
                value = self.resource_sampler(target)
                self.audit["opaque_resource_pointer_not_gpu_texture"] = hex(value)
                if self.pixel_bridge is not None:
                    self.pixel_bridge.tick(handle.target_address, value, self.audit)
            except Exception as error:
                self.audit["resource_sample_unavailable"] = str(error)

    def release(self, handle):
        self._guard()
        owner, component, target = self._owned(handle)
        if component is None:
            self.retirement = "engine_component_already_gone_gpu_retirement_unknown"
            return True
        if component.bAttached:
            if owner is None or shared.address(component.Owner) != handle.owner_address:
                return False
            owner.DetachComponent(ExComponent=component)
        if component.bAttached or component.Owner is not None:
            return False
        # Never free a texture/resource, clear ObjectFlags, force GC, Destroy the
        # pawn, or claim GPU completion. Leave the target on its native component;
        # engine GC/render teardown owns their eventual destruction.
        self.retirement = "engine_detach_requested_and_observed_gpu_retirement_unverified"
        return True


class ComponentSession(shared.CaptureSession):
    def request_start(self, *, allow_engine_creation=False):
        if self.port.allocation_attempted:
            raise shared.Unsupported("One allocation trial per probe/process; no automatic retry")
        super().request_start(allow_engine_creation=allow_engine_creation)

    def tick(self, pc):
        if (self.port.in_tick and self.desired and not self.quarantined and self.handle is not None and
                self.handle.deadline and self.port.clock() >= self.handle.deadline):
            self.request_stop()
        super().tick(pc)

    def status(self):
        return {**super().status(), "diagnostic_only_not_physical_scopes": True,
                "allocation_attempted": self.port.allocation_attempted,
                "retirement": self.port.retirement, "gpu_retirement_verified": False,
                "audit": dict(self.port.audit)}


class ComponentProbe(shared.Probe):
    def __init__(self, sdk, weak_pointer, clock=time.monotonic, resource_sampler=sample_resource_pointer):
        super().__init__(sdk, weak_pointer, DEFAULT_SPEC)
        self.port = ComponentPort(sdk, weak_pointer, clock, resource_sampler)
        self.session = ComponentSession(self.port, DEFAULT_SPEC)
        self._idle_remove_attempted = False

    def request_pixel_trial(self, factory=None):
        state = self.status()
        if (state["allocation_attempted"] or state["has_owned_resources"] or state["readiness"] == "queued" or
                state["desired"] or state["quarantined"]):
            raise shared.Unsupported("Pixel diagnostic requires an idle, fresh single-use trial")
        if factory is None:
            path = ".scope_pixel_bridge" if __package__ else "scope_pixel_bridge"
            factory = importlib.import_module(path, __package__ or None).make_bridge
        # Fail before engine allocation if the already-loaded main lacks the
        # isolated diagnostic ABI. Never load a DLL or silently fall back.
        bridge = factory(self.sdk)
        self.install()
        self.port.pixel_bridge = bridge
        self.request_start(allow_engine_creation=True)

    def install(self):
        if not self.installed:
            self._idle_remove_attempted = False
        super().install()

    def _callback(self, pc, args, result, function):
        if self.port.in_tick:
            return None
        super()._callback(pc, args, result, function)
        state = self.session.status()
        completed_request = state["allocation_attempted"] or state["readiness"] not in ("not_requested", "queued")
        if (completed_request and self.installed and not self._idle_remove_attempted and
                not state["desired"] and not state["has_owned_resources"] and not state["quarantined"]):
            # Remove only our now-idle hook. Console status remains available;
            # a completed read-only preflight may later install it for `run`.
            self._idle_remove_attempted = True
            self.sdk.hooks.remove_hook(shared.HOOK, self.sdk.hooks.Type.POST, self.identifier)
            self.installed = bool(self.sdk.hooks.has_hook(shared.HOOK, self.sdk.hooks.Type.POST, self.identifier))
            self.sdk.logging.info(f"[ScopeComponentDiagnostic] Request finished; hook_installed={self.installed}")


def make_probe():
    sdk = importlib.import_module("unrealsdk")
    weak_pointer = importlib.import_module("unrealsdk.unreal").WeakPointer
    return ComponentProbe(sdk, weak_pointer)
