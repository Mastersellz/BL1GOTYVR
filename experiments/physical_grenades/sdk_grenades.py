"""Owned cosmetic holding plus explicit motion/release physical grenade throws.

Holding never creates a live actor. The separate launcher validates reflected
APIs and release state, then spawns ONCE at the hand before native initialization
and resource consumption. No animated ThrowGrenade or post-spawn teleport.
"""

from dataclasses import dataclass
import importlib
import math
import time
import threading
import uuid
import hashlib
import struct
import json

PARM, OUT, RETURN, OPTIONAL, NET = 0x80, 0x100, 0x400, 0x10, 0x40
TICK = "WillowGame.WillowPlayerController:PlayerTick"
PREFIX = "BL1VRHeldGrenade_"


def address(obj):
    if obj is None:
        return 0
    value = int(obj._get_address())
    if value < 0x10000:
        raise RuntimeError("Invalid UObject address")
    return value


def prop_schema(cls, name, kind, size, structure=None):
    field = cls._find_prop(name)
    kinds = kind if isinstance(kind, tuple) else (kind,)
    if str(field.Class.Name) not in kinds or int(field.ArrayDim) != 1 or int(field.ElementSize) != size:
        raise RuntimeError(f"Unsupported property: {name}")
    if structure and str(field.Struct.Name) != structure:
        raise RuntimeError(f"Unsupported structure: {name}")
    return field


def fn_schema(cls, name, inputs, outputs=None):
    outputs = outputs or {}
    fn = cls._find(name)
    if str(fn.Class.Name) != "Function" or int(fn.FunctionFlags) & NET or not 0 <= int(fn.ParamsSize) <= 4096:
        raise RuntimeError(f"Unsupported non-RPC function: {name}")
    fields = {}
    for field in fn._properties():
        flags = int(field.PropertyFlags)
        if not flags & PARM:
            continue
        key = str(field.Name)
        if key in fields or int(field.ArrayDim) != 1 or int(field.ElementSize) <= 0 or not 0 <= int(field.Offset_Internal) <= int(fn.ParamsSize) - int(field.ElementSize):
            raise RuntimeError(f"Invalid parameter extent: {name}.{key}")
        fields[key] = field
        if flags & (OUT | RETURN):
            if key not in outputs:
                raise RuntimeError(f"Unknown function output: {name}.{key}")
        elif key not in inputs and not flags & OPTIONAL:
            raise RuntimeError(f"Unknown required input: {name}.{key}")
    for key, (kind, size, structure) in {**inputs, **outputs}.items():
        field = fields.get(key)
        kinds = kind if isinstance(kind, tuple) else (kind,)
        if field is None or str(field.Class.Name) not in kinds or int(field.ElementSize) != size:
            raise RuntimeError(f"Unsupported function parameter: {name}.{key}")
        if structure and str(field.Struct.Name) != structure:
            raise RuntimeError(f"Wrong function struct: {name}.{key}")
        if bool(int(field.PropertyFlags) & (OUT | RETURN)) != (key in outputs):
            raise RuntimeError(f"Wrong parameter direction: {name}.{key}")
    return fn


VECTOR = ("StructProperty", 12, "Vector")
ROTATOR = ("StructProperty", 12, "Rotator")
OBJECT = ("ObjectProperty", 8, None)
BOOL = ("BoolProperty", 4, None)
COMPONENT = (("ObjectProperty", "ComponentProperty"), 8, None)


def grenade_preview_scale(template_scale, definition_scale):
    """Mirror the engine's zero-vector sentinel, not an unconditional product."""
    mesh = tuple(float(value) for value in template_scale)
    override = tuple(float(value) for value in definition_scale)
    if len(mesh) != 3 or len(override) != 3 or not all(math.isfinite(value) for value in (*mesh, *override)):
        raise RuntimeError(f"Unsupported native grenade preview scale: templateScale3D={mesh}, definitionScale={override}")
    # WillowProjectile.InitializeFromDefinition calls SetDrawScale3D only when
    # Definition.Scale != vect(0,0,0). Zero means NO actor-scale override.
    multiplier = (1., 1., 1.) if override == (0., 0., 0.) else override
    result = tuple(a * b for a, b in zip(mesh, multiplier))
    if not all(math.isfinite(value) and 0 < abs(value) <= 100 for value in result):
        raise RuntimeError(f"Unsupported native grenade preview scale: templateScale3D={mesh}, "
                           f"definitionScale={override}, effectiveScale3D={result}")
    return result


@dataclass
class Preview:
    owner: object
    definition: object
    component: object
    component_address: int
    cookie: str
    token: int
    center_offset: tuple | None = None
    pose_key: tuple | None = None
    grip_half_extents: tuple | None = None
    grip_identity: tuple = (0, 0, 0)
    grip_asset: int = 0
    grip_scale: tuple = (1., 1., 1.)
    grip_candidate: tuple | None = None
    grip_observations: int = 0
    grip_status: str | None = None
    grip_profile_checked: bool = False
    grip_render_profile: bool = False


def rotate_offset(offset, rotation, inverse=False):
    pitch, yaw, roll = (float(value) * math.tau / 65536 for value in rotation)
    cp, sp, cy, sy, cr, sr = math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw), math.cos(roll), math.sin(roll)
    axes = ((cp*cy, cp*sy, sp), (sr*sp*cy-cr*sy, sr*sp*sy+cr*cy, -sr*cp),
            (-cr*sp*cy-sr*sy, sr*cy-cr*sp*sy, cr*cp))
    if inverse:
        return tuple(sum(offset[j] * axis[j] for j in range(3)) for axis in axes)
    return tuple(sum(offset[j] * axes[j][i] for j in range(3)) for i in range(3))


def recover_grip_extents(matrix, origin, extents, center_offset, expected_scale):
    """Recover a scaled local conservative AABB from its ACTUAL world transform.

    World extents = abs(rotation) * scaled_local_extents. This is NOT an inverse
    rotation of a vector, and fails at singular/ill-conditioned rotations. No
    mesh surface is inferred. Matrix/Bounds must be one settled observation.
    """
    if (len(matrix) != 4 or any(len(row) != 4 for row in matrix) or
            any(len(v) != 3 for v in (origin,extents,center_offset,expected_scale))):
        raise ValueError("nonfinite-or-invalid-matrix")
    values = (*origin, *extents, *center_offset, *expected_scale, *(v for row in matrix for v in row))
    if not all(math.isfinite(v) for v in values):
        raise ValueError("nonfinite-or-invalid-matrix")
    if any(abs(matrix[i][3]) > .0001 for i in range(3)) or abs(matrix[3][3]-1) > .0001:
        raise ValueError("nonaffine-matrix")
    axes = []
    for row, scale in zip(matrix[:3], expected_scale):
        length = math.sqrt(sum(v*v for v in row[:3]))
        if abs(scale) < .0001 or abs(length-abs(scale)) > max(.001, .01*abs(scale)):
            raise ValueError("unexpected-render-scale")
        axes.append(tuple(v / math.copysign(length, scale) for v in row[:3]))
    if any(abs(sum(axes[i][k]*axes[j][k] for k in range(3))) > .001 for i in range(3) for j in range(i)):
        raise ValueError("sheared-render-transform")
    expected_origin = tuple(matrix[3][i]+sum(axes[j][i]*center_offset[j] for j in range(3)) for i in range(3))
    if max(abs(a-b) for a,b in zip(origin, expected_origin)) > .1:
        raise ValueError("bounds-transform-center-mismatch")
    if not all(.05 <= v <= 50 for v in extents):
        raise ValueError("invalid-world-extents")
    a = [[abs(axes[j][i]) for j in range(3)] for i in range(3)]
    work = [row[:] + [float(i==j) for j in range(3)] + [extents[i]] for i,row in enumerate(a)]
    for i in range(3):
        pivot = max(range(i,3), key=lambda j: abs(work[j][i]))
        work[i], work[pivot] = work[pivot], work[i]
        divisor = work[i][i]
        if abs(divisor) < .00001:
            raise ValueError("singular-world-aabb")
        work[i] = [v/divisor for v in work[i]]
        for j in range(3):
            if j == i:
                continue
            factor = work[j][i]
            work[j] = [v-factor*w for v,w in zip(work[j],work[i])]
    condition = max(sum(row) for row in a)*max(sum(abs(v) for v in row[3:6]) for row in work)
    if condition > 100:
        raise ValueError("ill-conditioned-world-aabb")
    local = tuple(row[6] for row in work)
    if not all(math.isfinite(v) and .05 <= v <= 50 for v in local):
        raise ValueError("invalid-recovered-extents")
    return local, condition


def verified_bettie_render_profile(component, scale, latched_center):
    """One asset-specific, static-derived profile; NEVER shrink generic Bounds.

    Source package f184ef57fbc732911b1f333345c10537a85d9a484c212fb37a944ef73af8ed1c,
    export 249, LOD0: 770 positions at 113844, stride 12. Extrema are measured,
    not tuned offsets. Runtime identity + original collision vertices + observed
    center are checked; this is still NOT proof of runtime vertex-buffer identity.
    """
    asset = component.StaticMesh
    path = "item_grenade_programmable.Mesh.Mesh_BouncingBettyGrenade"
    if asset._path_name() != path:
        return None
    prop_schema(asset.Class,"BodySetup","ObjectProperty",8)
    body = asset.BodySetup
    if body is None or str(body.Name)!="RB_BodySetup_2" or address(body.Outer)!=address(asset):
        raise ValueError("bettie-body-identity-mismatch")
    field = body.Class._find_prop("AggGeom")
    if str(field.Class.Name)!="StructProperty" or str(field.Struct.Name)!="KAggregateGeom" or int(field.ArrayDim)!=1:
        raise ValueError("bettie-aggregate-schema-mismatch")
    aggregate = body.AggGeom
    if any(len(getattr(aggregate,name)) for name in ("BoxElems","SphereElems","SphylElems")):
        raise ValueError("bettie-additional-collision-shapes")
    convex = aggregate.ConvexElems
    if len(convex)!=1:
        raise ValueError("bettie-convex-count-mismatch")
    raw_vertices=convex[0].VertexData
    if len(raw_vertices)!=8:
        raise ValueError("bettie-collision-vertices-invalid")
    vertices = [tuple(float(getattr(v,axis)) for axis in ("X","Y","Z")) for v in raw_vertices]
    if not all(math.isfinite(v) for p in vertices for v in p):
        raise ValueError("bettie-collision-vertices-invalid")
    digest = hashlib.sha256(b"".join(struct.pack("<3f",*v) for v in vertices)).hexdigest()
    if digest!="8aedb59138dffc7366027bd35997f2cde2a988a76dbaacce28a30d8e5290009a":
        raise ValueError("bettie-collision-fingerprint-mismatch")
    collision_center = tuple((min(v[i] for v in vertices)+max(v[i] for v in vertices))*.5*scale[i] for i in range(3))
    if any(abs(a-b)>.1 for a,b in zip(collision_center,latched_center)):
        raise ValueError("bettie-observed-center-mismatch")
    center = tuple(v*s for v,s in zip((0.,.3822002410888672,4.443950146436691),scale))
    extents = tuple(v*abs(s) for v,s in zip((5.628699779510498,10.95359992980957,5.331550151109695),scale))
    if not all(math.isfinite(v) and .05<=v<=50 for v in extents):
        raise ValueError("bettie-render-profile-size-unsupported")
    if math.dist(center,latched_center)>.75*max(abs(s) for s in scale):
        raise ValueError("bettie-render-center-delta-unsupported")
    return center,extents


class GrenadeBackend:
    def __init__(self, sdk, weak, native, clock=time.monotonic):
        self.sdk, self.weak, self.native, self.clock = sdk, weak, native, clock
        self.preview = None
        self.last_dispatched = 0
        self.last_retired = 0
        self.last_error = None
        self.cached = None
        self.next_check = 0.
        self.in_tick = False
        self.quarantined = False
        self.retry_at = 0.
        self.game_thread = None
        self.readiness = None
        self.render_schema = None
        self.last_visual_pair = 0
        self.stereo_updates = 0
        self.stereo_deferrals = 0
        self.pose_trace_token = 0
        self.pose_trace_at = 0.
        self.pose_trace_count = 0
        self.enabled = True
        self.id = "BL1VRPhysicalGrenades_v1"
        self.reload_hooks = []
        self.reload_pc = None
        self.reload_blocks = 0
        self.reload_error = None
        self.reload_fault = False

    def install(self):
        if self.sdk.hooks.has_hook(TICK, self.sdk.hooks.Type.POST, self.id):
            raise RuntimeError("Physical grenade backend already installed")
        if not self.sdk.hooks.add_hook(TICK, self.sdk.hooks.Type.POST, self.id, self.tick):
            raise RuntimeError("Could not register game-thread grenade backend")
        self.install_reload_guard()
        self.sdk.logging.info("[PhysicalGrenades] Physical throw mode: cosmetic pickup; measured motion + LT release creates one projectile at hand; native resource use only after validation, local authority only.")

    def install_reload_guard(self):
        """Official function hooks only; never hook server RPCs or invoke reload."""
        try:
            cls = self.sdk.find_class("WillowGame.WillowWeapon")
            entries = (("StartReload", {"FireModeNum": ("ByteProperty", 1, None)}),
                       ("BeginReload", {"FireModeNum": ("ByteProperty", 1, None)}))
            for name, inputs in entries:
                fn_schema(cls, name, inputs)
            for name, _ in entries:
                path = "WillowGame.WillowWeapon:" + name
                if self.sdk.hooks.has_hook(path, self.sdk.hooks.Type.PRE, self.id):
                    raise RuntimeError("Launcher guard already installed")
                if not self.sdk.hooks.add_hook(path, self.sdk.hooks.Type.PRE, self.id, self.reload_pre):
                    raise RuntimeError("Could not register launcher reload guard")
                self.reload_hooks.append(path)
                if not self.sdk.hooks.has_hook(path, self.sdk.hooks.Type.PRE, self.id):
                    raise RuntimeError("Launcher reload guard registration not present")
            self.sdk.logging.info("[ManualReload] Manual-only SDK guard installed: StartReload + BeginReload; all local equipped families; physical readiness never permits vanilla; runtime coverage unverified")
        except Exception as error:
            # Revoke readiness BEFORE fallible cleanup/reporting. Keep any hook
            # whose removal fails as a partial guard, never as complete coverage.
            self.reload_fault = True
            paths = self.reload_hooks[:]
            self.reload_hooks.clear()
            for path in paths:
                try:
                    self.sdk.hooks.remove_hook(path, self.sdk.hooks.Type.PRE, self.id)
                except Exception:
                    self.reload_hooks.append(path)
            try:
                self.native.reload_heartbeat(0, False)
            except Exception:
                pass
            try:
                self.sdk.logging.error(f"[ManualReload] Manual-only guard coverage INCOMPLETE: {error}; this is NOT permission for vanilla; do not treat manual reload as verified")
            except Exception:
                pass

    def reload_tick(self, pc):
        self.reload_pc = self.weak(pc)
        try:
            ready = (self.enabled and not self.quarantined and not self.reload_fault and len(self.reload_hooks) == 2 and
                     all(self.sdk.hooks.has_hook(path, self.sdk.hooks.Type.PRE, self.id) for path in self.reload_hooks) and
                     int(pc.Pawn.Role) == 3 and pc.Pawn.WorldInfo.Pauser is None and pc.Pawn.Weapon is not None)
            self.native.reload_heartbeat(address(pc.Pawn.Weapon) if ready else 0, ready)
        except Exception as error:
            self.reload_fault = True
            try:
                self.native.reload_heartbeat(0, False)
            except Exception:
                pass
            try:
                self.sdk.logging.error(f"[ManualReload] Guard readiness fault: {error}; no vanilla fallback")
            except Exception:
                pass

    def reload_pre(self, weapon, args, result, function):
        local_verified=False
        try:
            # Reload suppression is independent of grenade enable/quarantine,
            # pause, piece readiness and earlier bridge faults.
            if (not self.reload_hooks or self.reload_pc is None or
                    self.game_thread != threading.get_ident()):
                return None
            pc = self.reload_pc()
            if (pc is None or not self.local(pc) or address(pc.Pawn.Weapon) != address(weapon)):
                return None
            local_verified=True
            if not self.native.block_reload(address(weapon)):
                return None
            self.reload_blocks += 1
            if self.reload_blocks <= 8 or self.reload_blocks % 300 == 0:
                name=function._path_name() if function is not None else "<unavailable>"
                self.sdk.logging.info(f"[ManualReload] Vanilla entry blocked (manual-only): function={name}, weapon={weapon._path_name()}, count={self.reload_blocks}")
            return self.sdk.hooks.Block
        except Exception as error:
            self.reload_fault = True
            try:
                self.native.reload_heartbeat(0, False)
            except Exception:
                pass
            if str(error) != self.reload_error:
                self.reload_error = str(error)
                try:
                    self.sdk.logging.error(f"[ManualReload] Guard fault: {error}; verified local entry remains blocked, no vanilla fallback")
                except Exception:
                    pass  # Reporting failure must not turn a blocked local reload into vanilla.
            return self.sdk.hooks.Block if local_verified else None

    def set_enabled(self, value):
        # Menu callbacks queue state only. All cleanup remains on PlayerTick.
        self.enabled = bool(value)

    def vector(self, values):
        if len(values) != 3 or not all(math.isfinite(float(value)) for value in values):
            raise RuntimeError("Nonfinite physical vector")
        return self.sdk.make_struct("Core.Object.Vector", X=float(values[0]), Y=float(values[1]), Z=float(values[2]))

    def is_a(self, obj, path):
        return obj is not None and obj.Class._inherits(self.sdk.find_class(path))

    def local(self, pc):
        return (self.is_a(pc, "WillowGame.WillowPlayerController") and not str(pc.Name).startswith("Default__") and
                self.is_a(pc.Player, "Engine.LocalPlayer") and pc.Pawn is not None and address(pc.Pawn.Controller) == address(pc))

    def current(self, pc):
        pawn = pc.Pawn
        # The native host remains the projectile/ammo authority. Remote clients
        # need replication verification and are deliberately not enabled yet.
        if int(pawn.Role) != 3 or pawn.WorldInfo.Pauser is not None:
            raise RuntimeError("Manual grenades require an unpaused authoritative local pawn")
        fn_schema(pc.Class, "GetCurrentProjectileDefinition", {}, {"ReturnValue": OBJECT, "bHasMOD": ("ByteProperty", 1, None)})
        fn_schema(pc.Class, "CanThrowGrenade", {"ProjectileDefinition": OBJECT}, {"ReturnValue": BOOL})
        returned = pc.GetCurrentProjectileDefinition(bHasMOD=0)
        if not isinstance(returned, tuple) or len(returned) != 2:
            raise RuntimeError("Unsupported GetCurrentProjectileDefinition out convention")
        definition = returned[0]
        if not self.is_a(definition, "WillowGame.ProjectileDefinition"):
            raise RuntimeError("No equipped grenade projectile definition")
        prop_schema(definition.Class, "Mesh", "ComponentProperty", 8)
        template = definition.Mesh
        if template is None or not (self.is_a(template, "Engine.StaticMeshComponent") or self.is_a(template, "Engine.SkeletalMeshComponent")):
            raise RuntimeError("Equipped grenade lacks a supported native mesh preview")
        return pawn, definition, template, bool(pc.CanThrowGrenade(ProjectileDefinition=definition))

    def preflight_preview(self, pawn, definition, template):
        cls, asset_property, setter = self.preview_asset(template)
        for name, inputs in (("SetTranslation", {"NewTranslation": VECTOR}), ("SetRotation", {"NewRotation": ROTATOR}),
                             ("SetAbsolute", {"NewAbsoluteTranslation": BOOL, "NewAbsoluteRotation": BOOL, "NewAbsoluteScale": BOOL}),
                             ("SetActorCollision", {"NewCollideActors": BOOL, "NewBlockActors": BOOL, "NewAlwaysCheckCollision": BOOL}),
                             ("SetTraceBlocking", {"NewBlockZeroExtent": BOOL, "NewBlockNonZeroExtent": BOOL}),
                             ("SetBlockRigidBody", {"bNewBlockRigidBody": BOOL}),
                             ("SetScale3D", {"NewScale3D": VECTOR})):
            fn_schema(cls, name, inputs)
        for name in ("HiddenGame", "bOwnerNoSee", "bOnlyOwnerSee", "bIgnoreOwnerHidden"):
            prop_schema(cls, name, "BoolProperty", 4)
        prop_schema(pawn.Class, "bHidden", "BoolProperty", 4)
        for name in ("AttachComponent", "DetachComponent"):
            fn_schema(pawn.Class, name, {"NewComponent" if name == "AttachComponent" else "ExComponent": COMPONENT})
        for name, kind in (("Owner", "ObjectProperty"), ("Outer", "ObjectProperty")):
            prop_schema(cls, name, kind, 8)
        prop_schema(cls, "bAttached", "BoolProperty", 4)
        enum = prop_schema(cls, "DepthPriorityGroup", "ByteProperty", 1).Enum
        # Package-table paths join all Outers with '.', but UObject paths can
        # contain ':'. Validate the reflected enum, not a reconstructed path;
        # forward its exact SDK path to find_enum (as the scope backend does).
        if enum is None or str(enum.Name) != "ESceneDepthPriorityGroup":
            actual = "None" if enum is None else enum._path_name()
            raise RuntimeError(f"Preview depth group lacks the native scene-depth enum: actual={actual}")
        world_depth = self.sdk.find_enum(enum._path_name()).SDPG_World
        render_schema = (enum._path_name(), int(world_depth))
        if render_schema != self.render_schema:
            self.sdk.logging.info(f"[PhysicalGrenades] Preview render schema: enum={render_schema[0]}, "
                                  f"SDPG_World={render_schema[1]}; lookup used exact reflected SDK path")
            self.render_schema = render_schema
        prop_schema(cls, "Bounds", "StructProperty", 28, "BoxSphereBounds")
        prop_schema(template.Class, "Scale3D", "StructProperty", 12, "Vector")
        prop_schema(template.Class, "Scale", "FloatProperty", 4)
        prop_schema(definition.Class, "Scale", "StructProperty", 12, "Vector")
        if asset_property == "StaticMesh":
            fn_schema(cls, setter, {"NewMesh": OBJECT, "bForce": BOOL}, {"ReturnValue": BOOL})
        else:
            fn_schema(cls, setter, {"NewMesh": OBJECT, "bKeepSpaceBases": BOOL, "InbAlwaysUseInstanceWeights": BOOL})
        # Check values BEFORE allocating a preview, not after constructing an
        # object which cannot be attached. Keep full values in any error log.
        scale = grenade_preview_scale(
            [getattr(template.Scale3D, axis) for axis in ("X", "Y", "Z")],
            [getattr(definition.Scale, axis) for axis in ("X", "Y", "Z")])
        return grenade_preview_scale(scale, (float(template.Scale),) * 3), world_depth

    def preview_asset(self, template):
        static = self.is_a(template, "Engine.StaticMeshComponent")
        property_name = "StaticMesh" if static else "SkeletalMesh"
        prop_schema(template.Class, property_name, "ObjectProperty", 8)
        if getattr(template, property_name) is None:
            raise RuntimeError("Equipped grenade has no mesh asset")
        return (self.sdk.find_class("Engine.StaticMeshComponent" if static else "Engine.SkeletalMeshComponent"),
                property_name, "SetStaticMesh" if static else "SetSkeletalMesh")

    def held_preview_depth(self, pawn, preview_class, world_depth):
        """Choose a layer for this fresh cosmetic copy, never mutate the arms.

        World and first-person Foreground are separate depth-priority passes.
        A World preview can be overdrawn by a palm behind it in Foreground.
        Match only the local pawn's attached Arms with compatible reflection;
        unknown ownership/schema/editor groups retain the existing World path.
        Called at creation inside the existing eye-zero lifecycle gate only.
        """
        try:
            prop_schema(pawn.Class,"Arms",("ComponentProperty","ObjectProperty"),8)
            arms=pawn.Arms
            if not self.is_a(arms,"Engine.SkeletalMeshComponent"):
                raise ValueError("local-arms-not-skeletal")
            for name in ("Outer","Owner"):
                prop_schema(arms.Class,name,"ObjectProperty",8)
            prop_schema(arms.Class,"bAttached","BoolProperty",4)
            if (address(arms.Outer)!=address(pawn) or address(arms.Owner)!=address(pawn) or not arms.bAttached):
                raise ValueError("local-arms-ownership-unconfirmed")
            prop_schema(arms.Class,"SkeletalMesh","ObjectProperty",8)
            if arms.SkeletalMesh is None:
                raise ValueError("local-arms-mesh-unavailable")
            target_enum=prop_schema(preview_class,"DepthPriorityGroup","ByteProperty",1).Enum
            arms_enum=prop_schema(arms.Class,"DepthPriorityGroup","ByteProperty",1).Enum
            if (arms_enum is None or str(arms_enum.Name)!="ESceneDepthPriorityGroup" or
                    arms_enum._path_name()!=target_enum._path_name()):
                raise ValueError("local-arms-depth-enum-mismatch")
            groups=self.sdk.find_enum(target_enum._path_name())
            world,foreground=int(groups.SDPG_World),int(groups.SDPG_Foreground)
            depth=int(arms.DepthPriorityGroup)
            if world!=int(world_depth) or world==foreground or depth not in (world,foreground):
                raise ValueError("local-arms-depth-not-gameplay-group")
            name="SDPG_Foreground" if depth==foreground else "SDPG_World"
            return depth,f"local-arms:{hex(address(arms))}:{name}"
        except Exception as error:
            return world_depth,f"world-fallback:{error}"

    def create_preview(self, pawn, definition, template, command):
        scale, world_depth = self.preflight_preview(pawn, definition, template)
        cls, asset_property, setter = self.preview_asset(template)
        held_depth,depth_source=self.held_preview_depth(pawn,cls,world_depth)
        cookie = PREFIX + uuid.uuid4().hex
        # Fresh component + immutable mesh asset, NOT a clone carrying projectile
        # physics/attachment/replacement/first-person rendering state.
        component = self.sdk.construct_object(cls=cls, outer=pawn, name=cookie, flags=0)
        preview = Preview(self.weak(pawn), self.weak(definition), self.weak(component), address(component), cookie, command.token,
                          grip_identity=(int(command.controller), int(command.pawn), int(command.weapon)))
        self.preview = preview  # Retain provenance even if later configuration fails.
        if component.Owner is not None or component.bAttached or address(component.Outer) != address(pawn):
            raise RuntimeError("New preview component unexpectedly attached/shared")
        component.SetActorCollision(NewCollideActors=False, NewBlockActors=False, NewAlwaysCheckCollision=False)
        component.SetTraceBlocking(NewBlockZeroExtent=False, NewBlockNonZeroExtent=False)
        component.SetBlockRigidBody(bNewBlockRigidBody=False)
        asset = getattr(template, asset_property)
        preview.grip_asset, preview.grip_scale = address(asset), scale
        if asset_property == "StaticMesh":
            if not component.SetStaticMesh(NewMesh=asset, bForce=True):
                raise RuntimeError("Engine rejected preview mesh asset")
        else:
            component.SetSkeletalMesh(NewMesh=asset, bKeepSpaceBases=False, InbAlwaysUseInstanceWeights=False)
        if address(getattr(component, asset_property)) != address(asset):
            raise RuntimeError("Preview mesh asset identity mismatch")
        # Only the new held cosmetic component shares the validated Arms layer.
        # Never change the native template, pawn/arms, materials or projectile.
        component.DepthPriorityGroup = held_depth
        component.SetAbsolute(NewAbsoluteTranslation=True, NewAbsoluteRotation=True, NewAbsoluteScale=True)
        component.SetScale3D(NewScale3D=self.vector(scale))
        # The VR viewport's view actor need not be this pawn. Owner-only masks
        # can cull a correctly attached copy; this unreplicated owned component
        # must be visible in the local views without changing the template.
        component.HiddenGame, component.bOwnerNoSee, component.bOnlyOwnerSee = False, False, False
        # A first-person pawn can be hidden as an actor while its own hands
        # remain visible. The default fresh component inherited that owner
        # culling; override it ONLY on this owned cosmetic copy, never the pawn.
        component.bIgnoreOwnerHidden = True
        self.place_preview(command)
        pawn.AttachComponent(NewComponent=component)
        if not component.bAttached or address(component.Owner) != address(pawn):
            raise RuntimeError("Engine did not attach the owned grenade preview")
        self.place_preview(command)
        self.publish_grip_geometry()
        self.sdk.logging.info(f"[PhysicalGrenades] Held model attached: token={command.token}, "
                              f"component={component._path_name()}, template={template._path_name()}, "
                              f"position={list(command.position)}, HiddenGame={component.HiddenGame}, "
                              f"templateScale3D={template.Scale3D}, definitionScale={definition.Scale}, effectiveScale3D={scale}, "
                              f"bOwnerNoSee={component.bOwnerNoSee}, bOnlyOwnerSee={component.bOnlyOwnerSee}; "
                              f"ownerHidden={pawn.bHidden}, ignoreOwnerHidden={component.bIgnoreOwnerHidden}, pawnLocation={pawn.Location}; "
                              f"bounds={component.Bounds}, meshAsset={getattr(component, asset_property)._path_name()}; "
                              f"freshComponent=True, depthGroup={component.DepthPriorityGroup}, depthSource={depth_source}, meshCenter={self.preview.center_offset}, "
                              f"rotation={list(command.rotation)}; "
                              "attachment/flags observed, rendered pixels not yet verified")

    def owned_preview(self):
        if self.preview is None:
            return None, None
        component, owner = self.preview.component(), self.preview.owner()
        if component is None:
            return owner, None
        if (address(component) != self.preview.component_address or str(component.Name) != self.preview.cookie or
                (owner is not None and address(component.Outer) != address(owner)) or
                address(component.Owner) not in (0, address(owner))):
            raise RuntimeError("Preview provenance changed; refusing mutation")
        return owner, component

    def measure_grip_bounds(self):
        # Read BEFORE setters. SetRotation does NOT promise a synchronous Bounds
        # refresh. Never rotate the visible component to obtain a measurement.
        # Its accepted placement/center latching remain entirely separate.
        preview = self.preview
        if preview.center_offset is None:
            return
        try:
            _, component = self.owned_preview()
            if not self.is_a(component, "Engine.StaticMeshComponent"):
                raise ValueError("unsupported-animated-grip-bounds")
            if address(component.StaticMesh) != preview.grip_asset:
                raise ValueError("grip-mesh-identity-changed")
            observed_scale = tuple(float(getattr(component.Scale3D, axis))*float(component.Scale) for axis in ("X","Y","Z"))
            if any(abs(a-b) > .0001 for a,b in zip(observed_scale, preview.grip_scale)):
                raise ValueError("grip-component-scale-changed")
            if not preview.grip_profile_checked:
                preview.grip_profile_checked=True
                try:
                    profile=verified_bettie_render_profile(component,preview.grip_scale,preview.center_offset)
                    if profile is not None:
                        preview.center_offset,preview.grip_half_extents=profile
                        preview.grip_render_profile=True
                        preview.pose_key=None  # Recenter from measured render extrema, not collision envelope.
                        preview.grip_status="verified-bettie-render-profile"
                        self.sdk.logging.info(f"[NaturalGrip] Geometry: token={preview.token}, status={preview.grip_status}, "
                            f"localCenter={preview.center_offset}, halfExtents={preview.grip_half_extents}; "
                            "runtime collision fingerprint checked; static-derived render profile, NOT live mesh collision")
                except Exception as error:
                    self.sdk.logging.info(f"[NaturalGrip] Render profile unavailable: token={preview.token}, reason={error}; conservative fallback retained")
            if preview.grip_half_extents is not None:
                return  # Immutable asset/scale: never rebuild size from each wrist rotation.
            prop_schema(component.Class, "LocalToWorld", "StructProperty", 64, "Matrix")
            def read_matrix():
                value = component.LocalToWorld
                return tuple(tuple(float(getattr(getattr(value, plane), axis)) for axis in ("X","Y","Z","W"))
                             for plane in ("XPlane","YPlane","ZPlane","WPlane"))
            matrix = read_matrix()
            bounds = component.Bounds
            origin = tuple(float(getattr(bounds.Origin, axis)) for axis in ("X","Y","Z"))
            extents = tuple(float(getattr(bounds.BoxExtent, axis)) for axis in ("X", "Y", "Z"))
            radius = float(bounds.SphereRadius)
            if matrix != read_matrix():
                raise ValueError("transform-changed-during-bounds-read")
            if not math.isfinite(radius) or not 0 < radius <= 100 or max(extents) > 3*radius:
                raise ValueError("invalid-world-bound-radius")
            local, condition = recover_grip_extents(matrix, origin, extents, preview.center_offset, preview.grip_scale)
            if preview.grip_candidate is not None and all(abs(a-b) <= max(.02,.005*abs(b)) for a,b in zip(local,preview.grip_candidate)):
                preview.grip_observations += 1
            else:
                preview.grip_candidate, preview.grip_observations = local, 1
            if preview.grip_observations >= 2:
                preview.grip_half_extents = preview.grip_candidate
                status = "local-conservative-bound-confirmed"
            else:
                status = "awaiting-second-consistent-observation"
            if status != preview.grip_status:
                self.sdk.logging.info(f"[NaturalGrip] Geometry: token={preview.token}, status={status}, "
                                      f"worldExtents={extents}, recoveredScaledLocal={local}, condition={condition:.3f}, "
                                      f"observations={preview.grip_observations}; actual LocalToWorld, read-only, NOT mesh contact")
            preview.grip_status = status
        except Exception as error:
            preview.grip_half_extents, preview.grip_candidate, preview.grip_observations = None, None, 0
            preview.grip_render_profile=False
            status = str(error)
            if status != preview.grip_status:
                self.sdk.logging.info(f"[NaturalGrip] Geometry: token={preview.token}, status={status}; accepted visible pose retained")
            preview.grip_status = status

    def publish_grip_geometry(self):
        if self.preview is not None:
            self.native.grip_geometry(self.preview.token, self.preview.grip_identity, self.preview.grip_half_extents,
                                      render_profile=self.preview.grip_render_profile)

    def trace_preview_pose(self,command,phase):
        """Bounded observation BEFORE setters; never changes engine state.

        Requested, previous-requested and observed transforms are separate.
        An observed pre-tick transform is NOT asserted to be a rendered pixel
        or to belong to the new pair; command/phase timestamps are retained.
        """
        if self.preview is None or not self.preview.grip_render_profile:
            return
        if self.pose_trace_token != command.token:
            self.pose_trace_token,self.pose_trace_at,self.pose_trace_count=command.token,0.,0
        now=self.clock()
        if self.pose_trace_count>=40 or (self.pose_trace_count and now-self.pose_trace_at<.25):
            return
        self.pose_trace_at=now
        self.pose_trace_count+=1
        try:
            owner,component=self.owned_preview()
            def matrix_of(value):
                prop_schema(value.Class,"LocalToWorld","StructProperty",64,"Matrix")
                matrix=value.LocalToWorld
                rows=tuple(tuple(float(getattr(getattr(matrix,p),a)) for a in ("X","Y","Z","W"))
                           for p in ("XPlane","YPlane","ZPlane","WPlane"))
                if not all(math.isfinite(v) for row in rows for v in row):
                    raise ValueError("nonfinite-observed-matrix")
                return rows
            matrix=matrix_of(component)
            local=tuple(c/s for c,s in zip(self.preview.center_offset,self.preview.grip_scale))
            observed=tuple(matrix[3][i]+sum(matrix[j][i]*local[j] for j in range(3)) for i in range(3))
            previous=self.preview.pose_key
            arms={"status":"not-observed"}
            try:
                # Exact WillowPlayerPawn.Arms declaration was checked offline;
                # do not enumerate arbitrary actor components or change its DPG.
                prop_schema(owner.Class,"Arms",("ComponentProperty","ObjectProperty"),8)
                hand=owner.Arms
                if hand is not None:
                    prop_schema(hand.Class,"DepthPriorityGroup","ByteProperty",1)
                    arms={"status":"observed","component":hex(address(hand)),
                          "mesh":hand.SkeletalMesh._path_name(),"depthGroup":int(hand.DepthPriorityGroup),
                          "matrix":matrix_of(hand)}
            except Exception as error:
                arms={"status":"unavailable","reason":str(error)}
            payload={"token":int(command.token),"pair":int(phase.pairSerial),"eye":int(phase.eye),
                "phaseMs":int(getattr(phase,"updatedMs",0)),"commandMs":int(getattr(command,"updatedMs",0)),
                "requestedCenter":tuple(float(v) for v in command.position),
                "requestedRotation":tuple(int(v) for v in command.rotation),
                "previousPose":previous,"observedRenderCenter":observed,"observedMatrix":matrix,
                "actualVsPreviousUU":math.dist(observed,previous[0]) if previous else None,
                "previewDepthGroup":int(component.DepthPriorityGroup),"arms":arms}
            self.sdk.logging.info("[GripPoseSDK] "+json.dumps(payload,separators=(",",":"))+"; pre-setter observation, NOT pixels")
        except Exception as error:
            # Diagnostic failure must not revoke readiness, detach or change a
            # working hold. Ordinary provenance checks still run in place_preview.
            self.sdk.logging.info(f"[GripPoseSDK] token={command.token}, observation unavailable: {error}; no behavior change")

    def place_preview(self, command):
        owner, component = self.owned_preview()
        if owner is None or component is None:
            raise RuntimeError("Preview owner/component expired")
        if component.bAttached:
            self.measure_grip_bounds()
        anchor = tuple(float(value) for value in command.position)
        pose_key = (anchor, tuple(int(value) for value in command.rotation))
        if self.preview.center_offset is not None and self.preview.pose_key == pose_key:
            self.publish_grip_geometry()  # Data only; keep TTL fresh without dirtying render state.
            return  # Do not dirty/recreate the scene proxy for an unchanged pose.
        offset = rotate_offset(self.preview.center_offset or (0, 0, 0), command.rotation)
        component.SetTranslation(NewTranslation=self.vector([a-b for a, b in zip(anchor, offset)]))
        component.SetRotation(NewRotation=self.sdk.make_struct("Core.Object.Rotator", Pitch=int(command.rotation[0]),
                             Yaw=int(command.rotation[1]), Roll=int(command.rotation[2])))
        if component.bAttached and self.preview.center_offset is None:
            bounds = component.Bounds
            origin = tuple(float(getattr(bounds.Origin, axis)) for axis in ("X", "Y", "Z"))
            radius = float(bounds.SphereRadius)
            delta = tuple(a-b for a, b in zip(origin, anchor))
            if (all(math.isfinite(value) for value in (*origin, radius)) and 0 < radius <= 100 and
                    math.sqrt(sum(value*value for value in delta)) <= radius + 1):
                self.preview.center_offset = rotate_offset(delta, command.rotation, inverse=True)
                component.SetTranslation(NewTranslation=self.vector([a-b for a, b in zip(anchor, delta)]))
                self.sdk.logging.info(f"[PhysicalGrenades] Mesh center latched from owned bounds: token={command.token}, "
                                      f"localCenter={self.preview.center_offset}; frozen hand pose, full wrist roll")
        self.preview.pose_key = pose_key
        self.publish_grip_geometry()

    def detach_preview(self):
        if self.preview is None:
            return
        owner, component = self.owned_preview()
        if component is not None:
            if component.bAttached:
                if owner is None or address(component.Owner) != address(owner):
                    raise RuntimeError("Preview cannot be detached from original owner")
                owner.DetachComponent(ExComponent=component)
            if component.bAttached or component.Owner is not None:
                raise RuntimeError("Preview detach unresolved")
        # Clearing a retired/replaced token is best-effort, not a reason to
        # resurrect or quarantine an already detached cosmetic component.
        try:
            self.native.grip_geometry(self.preview.token, self.preview.grip_identity, None)
        except Exception:
            pass
        self.preview = None

    def throw(self, pc, pawn, definition, command):
        if command.token <= max(self.last_dispatched, self.last_retired):
            return
        if self.preview is None or self.preview.token != command.token or address(self.preview.definition()) != address(definition):
            raise RuntimeError("Release has no matching held grenade/definition")
        launcher_module = importlib.import_module(".sdk_grenade_launch", __package__) if __package__ else importlib.import_module("sdk_grenade_launch")
        launcher_module.HandGrenadeLauncher(self, fn_schema, prop_schema, address).launch(pc, pawn, definition, command)

    def tick(self, pc, args, result, function):
        if self.in_tick or self.quarantined or (self.game_thread is not None and threading.get_ident() != self.game_thread):
            return None
        self.in_tick = True
        try:
            if not self.local(pc):
                return None
            self.game_thread = threading.get_ident()
            self.reload_tick(pc)  # Independent of grenade availability/preview errors.
            pawn = pc.Pawn
            identity = (address(pc), address(pawn), address(pawn.Weapon))
            now = self.clock()
            if now < self.retry_at:
                self.native.heartbeat((0, 0, 0), False)
                return None
            if not self.enabled:
                self.native.heartbeat((0, 0, 0), False)
                self.detach_preview()
                return None
            command = self.native.read()
            if self.cached is None or self.cached[0] != identity or now >= self.next_check:
                current = self.current(pc)
                self.preflight_preview(current[0], current[1], current[2])
                self.cached = (identity, tuple(self.weak(value) for value in current[:3]) + (current[3],))
                self.next_check = now + .1
            refs = self.cached[1]
            pawn, definition, template = (ref() for ref in refs[:3])
            available = refs[3]
            if pawn is None or definition is None or template is None:
                raise RuntimeError("Cached grenade owner/definition expired")
            self.native.heartbeat(identity, available)
            readiness = (identity, address(definition), available)
            if readiness != self.readiness:
                self.sdk.logging.info(f"[PhysicalGrenades] Ready={available}, authoritative_local=True, definition={definition._path_name()}")
                self.readiness = readiness
            if command.mode != 0 and (command.controller, command.pawn, command.weapon) != identity:
                self.detach_preview()
                self.native.ack(command.token, 2)
                return None
            if self.preview is not None and address(self.preview.definition()) != address(definition):
                self.detach_preview()
                raise RuntimeError("Held grenade definition changed; reacquire after trigger release")
            phase = self.native.phase()
            if phase.active:
                if phase.eye != 0 or phase.pairSerial == self.last_visual_pair:
                    if command.mode or self.preview is not None:
                        self.stereo_deferrals += 1
                        if self.stereo_deferrals <= 3 or self.stereo_deferrals % 600 == 0:
                            self.sdk.logging.info(f"[PhysicalGrenades] Stereo defer: pair={phase.pairSerial}, eye={phase.eye}, "
                                                  f"token={command.token}; no cosmetic component writes between eyes")
                    return None
                self.last_visual_pair = int(phase.pairSerial)
                if command.mode or self.preview is not None:
                    self.stereo_updates += 1
                    if self.stereo_updates <= 3 or self.stereo_updates % 600 == 0:
                        self.sdk.logging.info(f"[PhysicalGrenades] Stereo update: pair={phase.pairSerial}, eye=0, "
                                              f"token={command.token}; cosmetic pose/lifecycle once per pair, pixels unverified")
            else:
                self.last_visual_pair = 0  # Reset/abort/non-AER path, not a stale pair latch.
            if command.mode == 0:
                if self.preview is not None:
                    self.last_retired = max(self.last_retired, self.preview.token)
                self.detach_preview()
                return None
            if command.mode == 1:
                if command.token <= max(self.last_dispatched, self.last_retired):
                    return None
                if self.preview is not None and (self.preview.token != command.token or address(self.preview.definition()) != address(definition)):
                    self.detach_preview()
                    raise RuntimeError("Held grenade identity changed; reacquire after trigger release")
                if self.preview is None:
                    if not available:
                        raise RuntimeError("No native grenade available")
                    self.create_preview(pawn, definition, template, command)
                    self.native.ack(command.token, 1)
                else:
                    self.trace_preview_pose(command,phase)
                    self.place_preview(command)
            elif command.mode == 2:
                self.throw(pc, pawn, definition, command)
            self.last_error = None
        except Exception as error:
            self.cached = None
            self.retry_at = self.clock() + .5
            self.native.heartbeat((0, 0, 0), False)
            if "command" in locals() and command.token:
                self.last_retired = max(self.last_retired, command.token)
                self.native.ack(command.token, 2)
            if self.preview is not None:
                try:
                    token = self.preview.token
                    self.detach_preview()
                    self.native.ack(token, 2)
                except Exception as cleanup:
                    self.quarantined = True
                    self.sdk.logging.error(f"[PhysicalGrenades] Preview quarantined: {cleanup}")
            if str(error) != self.last_error:
                self.sdk.logging.error(f"[PhysicalGrenades] Disabled safely: {error}")
                self.last_error = str(error)
        finally:
            self.in_tick = False
        return None


def bootstrap():
    sdk = importlib.import_module("unrealsdk")
    try:
        native_module = importlib.import_module(".native_bridge", __package__) if __package__ else importlib.import_module("native_bridge")
        weak = importlib.import_module("unrealsdk.unreal").WeakPointer
        backend = GrenadeBackend(sdk, weak, native_module.NativeBridge())
        backend.install()
        return backend
    except Exception as error:
        sdk.logging.error(f"[PhysicalGrenades] Backend unavailable: {error}")
        return None
