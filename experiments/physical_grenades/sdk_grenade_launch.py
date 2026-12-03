"""Authoritative physical throws through reflected public APIs, never teleport.

Offline API evidence: bl1-grenade-launch-api-20261128.json, pinned Engine.u and
WillowGame.u. Reuses definition class, native level/initialization and resource
helpers. Unlike Behavior_SpawnCurrentProjectile, SpawnLocation is the hand BEFORE
creation and InitWithVelocity uses measured velocity, not the camera's direction.
No animated ThrowGrenade, spawn interception, raw writes, refund or retry.
Runtime schemas are checked before Spawn. Simulations are not engine validation.
"""
import math
import uuid

VECTOR = ("StructProperty", 12, "Vector")
ROTATOR = ("StructProperty", 12, "Rotator")
OBJECT = ("ObjectProperty", 8, None)
BOOL = ("BoolProperty", 4, None)
INT = ("IntProperty", 4, None)
FLOAT = ("FloatProperty", 4, None)
CLASS = ("ClassProperty", 8, None)
NAME = ("NameProperty", 8, None)

# The accepted 1:1 mapping produced only 308-509 UU/s in the user's three throws.
# Gameplay assistance, NOT a tracking/filter change or a fixed throwing speed.
THROW_SPEED_MULTIPLIER = 3.0
MAX_THROW_SPEED_UU = 4000.0


def assisted_throw_velocity(measured):
    values = tuple(float(value) for value in measured)
    if len(values) != 3 or not all(math.isfinite(value) for value in values):
        raise RuntimeError("Invalid measured throw velocity")
    speed = math.hypot(*values)
    if not math.isfinite(speed) or speed <= 0:
        raise RuntimeError("Stationary throw cannot be amplified")
    factor = min(THROW_SPEED_MULTIPLIER, MAX_THROW_SPEED_UU / speed)
    return tuple(value * factor for value in values)


def allow_owned_projectile_speed(actor, requested_speed):
    """Only called after actor provenance and definition validation, never on CDOs."""
    before = float(actor.MaxSpeed)
    if not math.isfinite(before):
        raise RuntimeError("Invalid native projectile speed limit")
    # Nonpositive values are left alone (no positive cap to raise). Never lower
    # a definition's existing limit, edit templates or scan other projectiles.
    if 0 < before < requested_speed:
        actor.MaxSpeed = float(requested_speed)
        accepted = float(actor.MaxSpeed)
        if not math.isfinite(accepted) or accepted < requested_speed * .999:
            raise RuntimeError("Owned projectile did not accept assisted speed limit")
    return before, float(actor.MaxSpeed)


def xyz(vector):
    values = tuple(float(getattr(vector, axis)) for axis in ("X", "Y", "Z"))
    if not all(math.isfinite(value) for value in values):
        raise RuntimeError("Nonfinite projectile vector")
    return values


def distance(a, b):
    return math.sqrt(sum((left - right) ** 2 for left, right in zip(a, b)))


class HandGrenadeLauncher:
    def __init__(self, backend, fn_schema, prop_schema, address):
        self.backend = backend
        self.fn_schema, self.prop_schema, self.address = fn_schema, prop_schema, address

    def cdo(self, cls):
        obj = cls.ClassDefaultObject
        if obj is None or self.address(obj.Class) != self.address(cls):
            raise RuntimeError("Unsupported projectile/static class default object")
        return obj

    def preflight(self, pc, pawn, definition, command):
        b, fn, prop = self.backend, self.fn_schema, self.prop_schema
        if (not b.local(pc) or int(pawn.Role) != 3 or pawn.WorldInfo.Pauser is not None or
                self.address(pc.Pawn) != self.address(pawn) or int(command.mode) != 2 or not command.token):
            raise RuntimeError("Physical throw lacks unpaused local authority/release")
        if (int(command.controller), int(command.pawn), int(command.weapon)) != (
                self.address(pc), self.address(pawn), self.address(pawn.Weapon)):
            raise RuntimeError("Physical throw identity mismatch")
        fn(pc.Class, "IsPauseMenuPlaying", {}, {"ReturnValue": BOOL})
        if pc.IsPauseMenuPlaying():
            raise RuntimeError("Pause menu opened before physical release")
        if b.is_a(pawn, "WillowGame.WillowWeaponPawn") or b.is_a(definition, "WillowGame.BloodwingDefinition"):
            raise RuntimeError("Vehicle/skill projectile is not a supported physical grenade")
        position = tuple(float(value) for value in command.position)
        velocity = tuple(float(value) for value in command.velocity)
        if (len(position) != 3 or len(velocity) != 3 or
                not all(math.isfinite(value) for value in (*position, *velocity)) or
                max(abs(value) for value in position) > 10_000_000 or
                not 1 < distance(velocity, (0, 0, 0)) <= 10_000):
            raise RuntimeError("Invalid or stationary physical throw")
        # Reject stale/mixed definitions and resource changes at RELEASE, not
        # only the 100ms availability cache used for cosmetic holding.
        fresh_pawn, fresh_definition, _, available = b.current(pc)
        if (self.address(fresh_pawn) != self.address(pawn) or
                self.address(fresh_definition) != self.address(definition) or not available):
            raise RuntimeError("Equipped grenade/resource changed before release")
        fn(pc.Class, "GetSpawnInstigator", {}, {"ReturnValue": OBJECT})
        fn(pc.Class, "ConsumeProjectileResource", {"ProjectileDefinition": OBJECT})
        prop(pc.Class, "MODGrantedProjectileDefinition", "ObjectProperty", 8)
        prop(definition.Class, "ProjectileClass", "ClassProperty", 8)
        cls = definition.ProjectileClass
        if cls is None or not cls._inherits(b.sdk.find_class("WillowGame.WillowProjectile")):
            raise RuntimeError("Equipped definition has no supported native projectile class")
        prop(cls, "Instigator", "ObjectProperty", 8)
        prop(cls, "Owner", "ObjectProperty", 8)
        prop(cls, "Tag", "NameProperty", 8)
        prop(cls, "Location", "StructProperty", 12, "Vector")
        prop(cls, "bDeleteMe", "BoolProperty", 4)
        prop(cls, "MaxSpeed", "FloatProperty", 4)
        fn(pawn.Class, "Spawn", {"SpawnClass": CLASS, "SpawnOwner": OBJECT, "SpawnTag": NAME,
            "SpawnLocation": VECTOR, "SpawnRotation": ROTATOR, "ActorTemplate": OBJECT,
            "bNoCollisionFail": BOOL}, {"ReturnValue": OBJECT})
        fn(cls, "Destroy", {}, {"ReturnValue": BOOL})
        destroyed = fn(cls, "Destroyed", {})
        base_destroyed = b.sdk.find_class("WillowGame.WillowProjectile")._find("Destroyed")
        if self.address(destroyed) != self.address(base_destroyed):
            raise RuntimeError("Custom projectile destruction behavior is not validated for unpaid cleanup")
        fn(cls, "InitializeFromDefinition", {"InDefinition": OBJECT, "InExpLevel": INT,
            "CustomDamageTypeDefinition": OBJECT})
        fn(cls, "InitWithVelocity", {"StartingVelocity": VECTOR})
        fn(cls, "GetProjectileDefinition", {}, {"ReturnValue": OBJECT})
        fn(cls, "GetVelocity", {}, {"ReturnValue": BOOL, "ProjectileVelocity": VECTOR})
        instigator = pc.GetSpawnInstigator()
        if self.address(instigator) != self.address(pawn):
            raise RuntimeError("Spawn instigator differs from tracked local pawn")
        # Same level branches as native Behavior_SpawnCurrentProjectile, but
        # evaluated before any actor allocation. Bloodwing was rejected above.
        if self.address(definition) == self.address(pc.MODGrantedProjectileDefinition):
            level_fn = fn(cls, "GetPlayerProjectileLevel", {"PC": OBJECT}, {"ReturnValue": INT})
            if not int(level_fn.FunctionFlags) & 0x2000:
                raise RuntimeError("Projectile level helper is not static")
            level = self.cdo(cls).GetPlayerProjectileLevel(PC=pc)
        else:
            globals_cls = b.sdk.find_class("WillowGame.WillowGlobals")
            globals_fn = fn(globals_cls, "GetWillowGlobals", {}, {"ReturnValue": OBJECT})
            if not int(globals_fn.FunctionFlags) & 0x2000:
                raise RuntimeError("WillowGlobals getter is not static")
            fn(globals_cls, "GetGlobalsDefinition", {}, {"ReturnValue": OBJECT})
            globals_obj = self.cdo(globals_cls).GetWillowGlobals()
            if not b.is_a(globals_obj, "WillowGame.WillowGlobals"):
                raise RuntimeError("Native WillowGlobals unavailable")
            globals_definition = globals_obj.GetGlobalsDefinition()
            if not b.is_a(globals_definition, "WillowGame.GlobalsDefinition"):
                raise RuntimeError("Native grenade level globals unavailable")
            field = globals_definition.Class._find_prop("StandardGrenadeLevel")
            size = int(field.ElementSize)
            if not 0 < size <= 256:
                raise RuntimeError("Unsupported grenade level initialization extent")
            prop(globals_definition.Class, "StandardGrenadeLevel", "StructProperty", size, "AttributeInitializationData")
            init_cls = b.sdk.find_class("Engine.AttributeInitializationDefinition")
            init_fn = fn(init_cls, "EvaluateInitializationData", {
                "InitializationData": ("StructProperty", size, "AttributeInitializationData"),
                "ContextSource": OBJECT, "OptionalOverrideContextSource": OBJECT}, {"ReturnValue": FLOAT})
            if not int(init_fn.FunctionFlags) & 0x2000:
                raise RuntimeError("Grenade level evaluator is not static")
            level = self.cdo(init_cls).EvaluateInitializationData(
                InitializationData=globals_definition.StandardGrenadeLevel,
                ContextSource=pc, OptionalOverrideContextSource=None)
        if not math.isfinite(float(level)) or not 0 <= float(level) <= 10_000:
            raise RuntimeError("Invalid native projectile experience level")
        # Unreal's float->int assignment truncates; no guessed player-level or
        # grenade-mod damage formula, no mutation of LastProjectileDefinition.
        return cls, instigator, int(level), position, velocity

    def validate_actor(self, actor, cls, pawn, pc, position, cookie, initialized=False, definition=None):
        b = self.backend
        if (actor is None or not actor.Class._inherits(cls) or bool(actor.bDeleteMe) or str(actor.Tag) != cookie or
                self.address(actor.Instigator) != self.address(pawn) or
                self.address(actor.Owner) != self.address(pc)):
            raise RuntimeError("Spawn did not return the exact owned local projectile")
        observed_position = xyz(actor.Location)
        if distance(observed_position, position) > 1.0:
            raise RuntimeError(f"Hand spawn adjusted: requested={position}, observed={observed_position}; no teleport or ammo charge")
        if initialized and self.address(actor.GetProjectileDefinition()) != self.address(definition):
            raise RuntimeError("Native projectile definition initialization mismatch")

    def launch(self, pc, pawn, definition, command):
        b = self.backend
        cls, instigator, level, position, velocity = self.preflight(pc, pawn, definition, command)
        measured_velocity = velocity
        velocity = assisted_throw_velocity(measured_velocity)
        launch_speed = math.hypot(*velocity)
        token = int(command.token)
        # Retire BEFORE the first side effect. Persistent packets, exceptions
        # after consumption and nested ticks can never replay this token.
        b.last_dispatched = token
        b.last_retired = max(b.last_retired, token)
        b.detach_preview()  # A failed detach must not allocate a live grenade.
        actor = None
        consume_started = False
        cookie = f"BL1VRThrownGrenade_{token}_{uuid.uuid4().hex}"
        try:
            actor = instigator.Spawn(SpawnClass=cls, SpawnOwner=pc, SpawnTag=cookie,
                SpawnLocation=b.vector(position),
                SpawnRotation=b.sdk.make_struct("Core.Object.Rotator", Pitch=int(command.rotation[0]),
                    Yaw=int(command.rotation[1]), Roll=int(command.rotation[2])),
                ActorTemplate=None, bNoCollisionFail=False)
            if actor is None:
                raise RuntimeError("Engine rejected grenade spawn at the hand; no ammo spent")
            self.validate_actor(actor, cls, pawn, pc, position, cookie)
            actor.InitializeFromDefinition(InDefinition=definition, InExpLevel=level, CustomDamageTypeDefinition=None)
            self.validate_actor(actor, cls, pawn, pc, position, cookie, initialized=True, definition=definition)
            max_speed_before, max_speed_after = allow_owned_projectile_speed(actor, launch_speed)
            actor.InitWithVelocity(StartingVelocity=b.vector(velocity))
            self.validate_actor(actor, cls, pawn, pc, position, cookie, initialized=True, definition=definition)
            returned = actor.GetVelocity(ProjectileVelocity=b.vector((0, 0, 0)))
            if not isinstance(returned, tuple) or len(returned) != 2:
                raise RuntimeError("Unsupported native GetVelocity out convention")
            observed_velocity = xyz(returned[1])
            if not returned[0] or distance(observed_velocity, velocity) > max(1.0, distance(velocity, (0, 0, 0)) * .02):
                raise RuntimeError(f"Native hand velocity not confirmed: requested={velocity}, observed={observed_velocity}, queryOK={returned[0]}")
            # A callback during initialization may have changed equipment or
            # resource. Do not charge the new weapon/definition/pawn by accident.
            fresh_pawn, fresh_definition, _, available = b.current(pc)
            if (self.address(fresh_pawn) != self.address(pawn) or
                    self.address(fresh_definition) != self.address(definition) or not available or
                    self.address(pawn.Weapon) != int(command.weapon) or pc.IsPauseMenuPlaying()):
                raise RuntimeError("Player/equipment/resource changed during grenade initialization")
            latest = b.native.read()
            if int(latest.token) != token or int(latest.mode) != 2:
                raise RuntimeError("Physical release was cancelled/replaced before resource commit")
            consume_started = True
            pc.ConsumeProjectileResource(ProjectileDefinition=definition)
        except Exception:
            if consume_started:
                # The native call may already have charged. Do not refund,
                # destroy a possibly paid grenade or retry a second Spawn.
                b.quarantined = True
                b.sdk.logging.error(f"[PhysicalGrenades] Resource commit outcome uncertain: token={token}; "
                    "projectile retained, no retry/refund; restart backend before another throw")
            elif actor is not None:
                # Only the exact object returned by OUR one Spawn is eligible.
                # Never enumerate projectiles or touch AI, bullets or children.
                try:
                    if (not actor.Class._inherits(cls) or str(actor.Tag) != cookie or self.address(actor.Owner) != self.address(pc) or
                            self.address(actor.Instigator) != self.address(pawn)):
                        raise RuntimeError("Unconfirmed spawn ownership; refusing Destroy")
                    if not actor.bDeleteMe and not actor.Destroy():
                        raise RuntimeError("Native uncommitted projectile cleanup rejected")
                except Exception as cleanup:
                    b.quarantined = True
                    b.sdk.logging.error(f"[PhysicalGrenades] Uncommitted projectile quarantined: {cleanup}")
            raise
        b.native.ack(token, 3)
        b.cached = None  # Re-query actual resources before advertising another pickup.
        b.sdk.logging.info(f"[PhysicalGrenades] Hand projectile launched: token={token}, actor={actor._path_name()}, "
            f"definition={definition._path_name()}, level={level}, position={position}, velocity={velocity}; "
            f"measuredVelocity={measured_velocity}, speedGain={THROW_SPEED_MULTIPLIER}, launchSpeedUU={launch_speed:.2f}, "
            f"maxSpeedBefore={max_speed_before}, maxSpeedAfter={max_speed_after}; "
            "one Spawn at hand, native initialization/resource call; trajectory/pixels need in-game validation")
