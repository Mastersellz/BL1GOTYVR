"""Public-API simulation only: no real SDK/game, actor or resource is touched."""
import ast
import math
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

from test_sdk_grenades import Sdk, Native, Obj, Meta, Function, prop
import sdk_grenades as grenade
import sdk_grenade_launch as launch


class LaunchSdk(Sdk):
    def __init__(self):
        super().__init__()
        self.ammo = 8
        self.spawn_count = self.consume_count = self.destroy_count = 0
        self.spawn_ok = self.init_ok = self.velocity_ok = True
        self.commit_error = self.pause_menu = False
        self.adjust_spawn = self.bad_owner = self.bad_instigator = self.bad_cookie = False
        self.projectile_max_speed = 2000.0
        self.after_init = None
        self.projectiles = []
        for path in ("WillowGame.WillowWeaponPawn", "WillowGame.BloodwingDefinition",
                     "WillowGame.WillowGlobals", "WillowGame.GlobalsDefinition",
                     "Engine.AttributeInitializationDefinition"):
            self.classes[path] = Meta(path.rsplit(".", 1)[-1], path)
        for cls in self.classes.values():
            cls._get_address = lambda cls=cls: id(cls)
        cls = self.classes["WillowGame.WillowProjectile"]
        cls.ClassDefaultObject = Obj(cls, "Default__WillowProjectile")
        cls.ClassDefaultObject.GetPlayerProjectileLevel = lambda PC: 42
        cls.fields["GetPlayerProjectileLevel"] = Function("GetPlayerProjectileLevel",
            inputs=(("PC", "ObjectProperty", 8, None),), returns=("IntProperty", 4), flags=0x2400)
        self.pc.MODGrantedProjectileDefinition = self.definition
        self.pc.GetSpawnInstigator = lambda: self.pc.Pawn
        self.pc.IsPauseMenuPlaying = lambda: self.pause_menu
        self.pc.CanThrowGrenade = lambda ProjectileDefinition: self.available and self.ammo > 0
        self.pc.ConsumeProjectileResource = self.consume
        self.pc.Pawn.Spawn = self.spawn_at_hand
        self.definition.ProjectileClass = cls
        self.definition.Class.fields["ProjectileClass"] = prop("ProjectileClass", "ClassProperty", 8)
        for name, kind, size, structure in (("Owner", "ObjectProperty", 8, None),
                ("Tag", "NameProperty", 8, None),
                ("Instigator", "ObjectProperty", 8, None), ("Location", "StructProperty", 12, "Vector"),
                ("bDeleteMe", "BoolProperty", 4, None)):
            cls.fields[name] = prop(name, kind, size, structure=structure)
        cls.fields["MaxSpeed"] = prop("MaxSpeed", "FloatProperty", 4)
        cls.ClassDefaultObject.MaxSpeed = 2000.0
        cls.fields["Destroy"] = Function("Destroy", returns=("BoolProperty", 4))
        cls.fields["Destroyed"] = Function("Destroyed")
        cls.fields["Destroyed"]._get_address = lambda: id(cls.fields["Destroyed"])
        cls.fields["GetProjectileDefinition"] = Function("GetProjectileDefinition", returns=("ObjectProperty", 8))
        cls.fields["InitializeFromDefinition"] = Function("InitializeFromDefinition", inputs=(
            ("InDefinition", "ObjectProperty", 8, None), ("InExpLevel", "IntProperty", 4, None),
            ("CustomDamageTypeDefinition", "ObjectProperty", 8, None)))
        self.pc.Class.fields["IsPauseMenuPlaying"] = Function("IsPauseMenuPlaying", returns=("BoolProperty", 4))
        self.pc.Class.fields["GetSpawnInstigator"] = Function("GetSpawnInstigator", returns=("ObjectProperty", 8))
        self.pc.Class.fields["MODGrantedProjectileDefinition"] = prop("MODGrantedProjectileDefinition", "ObjectProperty", 8)
        self.pc.Class.fields["ConsumeProjectileResource"] = Function("ConsumeProjectileResource",
            inputs=(("ProjectileDefinition", "ObjectProperty", 8, None),))
        self.pc.Pawn.Class.fields["Spawn"] = Function("Spawn", inputs=(
            ("SpawnClass", "ClassProperty", 8, None), ("SpawnOwner", "ObjectProperty", 8, None),
            ("SpawnLocation", "StructProperty", 12, "Vector"), ("SpawnRotation", "StructProperty", 12, "Rotator"),
            ("ActorTemplate", "ObjectProperty", 8, None), ("bNoCollisionFail", "BoolProperty", 4, None)), returns=("ObjectProperty", 8))
        self.pc.Pawn.Class.fields["Spawn"].fields["SpawnTag"] = prop("SpawnTag", "NameProperty", 8, flags=0x90)
        self.pc.Pawn.Class.fields["Spawn"].ParamsSize += 8
        globals_cls = self.classes["WillowGame.WillowGlobals"]
        globals_cls.ClassDefaultObject = Obj(globals_cls, "Default__WillowGlobals")
        globals_obj = Obj(globals_cls, "WillowGlobals_0")
        globals_cls.ClassDefaultObject.GetWillowGlobals = lambda: globals_obj
        globals_cls.fields["GetWillowGlobals"] = Function("GetWillowGlobals", returns=("ObjectProperty", 8), flags=0x2400)
        globals_cls.fields["GetGlobalsDefinition"] = Function("GetGlobalsDefinition", returns=("ObjectProperty", 8))
        definition_cls = self.classes["WillowGame.GlobalsDefinition"]
        self.globals_def = Obj(definition_cls, "GlobalsDefinition_0")
        self.globals_def.StandardGrenadeLevel = NS(native_level=17.9)
        definition_cls.fields["StandardGrenadeLevel"] = prop("StandardGrenadeLevel", "StructProperty", 32, structure="AttributeInitializationData")
        globals_obj.GetGlobalsDefinition = lambda: self.globals_def
        init_cls = self.classes["Engine.AttributeInitializationDefinition"]
        init_cls.ClassDefaultObject = Obj(init_cls, "Default__AttributeInitializationDefinition")
        init_cls.fields["EvaluateInitializationData"] = Function("EvaluateInitializationData", inputs=(
            ("InitializationData", "StructProperty", 32, "AttributeInitializationData"),
            ("ContextSource", "ObjectProperty", 8, None), ("OptionalOverrideContextSource", "ObjectProperty", 8, None)), returns=("FloatProperty", 4), flags=0x2400)
        def evaluate(InitializationData, ContextSource, OptionalOverrideContextSource):
            assert ContextSource is self.pc and OptionalOverrideContextSource is None
            self.events.append("native_standard_grenade_level")
            return InitializationData.native_level
        init_cls.ClassDefaultObject.EvaluateInitializationData = evaluate

    def consume(self, ProjectileDefinition):
        assert ProjectileDefinition is self.definition
        self.events.append("consume_resource")
        self.consume_count += 1
        self.ammo -= 1
        if self.commit_error:
            raise RuntimeError("Native commit error after charging resource")

    def spawn_at_hand(self, **kwargs):
        self.spawn_count += 1
        self.events.append("spawn_at_hand")
        self.spawn_args = kwargs
        if not self.spawn_ok:
            return None
        assert kwargs["SpawnClass"] is self.definition.ProjectileClass
        assert kwargs["ActorTemplate"] is None and not kwargs["bNoCollisionFail"]
        actor = Obj(kwargs["SpawnClass"], f"PhysicalGrenade_{self.spawn_count}")
        actor.Owner = self.weapon if self.bad_owner else kwargs["SpawnOwner"]
        actor.Tag = "ForeignExistingGrenade" if self.bad_cookie else kwargs["SpawnTag"]
        actor.Instigator = self.weapon if self.bad_instigator else self.pc.Pawn
        actor.Location = NS(**vars(kwargs["SpawnLocation"]))
        if self.adjust_spawn:
            actor.Location.X += 50
        actor.bDeleteMe = False
        actor.MaxSpeed = self.projectile_max_speed
        actor.definition = None
        actor.velocity = NS(X=0., Y=0., Z=0.)
        def initialize(InDefinition, InExpLevel, CustomDamageTypeDefinition):
            self.events.append("initialize_from_definition")
            if not self.init_ok:
                raise RuntimeError("Native initialization failed")
            assert CustomDamageTypeDefinition is None
            actor.definition, actor.level = InDefinition, InExpLevel
            if self.after_init:
                self.after_init()
        actor.InitializeFromDefinition = initialize
        actor.GetProjectileDefinition = lambda: actor.definition
        def init_velocity(StartingVelocity):
            self.events.append("init_with_velocity")
            if self.velocity_ok:
                actor.velocity = StartingVelocity
        actor.InitWithVelocity = init_velocity
        actor.GetVelocity = lambda ProjectileVelocity: (True, actor.velocity)
        def destroy():
            self.events.append("destroy_uncommitted")
            self.destroy_count += 1
            actor.bDeleteMe = self.destroy_ok
            return self.destroy_ok
        actor.Destroy = destroy
        self.projectiles.append(actor)
        return actor


class PhysicalLaunchTests(unittest.TestCase):
    def fixture(self):
        sdk = LaunchSdk()
        native = Native(sdk)
        backend = grenade.GrenadeBackend(sdk, sdk.weak, native, lambda: sdk.clock)
        backend.install()
        native.command.mode = 1
        backend.tick(sdk.pc, None, None, None)
        self.assertEqual(native.acks[-1], (1, 1))
        return sdk, native, backend

    def release(self, sdk, native, backend):
        native.command.mode = 2
        backend.tick(sdk.pc, None, None, None)

    def test_spawn_origin_and_velocity_are_hand_values_before_resource_charge(self):
        sdk, native, backend = self.fixture()
        self.release(sdk, native, backend)
        self.assertFalse(sdk.errors, sdk.errors)
        self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.ammo), (1, 1, 7))
        actor = sdk.projectiles[0]
        self.assertEqual(launch.xyz(sdk.spawn_args["SpawnLocation"]), native.command.position)
        self.assertEqual(launch.xyz(actor.velocity), tuple(3 * value for value in native.command.velocity))
        self.assertEqual(actor.level, 42)
        self.assertEqual(native.acks[-1], (1, 3))
        order = [sdk.events.index(x) for x in ("detach", "spawn_at_hand", "initialize_from_definition", "init_with_velocity", "consume_resource")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(sdk.throw_count, 0, "Camera-origin native helper was used")

    def test_standard_grenade_level_uses_native_global_initialization_formula(self):
        sdk, native, backend = self.fixture()
        sdk.pc.MODGrantedProjectileDefinition = None
        self.release(sdk, native, backend)
        self.assertFalse(sdk.errors, sdk.errors)
        self.assertEqual(sdk.projectiles[0].level, 17)
        self.assertLess(sdk.events.index("native_standard_grenade_level"), sdk.events.index("spawn_at_hand"))

    def test_three_throws_and_persistent_packets_charge_once_per_token(self):
        sdk, native, backend = self.fixture()
        for token in (1, 2, 3):
            native.command.token = token
            native.command.mode = 1
            backend.tick(sdk.pc, None, None, None)
            self.release(sdk, native, backend)
            for _ in range(4):
                backend.tick(sdk.pc, None, None, None)
            self.assertEqual(native.acks[-1], (token, 3))
        self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.ammo), (3, 3, 5))
        self.assertFalse(backend.quarantined)

    def test_spawn_rejection_spends_nothing_and_never_retries_token(self):
        sdk, native, backend = self.fixture()
        sdk.spawn_ok = False
        self.release(sdk, native, backend)
        sdk.clock += 2
        self.release(sdk, native, backend)
        self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.ammo), (1, 0, 8))
        self.assertEqual(native.acks[-1], (1, 2))

    def test_adjusted_origin_bad_initialization_or_velocity_destroy_without_charge(self):
        for name in ("adjust_spawn", "init_ok", "velocity_ok"):
            with self.subTest(name=name):
                sdk, native, backend = self.fixture()
                setattr(sdk, name, name == "adjust_spawn")
                self.release(sdk, native, backend)
                self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.destroy_count), (1, 0, 1))
                self.assertEqual(sdk.ammo, 8)
                self.assertTrue(sdk.projectiles[0].bDeleteMe)

    def test_no_charge_or_spawn_when_release_conditions_changed(self):
        for mode in ("no_ammo", "definition", "weapon", "pause_menu", "pause_world", "client", "zero_velocity", "nan_velocity", "inf_position"):
            with self.subTest(mode=mode):
                sdk, native, backend = self.fixture()
                if mode == "no_ammo": sdk.ammo = 0
                if mode == "definition": sdk.pc.GetCurrentProjectileDefinition = lambda bHasMOD: (Obj(sdk.definition.Class, "OtherGrenade"), 0)
                if mode == "weapon": sdk.pc.Pawn.Weapon = sdk.pc
                if mode == "pause_menu": sdk.pause_menu = True
                if mode == "pause_world": sdk.pc.Pawn.WorldInfo.Pauser = sdk.pc
                if mode == "client": sdk.pc.Pawn.Role = 2
                if mode == "zero_velocity": native.command.velocity = (0, 0, 0)
                if mode == "nan_velocity": native.command.velocity = (float("nan"), 1, 1)
                if mode == "inf_position": native.command.position = (float("inf"), 1, 1)
                self.release(sdk, native, backend)
                self.assertEqual((sdk.spawn_count, sdk.consume_count), (0, 0))

    def test_changed_state_during_initialization_aborts_unpaid_projectile(self):
        for mode in ("weapon", "ammo", "pause_menu", "cancel", "new_token"):
            with self.subTest(mode=mode):
                sdk, native, backend = self.fixture()
                if mode == "weapon": sdk.after_init = lambda: setattr(sdk.pc.Pawn, "Weapon", sdk.pc)
                if mode == "ammo": sdk.after_init = lambda: setattr(sdk, "ammo", 0)
                if mode == "pause_menu": sdk.after_init = lambda: setattr(sdk, "pause_menu", True)
                if mode == "cancel": sdk.after_init = lambda: setattr(native.command, "mode", 0)
                if mode == "new_token": sdk.after_init = lambda: setattr(native.command, "token", 2)
                self.release(sdk, native, backend)
                self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.destroy_count), (1, 0, 1))

    def test_level_helpers_must_be_static_and_preflighted_before_spawn(self):
        sdk, native, backend = self.fixture()
        sdk.definition.ProjectileClass.fields["GetPlayerProjectileLevel"].FunctionFlags &= ~0x2000
        self.release(sdk, native, backend)
        self.assertEqual((sdk.spawn_count, sdk.consume_count), (0, 0))

    def test_schema_mismatch_never_allocates_live_actor(self):
        for name in ("Spawn", "Destroy", "Destroyed", "InitWithVelocity", "GetVelocity", "ConsumeProjectileResource"):
            with self.subTest(name=name):
                sdk, native, backend = self.fixture()
                cls = sdk.pc.Pawn.Class if name == "Spawn" else sdk.pc.Class if name == "ConsumeProjectileResource" else sdk.definition.ProjectileClass
                cls.fields.pop(name)
                self.release(sdk, native, backend)
                self.assertEqual((sdk.spawn_count, sdk.consume_count), (0, 0))

    def test_cleanup_failure_quarantines_no_charge_or_retry(self):
        sdk, native, backend = self.fixture()
        sdk.init_ok = sdk.destroy_ok = False
        self.release(sdk, native, backend)
        self.assertTrue(backend.quarantined)
        self.assertEqual((sdk.spawn_count, sdk.consume_count), (1, 0))
        sdk.clock += 2
        self.release(sdk, native, backend)
        self.assertEqual(sdk.spawn_count, 1)

    def test_unconfirmed_ownership_never_mutates_or_destroys_another_actor(self):
        for name in ("bad_owner", "bad_instigator", "bad_cookie"):
            with self.subTest(name=name):
                sdk, native, backend = self.fixture()
                setattr(sdk, name, True)
                self.release(sdk, native, backend)
                self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.destroy_count), (1, 0, 0))
                self.assertTrue(backend.quarantined)

    def test_ambiguous_commit_retains_paid_actor_and_never_refunds_or_retries(self):
        sdk, native, backend = self.fixture()
        sdk.commit_error = True
        self.release(sdk, native, backend)
        self.assertEqual((sdk.spawn_count, sdk.consume_count, sdk.destroy_count, sdk.ammo), (1, 1, 0, 7))
        self.assertTrue(backend.quarantined)
        sdk.clock += 2
        self.release(sdk, native, backend)
        self.assertEqual((sdk.spawn_count, sdk.consume_count), (1, 1))

    def test_return_to_pouch_or_cancel_never_spawns(self):
        sdk, native, backend = self.fixture()
        native.command.mode = 0
        backend.tick(sdk.pc, None, None, None)
        self.assertEqual((sdk.spawn_count, sdk.consume_count), (0, 0))

    def test_last_projectile_definition_is_not_overwritten(self):
        sdk, native, backend = self.fixture()
        sdk.pc.LastProjectileDefinition = sdk.weapon
        self.release(sdk, native, backend)
        self.assertIs(sdk.pc.LastProjectileDefinition, sdk.weapon)

    def test_no_teleport_animation_spawn_current_or_extra_spawn_in_launcher(self):
        tree = ast.parse(Path(launch.__file__).read_text(encoding="utf-8"))
        calls = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        self.assertEqual(calls.count("Spawn"), 1)
        self.assertEqual(calls.count("ConsumeProjectileResource"), 1)
        self.assertFalse(set(calls) & {"SetLocation", "SetVelocity", "ThrowGrenade", "Behavior_SpawnCurrentProjectile", "find_all"})

    def test_assistance_preserves_force_ratio_and_direction_without_fixed_lob(self):
        for direction in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1), (1, -2, 3)):
            gentle = tuple(100.0 * value for value in direction)
            strong = tuple(2 * value for value in gentle)
            boosted_gentle = launch.assisted_throw_velocity(gentle)
            boosted_strong = launch.assisted_throw_velocity(strong)
            self.assertEqual(boosted_gentle, tuple(3 * value for value in gentle))
            self.assertEqual(boosted_strong, tuple(2 * value for value in boosted_gentle))

    def test_observed_three_throws_get_proportional_gain(self):
        observed = ((-272.358642578125, -137.44412231445312, -40.264923095703125),
                    (-408.3163757324219, -293.7901916503906, 78.5117416381836),
                    (-216.6107177734375, -55.675010681152344, 240.2581024169922))
        for velocity in observed:
            self.assertAlmostEqual(math.hypot(*launch.assisted_throw_velocity(velocity)), 3 * math.hypot(*velocity))

    def test_assisted_speed_is_bounded_without_changing_direction(self):
        velocity = (3000.0, -4000.0, 0.0)
        boosted = launch.assisted_throw_velocity(velocity)
        self.assertAlmostEqual(math.hypot(*boosted), 4000.0)
        self.assertAlmostEqual(boosted[0] / boosted[1], velocity[0] / velocity[1])
        self.assertEqual(boosted[2], 0.0)

    def test_invalid_or_stationary_velocity_is_not_resurrected(self):
        for velocity in ((0, 0, 0), (float("nan"), 0, 1), (float("inf"), 1, 1), (1, 2)):
            with self.subTest(velocity=velocity), self.assertRaises(RuntimeError):
                launch.assisted_throw_velocity(velocity)

    def test_native_cap_is_raised_only_on_owned_actor_when_needed(self):
        sdk, native, backend = self.fixture()
        native.command.velocity = (0.0, 1000.0, 0.0)
        sdk.projectile_max_speed = 500.0
        self.release(sdk, native, backend)
        self.assertFalse(sdk.errors, sdk.errors)
        self.assertEqual(sdk.projectiles[0].MaxSpeed, 3000.0)
        self.assertEqual(launch.xyz(sdk.projectiles[0].velocity), (0.0, 3000.0, 0.0))
        self.assertEqual(sdk.definition.ProjectileClass.ClassDefaultObject.MaxSpeed, 2000.0)
        self.assertEqual(sdk.consume_count, 1)
        self.assertTrue(any("speedGain=3.0" in line and "maxSpeedBefore=500.0" in line for line in sdk.notices))

    def test_higher_or_nonpositive_native_caps_are_not_overwritten(self):
        for maximum in (9000.0, 0.0, -1.0):
            with self.subTest(maximum=maximum):
                sdk, native, backend = self.fixture()
                sdk.projectile_max_speed = maximum
                self.release(sdk, native, backend)
                self.assertFalse(sdk.errors, sdk.errors)
                self.assertEqual(sdk.projectiles[0].MaxSpeed, maximum)

    def test_invalid_native_cap_aborts_without_spending_or_retry(self):
        sdk, native, backend = self.fixture()
        sdk.projectile_max_speed = float("nan")
        self.release(sdk, native, backend)
        self.assertEqual((sdk.spawn_count, sdk.destroy_count, sdk.consume_count, sdk.ammo), (1, 1, 0, 8))
        self.assertNotIn("init_with_velocity", sdk.events)

    def test_missing_native_cap_schema_fails_before_spawn(self):
        sdk, native, backend = self.fixture()
        sdk.definition.ProjectileClass.fields.pop("MaxSpeed")
        self.release(sdk, native, backend)
        self.assertEqual((sdk.spawn_count, sdk.consume_count), (0, 0))


if __name__ == "__main__":
    unittest.main()
