"""Simulations only. Never loads a DLL, starts a game or changes UE state."""
import ast
from pathlib import Path
import threading
import unittest

from test_sdk_grenades import Sdk, NS, Obj, Meta, Function, prop
import sdk_pause_menu as pause


class Native:
    def __init__(self):
        self.states = []

    def pause_menu_heartbeat(self, identity, active):
        self.states.append((identity, active))


class PauseMenuTests(unittest.TestCase):
    def fixture(self, install=True):
        sdk, native = Sdk(), Native()
        sdk.menu_active = False
        sdk.pc.IsPauseMenuPlaying = lambda: sdk.menu_active
        sdk.pc.Class.fields["IsPauseMenuPlaying"] = Function("IsPauseMenuPlaying", returns=("BoolProperty", 4))
        cls = Meta("WillowGFxMenuPause", pause.MENU)
        sdk.classes[pause.MENU] = cls
        cls.fields["wpOwner"] = prop("wpOwner", "ObjectProperty", 8)
        cls.fields["Start"] = Function("Start", inputs=(("StartPaused", "BoolProperty", 4, None),), returns=("BoolProperty", 4))
        cls.fields["OnTick"], cls.fields["OnClose"] = Function("OnTick"), Function("OnClose")
        movie = Obj(cls, "LocalPauseMenu")
        movie.wpOwner = sdk.pc
        backend = pause.PauseMenuBackend(sdk, sdk.weak, native)
        if install:
            backend.install()
        return sdk, native, movie, backend

    def tick(self, sdk, backend):
        backend.player_tick(sdk.pc, None, None, None)

    def test_install_registers_only_read_only_post_hooks_without_engine_objects(self):
        sdk, native, movie, backend = self.fixture()
        self.assertEqual(sdk.events, [])
        self.assertEqual(set(backend.registered), {pause.TICK} | {pause.MENU + ":" + n for n in ("Start", "OnTick", "OnClose")})
        self.assertTrue(all(kind == sdk.hooks.Type.POST for _, kind, _ in sdk.callbacks))
        self.assertEqual(native.states, [])

    def test_movie_open_works_with_null_world_pauser_and_without_grenades_or_weapon(self):
        sdk, native, movie, backend = self.fixture()
        sdk.pc.Pawn.Weapon = None
        sdk.available = False
        self.assertIsNone(sdk.pc.Pawn.WorldInfo.Pauser)
        sdk.menu_active = True
        self.tick(sdk, backend)
        self.assertEqual(native.states[-1], ((sdk.pc.pointer, sdk.pc.Pawn.pointer), True))
        self.assertEqual(sdk.events, [])
        self.assertEqual(sdk.throw_count, 0)

    def test_on_tick_refreshes_open_movie_even_without_player_tick(self):
        sdk, native, movie, backend = self.fixture()
        sdk.menu_active = True
        for _ in range(5):
            backend.menu_event(movie, None, None, None)
        self.assertEqual(len(native.states), 5)
        self.assertTrue(all(active for _, active in native.states))

    def test_close_uses_actual_getter_instead_of_toggling_esc_or_forcing_false(self):
        sdk, native, movie, backend = self.fixture()
        sdk.menu_active = True
        backend.menu_event(movie, None, None, None)
        movie.wpOwner = None
        backend.menu_event(movie, None, None, None)
        self.assertTrue(native.states[-1][1], "closing callback prematurely forced gameplay")
        sdk.menu_active = False
        backend.menu_event(movie, None, None, None)
        self.assertFalse(native.states[-1][1])

    def test_unrelated_movie_cannot_use_cached_local_owner(self):
        sdk, native, movie, backend = self.fixture()
        sdk.menu_active = True
        backend.menu_event(movie, None, None, None)
        other = Obj(movie.Class, "OtherPauseMovie")
        other.wpOwner = None
        count = len(native.states)
        backend.menu_event(other, None, None, None)
        self.assertEqual(len(native.states), count)

    def test_remote_or_invalid_local_controller_does_not_publish_or_revoke(self):
        sdk, native, movie, backend = self.fixture()
        self.tick(sdk, backend)
        count = len(native.states)
        sdk.pc.Player = sdk.weapon
        self.tick(sdk, backend)
        self.assertEqual(len(native.states), count)
        sdk.pc.Player = None
        backend.menu_event(movie, None, None, None)
        self.assertEqual(len(native.states), count)

    def test_query_error_revokes_then_can_recover_on_next_tick(self):
        sdk, native, movie, backend = self.fixture()
        sdk.pc.IsPauseMenuPlaying = lambda: (_ for _ in ()).throw(RuntimeError("getter unavailable"))
        self.tick(sdk, backend)
        self.assertEqual(native.states[-1], ((0, 0), False))
        sdk.pc.IsPauseMenuPlaying = lambda: True
        self.tick(sdk, backend)
        self.assertTrue(native.states[-1][1])

    def test_wrong_return_convention_does_not_turn_tuple_into_pause(self):
        sdk, native, movie, backend = self.fixture()
        sdk.pc.IsPauseMenuPlaying = lambda: (False,)
        self.tick(sdk, backend)
        self.assertEqual(native.states[-1], ((0, 0), False))

    def test_bad_schema_is_rejected_before_hooks(self):
        sdk, native, movie, backend = self.fixture(install=False)
        sdk.pc.Class.fields["IsPauseMenuPlaying"].FunctionFlags |= 0x40
        with self.assertRaises(RuntimeError):
            backend.install()
        self.assertEqual(sdk.callbacks, {})

    def test_partial_registration_rolls_back_only_owned_hooks(self):
        sdk, native, movie, backend = self.fixture(install=False)
        original = sdk.hooks.add_hook
        sdk.hooks.add_hook = lambda path, *args: False if path.endswith(":OnClose") else original(path, *args)
        with self.assertRaises(RuntimeError):
            backend.install()
        self.assertEqual(sdk.callbacks, {})
        self.assertEqual(native.states[-1], ((0, 0), False))

    def test_worker_thread_cannot_query_unreal(self):
        sdk, native, movie, backend = self.fixture()
        self.tick(sdk, backend)
        count = len(native.states)
        backend.game_thread = threading.get_ident() + 1
        sdk.pc.IsPauseMenuPlaying = lambda: self.fail("Unreal getter invoked on wrong thread")
        self.tick(sdk, backend)
        self.assertEqual(len(native.states), count)

    def test_observer_has_no_engine_mutation_calls(self):
        tree = ast.parse(Path(pause.__file__).read_text())
        calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertTrue(calls.isdisjoint({"SetPause", "Pause", "ShowPauseMenu", "Start", "Close", "Spawn",
                                        "SetLocation", "ThrowGrenade", "ConsumeProjectileResource", "construct_object"}))


if __name__ == "__main__":
    unittest.main()
