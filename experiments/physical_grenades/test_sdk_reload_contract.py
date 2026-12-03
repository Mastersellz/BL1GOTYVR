"""Manual-only registration/fault contract using fake hooks, never a game process."""
import threading
import unittest
import hashlib
from pathlib import Path
import re
from unittest.mock import patch

import sdk_grenades as grenade
from test_sdk_grenades import Native, Obj, Sdk


class ReloadContractTests(unittest.TestCase):
    def fixture(self, install=True):
        sdk = Sdk()
        native = Native(sdk)
        backend = grenade.GrenadeBackend(sdk, sdk.weak, native, lambda: sdk.clock)
        if install:
            backend.install()
            backend.game_thread = threading.get_ident()
            backend.reload_tick(sdk.pc)
        return sdk, native, backend

    def test_success_without_registered_callback_never_publishes_ready(self):
        sdk, native, backend = self.fixture(install=False)
        add = sdk.hooks.add_hook
        sdk.hooks.add_hook = lambda path, *args: True if path.endswith(":BeginReload") else add(path, *args)
        backend.install()
        backend.reload_tick(sdk.pc)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertEqual(backend.reload_hooks, [])
        self.assertTrue(backend.reload_fault)

    def test_lost_registration_revokes_ready_but_surviving_hook_still_blocks(self):
        for name in ("StartReload", "BeginReload"):
            with self.subTest(name=name):
                sdk, native, backend = self.fixture()
                sdk.hooks.remove_hook("WillowGame.WillowWeapon:" + name, sdk.hooks.Type.PRE, backend.id)
                backend.reload_tick(sdk.pc)
                self.assertEqual(native.reload_heartbeats[-1], (0, False))
                self.assertIs(backend.reload_pre(sdk.weapon, None, None, None), sdk.hooks.Block)

    def test_registration_query_fault_revokes_ready(self):
        sdk, native, backend = self.fixture()
        def fail(*args):
            raise RuntimeError("hook inventory unavailable")
        sdk.hooks.has_hook = fail
        backend.reload_tick(sdk.pc)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertTrue(backend.reload_fault)
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, None), sdk.hooks.Block)

    def test_failed_install_cleanup_cannot_leave_apparent_full_coverage(self):
        sdk, native, backend = self.fixture(install=False)
        info = sdk.logging.info
        def fail_notice(message):
            if "SDK guard installed" in message:
                raise RuntimeError("notice unavailable")
            info(message)
        def fail_remove(*args):
            raise RuntimeError("remove unavailable")
        sdk.logging.info = fail_notice
        sdk.hooks.remove_hook = fail_remove
        backend.install()
        backend.reload_tick(sdk.pc)
        self.assertTrue(backend.reload_fault)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))

    def test_failed_install_reporting_and_heartbeat_cannot_abort_tick_installation(self):
        sdk, native, backend = self.fixture(install=False)
        sdk.weapon.Class.fields.pop("BeginReload")
        def fail(*args):
            raise RuntimeError("reporting unavailable")
        native.reload_heartbeat = fail
        sdk.logging.error = fail
        backend.install()
        self.assertTrue(backend.reload_fault)
        self.assertEqual(backend.reload_hooks, [])
        self.assertIn((grenade.TICK, sdk.hooks.Type.POST, backend.id), sdk.callbacks)

    def test_cleanup_attempts_all_owned_hooks_and_preserves_unrelated_callbacks(self):
        sdk, native, backend = self.fixture(install=False)
        foreign = ("WillowGame.WillowWeapon:StartReload", sdk.hooks.Type.PRE, "OtherMod")
        sdk.callbacks[foreign] = object()
        remove = sdk.hooks.remove_hook
        attempted = []
        def remove_one_failure(path, *args):
            attempted.append(path)
            if path.endswith(":StartReload"):
                raise RuntimeError("first removal unavailable")
            remove(path, *args)
        def fail_notice(message):
            if "SDK guard installed" in message:
                raise RuntimeError("notice unavailable")
        sdk.hooks.remove_hook = remove_one_failure
        sdk.logging.info = fail_notice
        backend.install()
        self.assertEqual(attempted, ["WillowGame.WillowWeapon:StartReload", "WillowGame.WillowWeapon:BeginReload"])
        self.assertIn(foreign, sdk.callbacks)
        self.assertTrue(backend.reload_fault)
        self.assertEqual(backend.reload_hooks, ["WillowGame.WillowWeapon:StartReload"])
        backend.game_thread = threading.get_ident()
        backend.reload_tick(sdk.pc)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, None), sdk.hooks.Block)

    def test_readiness_heartbeat_failure_latches_fault_after_bridge_recovery(self):
        sdk, native, backend = self.fixture()
        heartbeat = native.reload_heartbeat
        def fail_ready(weapon, ready):
            if ready:
                raise RuntimeError("readiness rejected")
            heartbeat(weapon, ready)
        native.reload_heartbeat = fail_ready
        backend.reload_tick(sdk.pc)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertTrue(backend.reload_fault)
        native.reload_heartbeat = heartbeat
        backend.reload_tick(sdk.pc)
        self.assertEqual(native.reload_heartbeats[-1], (0, False))
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, None), sdk.hooks.Block)

    def test_readiness_query_heartbeat_and_reporting_faults_do_not_escape_guard(self):
        sdk, native, backend = self.fixture()
        def fail(*args):
            raise RuntimeError("guard services unavailable")
        sdk.hooks.has_hook = fail
        native.reload_heartbeat = fail
        sdk.logging.error = fail
        backend.reload_tick(sdk.pc)
        self.assertTrue(backend.reload_fault)
        self.assertIs(backend.reload_pre(sdk.weapon, None, None, None), sdk.hooks.Block)

    def test_foreign_same_identifier_is_not_removed_on_install_failure(self):
        sdk, native, backend = self.fixture(install=False)
        key = ("WillowGame.WillowWeapon:BeginReload", sdk.hooks.Type.PRE, backend.id)
        callback = object()
        sdk.callbacks[key] = callback
        backend.install()
        self.assertIs(sdk.callbacks[key], callback)
        self.assertEqual(backend.reload_hooks, [])
        self.assertEqual(native.reload_heartbeats[-1], (0, False))

    def test_npc_and_unequipped_weapon_never_query_native_policy(self):
        sdk, native, backend = self.fixture()
        calls = []
        native.block_reload = lambda weapon: calls.append(weapon) or True
        for name in ("NpcWeapon", "DroppedWeapon", "OldEquippedWeapon"):
            with self.subTest(name=name):
                weapon = Obj(sdk.weapon.Class, name)
                self.assertIsNone(backend.reload_pre(weapon, None, None, None))
        self.assertEqual(calls, [])

    def test_expired_local_reference_does_not_block_an_actor(self):
        sdk, native, backend = self.fixture()
        backend.reload_pc = lambda: None
        self.assertIsNone(backend.reload_pre(sdk.weapon, None, None, None))

    def test_other_thread_does_not_block_without_local_verification(self):
        sdk, native, backend = self.fixture()
        with patch.object(grenade.threading, "get_ident", return_value=backend.game_thread + 1):
            self.assertIsNone(backend.reload_pre(sdk.weapon, None, None, None))

    def test_native_false_remains_explicit_contract_decision_not_sdk_override(self):
        sdk, native, backend = self.fixture()
        native.allow_block = False
        self.assertIsNone(backend.reload_pre(sdk.weapon, None, None, None))
        self.assertFalse(backend.reload_fault)

    def test_every_registered_entry_blocks_even_when_arguments_are_forced(self):
        sdk, native, backend = self.fixture()
        for path in backend.reload_hooks:
            with self.subTest(path=path):
                callback = sdk.callbacks[(path, sdk.hooks.Type.PRE, backend.id)]
                for fire_mode in (0, 1, 255):
                    self.assertIs(callback(sdk.weapon, {"FireModeNum": fire_mode}, None, None), sdk.hooks.Block)

    def test_non_guard_sdk_source_is_byte_identical_to_wip_baseline(self):
        source = Path(grenade.__file__).read_bytes()
        outside_guard = re.sub(rb"    def (?:install_reload_guard|reload_tick|reload_pre)\(.*?(?=    def )", b"", source, flags=re.S)
        self.assertEqual(hashlib.sha256(outside_guard).hexdigest(),
                         "6f9b8ccd60ab88c677db2b191038e672de020b2fd5bfd74c5272c88d2c911911")

    def test_native_direct_refill_source_does_not_route_through_entry_guards(self):
        # Source-bound isolation only, NOT a runtime refill or an engine call graph.
        root = Path(__file__).resolve().parents[2]
        source = (root / "src/input/WeaponAimSystem.cpp").read_text(encoding="utf-8-sig")
        refill = source.split("bool WeaponAimSystem::RefillEquippedWeaponClip() {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("WriteMem(", refill)
        for forbidden in ("StartReload", "BeginReload", "ShouldSuppressVanillaReload", "ShouldBlockLauncherReload", "ProcessEvent"):
            self.assertNotIn(forbidden, refill)


if __name__ == "__main__":
    unittest.main()
