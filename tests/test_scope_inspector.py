"""Synthetic-memory tests only: no game, process handles, INI or runtime."""

import contextlib
import importlib.util
import io
import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "scope_inspector", Path(__file__).resolve().parents[1] / "tools" / "inspect_ue3_scopes.py"
)
scope = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scope)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import inspect_ue3_scope_details as details
    import inspect_ue3_capture_api as capture_api
    import inspect_ue3_scope_session as session_reader
    import inspect_ue3_capture_defaults as defaults_reader
    import analyze_ue3_scope_disposal as disposal_analysis
finally:
    sys.path.pop(0)


class Memory:
    def __init__(self):
        self.data = bytearray(0x200000)
        self.next_object = 0x40000
        self.names = []
        self.objects = []
        self.meta = self.object("Class", 0)
        self.pack(self.meta + 0x50, "<Q", self.meta)
        self.types = {name: self.object(name, self.meta) for name in
                      ("ObjectProperty", "FloatProperty", "ByteProperty")}
        self.controller_class = self.object("WillowPlayerController", self.meta)
        self.pawn_class = self.object("WillowPawn", self.meta)
        self.weapon_class = self.object("WillowWeapon", self.meta)
        self.prop(self.controller_class, "Pawn", "ObjectProperty", 0x200, 8)
        self.prop(self.pawn_class, "Controller", "ObjectProperty", 0x200, 8)
        self.prop(self.pawn_class, "Weapon", "ObjectProperty", 0x208, 8)
        self.prop(self.weapon_class, "Owner", "ObjectProperty", 0x200, 8)
        self.prop(self.weapon_class, "ZoomState", "ByteProperty", 0x581, 1)
        self.prop(self.weapon_class, "ZoomedFOV", "FloatProperty", 0x654, 4)
        self.controller = self.object("WillowPlayerController", self.controller_class, number=1)
        self.pawn = self.object("WillowPawn", self.pawn_class, number=1)
        self.weapon = self.object("Weapon", self.weapon_class, number=1)
        self.pack(self.controller + 0x200, "<Q", self.pawn)
        self.pack(self.pawn + 0x200, "<Q", self.controller)
        self.pack(self.pawn + 0x208, "<Q", self.weapon)
        self.pack(self.weapon + 0x200, "<Q", self.pawn)
        self.pack(self.weapon + 0x581, "<B", 0)
        self.pack(self.weapon + 0x654, "<f", 18.5)
        self.finish()

    def read(self, address, size):
        if address < 0x10000 or address + size > len(self.data):
            return None
        return bytes(self.data[address:address + size])

    def pack(self, address, fmt, *values):
        struct.pack_into(fmt, self.data, address, *values)

    def object(self, name, cls, number=0):
        if name not in self.names:
            self.names.append(name)
        obj = self.next_object
        self.next_object += 0x2000
        self.objects.append(obj)
        self.pack(obj + 0x48, "<ii", self.names.index(name), number)
        self.pack(obj + 0x50, "<Q", cls)
        return obj

    def prop(self, owner, name, kind, offset, size):
        obj = self.object(name, self.types[kind])
        self.pack(obj + 0x40, "<Q", owner)
        self.pack(obj + 0x68, "<ii", 1, size)
        self.pack(obj + 0x8C, "<i", offset)
        old = struct.unpack("<Q", self.read(owner + 0xB0, 8))[0]
        self.pack(obj + 0x90, "<Q", old)
        self.pack(owner + 0xB0, "<Q", obj)
        return obj

    def finish(self):
        for index, name in enumerate(self.names):
            entry = 0x18000 + index * 0x100
            self.pack(0x13000 + index * 8, "<Q", entry)
            raw = name.encode("ascii") + b"\0"
            self.data[entry + 0x14:entry + 0x14 + len(raw)] = raw
        for index, obj in enumerate(self.objects):
            self.pack(0x15000 + index * 8, "<Q", obj)
        self.pack(0x11000, "<Qii", 0x13000, len(self.names), len(self.names))
        self.pack(0x12000, "<Qii", 0x15000, len(self.objects), len(self.objects))

    def reflection(self):
        return scope.Reflection(self.read, 0x11000, 0x12000)


class CaptureDefaultsTests(unittest.TestCase):
    def fixture(self):
        mem = Memory()
        package = mem.object("Engine", mem.meta)
        cls = mem.object("TextureRenderTarget2D", mem.meta)
        mem.pack(cls + 0x40, "<Q", package)
        mem.types["BoolProperty"] = mem.object("BoolProperty", mem.meta)
        prop = mem.prop(cls, "bOnlyRenderOnce", "BoolProperty", 0x200, 4)
        obj = mem.object("Default__TextureRenderTarget2D", cls)
        mem.pack(obj + 0x40, "<Q", package)
        mem.pack(obj + 0x200, "<I", 0x100)
        mem.finish()
        return mem, cls, obj, prop

    def test_raw_bool_is_retained_without_inferred_mask(self):
        mem, _, _, prop = self.fixture()
        report = defaults_reader.collect(mem.reflection(), (mem.controller, mem.pawn, mem.weapon))
        entry = next(e for e in report["templates"] if e["status"] == "observed")
        field = entry["fields"][0]
        self.assertEqual(field["raw_hex"], "00010000")
        self.assertNotIn("value", field)
        self.assertEqual(field["descriptor_tail_hex"], mem.read(prop + 0x98, 0x58).hex())

    def test_duplicate_default_is_not_selected(self):
        mem, cls, _, _ = self.fixture()
        duplicate = mem.object("Default__TextureRenderTarget2D", cls)
        mem.pack(duplicate + 0x40, "<Q", struct.unpack("<Q", mem.read(cls + 0x40, 8))[0])
        mem.finish()
        report = defaults_reader.collect(mem.reflection(), (mem.controller, mem.pawn, mem.weapon))
        entry = next(e for e in report["templates"] if e["requested"] == "Engine.TextureRenderTarget2D")
        self.assertEqual(entry["status"], "ambiguous")
        self.assertNotIn("fields", entry)

    def test_stale_identity_rejected(self):
        mem, _, _, _ = self.fixture()
        with self.assertRaises(ValueError):
            defaults_reader.collect(mem.reflection(), (mem.controller, mem.pawn, 0))

    def test_wrong_class_path_does_not_bind_by_leaf_name(self):
        mem, cls, _, _ = self.fixture()
        mem.pack(cls + 0x40, "<Q", 0)
        report = defaults_reader.collect(mem.reflection(), (mem.controller, mem.pawn, mem.weapon))
        self.assertTrue(all(e["status"] == "not_found" for e in report["templates"]))


class OfflineDisposalTests(unittest.TestCase):
    def report(self):
        fields = []
        for name, mask in (("bStatic", 2), ("bNoDelete", 8)):
            tail = bytearray(0x58)
            struct.pack_into("<I", tail, 0x20, mask)
            fields.append({"name": name, "type": "BoolProperty", "owner": "Actor", "size": 4,
                           "dimension": 1, "offset": 244, "raw_hex": "08500441",
                           "descriptor_tail_offset": 0x98, "descriptor_tail_hex": tail.hex()})
        return {"mode": "live-read-only-capture-defaults", "live": {"templates": [{
            "requested": "Engine.SceneCapture2DActor", "status": "observed",
            "object": {"path": "Engine.Default__SceneCapture2DActor"}, "fields": fields}]}}

    def test_shared_word_uses_distinct_validated_masks(self):
        fields = disposal_analysis.derive_flags(self.report(), 0xB8)
        self.assertFalse(fields[0]["historical_value_derived"])
        self.assertTrue(fields[1]["historical_value_derived"])
        self.assertEqual(fields[1]["mask"], "0x8")

    def test_missing_or_multibit_mask_is_rejected(self):
        for mask in (0, 3):
            report = self.report()
            field = report["live"]["templates"][0]["fields"][0]
            tail = bytearray.fromhex(field["descriptor_tail_hex"])
            struct.pack_into("<I", tail, 0x20, mask)
            field["descriptor_tail_hex"] = tail.hex()
            with self.assertRaises(ValueError):
                disposal_analysis.derive_flags(report, 0xB8)

    def test_descriptor_read_must_stay_in_retained_extent(self):
        with self.assertRaises(ValueError):
            disposal_analysis.derive_flags(self.report(), 0xF0)

    def test_ambiguous_disposal_field_is_not_selected(self):
        report = self.report()
        fields = report["live"]["templates"][0]["fields"]
        fields.append(dict(fields[0]))
        with self.assertRaises(ValueError):
            disposal_analysis.derive_flags(report, 0xB8)

    def test_wrong_report_kind_is_not_decoded(self):
        report = self.report()
        report["mode"] = "unvalidated"
        with self.assertRaises(ValueError):
            disposal_analysis.derive_flags(report, 0xB8)


class ScopeInspectorTests(unittest.TestCase):
    def test_log_is_historical_and_last_candidate_wins(self):
        report = scope.log_inventory(
            "GNames candidate at 11000: count=30\nGNames candidate at 21000: count=31\n"
            "[WeaponProps] WillowWeapon.ZoomState type=ByteProperty offset=+0x581 size=1\n"
            "[WeaponProps] WillowWeapon.ZoomState type=ByteProperty offset=+0x582 size=1\n"
            "[WeaponProps] WillowWeapon.Clip type=IntProperty offset=+0x500 size=4\n"
            "[Input] Weapon aim profile active: key=123 name=sniper_mesh character=roland\n"
        )
        self.assertEqual(report["array_addresses_from_log"]["GNames"], 0x21000)
        self.assertEqual(len(report["historical_properties"]), 1)
        self.assertEqual(report["historical_properties"][0]["offset"], 0x582)
        self.assertEqual(report["historical_weapon_mesh_names"], ["sniper_mesh"])
        self.assertIn("historical", report["limitations"][0])

    def test_validated_identity_and_typed_samples(self):
        mem = Memory()
        reflection = mem.reflection()
        self.assertEqual(reflection.identity(mem.controller), (mem.controller, mem.pawn, mem.weapon))
        values = {p["name"]: p["value"] for p in reflection.sample_weapon(mem.weapon)}
        self.assertEqual(values, {"ZoomedFOV": 18.5, "ZoomState": 0})

    def test_ownership_mismatch_is_rejected(self):
        mem = Memory()
        mem.pack(mem.weapon + 0x200, "<Q", mem.controller)
        with self.assertRaisesRegex(ValueError, "ownership mismatch"):
            mem.reflection().identity(mem.controller)

    def test_script_struct_schema_is_read_without_guessing_its_value_pointer(self):
        mem = Memory()
        struct_class = mem.object("ScriptStruct", mem.meta)
        definition = mem.object("WeaponDefinitionData", struct_class)
        mem.prop(definition, "SightPartDefinition", "ObjectProperty", 0x38, 8)
        mem.finish()
        report = scope.live_inventory(mem, {"GNames": 0x11000, "GObjects": 0x12000})
        record = next(s for s in report["schema_object_candidates"] if s["name"] == "WeaponDefinitionData")
        self.assertEqual(record["relevant_properties"][0]["name"], "SightPartDefinition")
        self.assertNotIn("value", record["relevant_properties"][0])

    def test_missing_log_bindings_fail_before_memory_access(self):
        mem = mock.Mock()
        with self.assertRaisesRegex(ValueError, "lacks validated"):
            scope.live_inventory(mem, {})
        mem.read.assert_not_called()

    def test_stale_pointer_and_default_object_are_rejected(self):
        mem = Memory()
        with self.assertRaisesRegex(ValueError, "GObjects"):
            mem.reflection().object_name(0x190000)
        default = mem.object("Default__WillowPawn", mem.pawn_class)
        mem.pack(mem.controller + 0x200, "<Q", default)
        mem.finish()
        with self.assertRaisesRegex(ValueError, "Invalid live Pawn"):
            mem.reflection().identity(mem.controller)

    def test_ambiguous_binding_is_rejected(self):
        mem = Memory()
        mem.prop(mem.pawn_class, "Weapon", "ObjectProperty", 0x218, 8)
        mem.finish()
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            mem.reflection().identity(mem.controller)

    def test_cycles_and_corrupt_headers_are_rejected(self):
        mem = Memory()
        mem.pack(mem.weapon_class + 0x78, "<Q", mem.weapon_class)
        with self.assertRaisesRegex(ValueError, "cyclic"):
            mem.reflection().identity(mem.controller)
        mem.pack(0x11000, "<Qii", 0x13000, 5, 4)
        with self.assertRaisesRegex(ValueError, "array header"):
            mem.reflection()

    def test_nonfinite_value_does_not_produce_invalid_json(self):
        mem = Memory()
        mem.pack(mem.weapon + 0x654, "<f", math.nan)
        result = mem.reflection().sample_weapon(mem.weapon)
        self.assertIsNone(next(p for p in result if p["name"] == "ZoomedFOV")["value"])
        json.dumps(result, allow_nan=False)

    def test_identity_change_during_sampling_is_rejected(self):
        mem = Memory()
        original = scope.Reflection.sample_weapon

        def change_identity(reflection, weapon):
            result = original(reflection, weapon)
            mem.pack(mem.pawn + 0x208, "<Q", 0)
            return result

        with mock.patch.object(scope.Reflection, "sample_weapon", change_identity):
            with self.assertRaises(ValueError):
                scope.live_inventory(mem, {"GNames": 0x11000, "GObjects": 0x12000})

    def test_missing_identity_is_reported_not_guessed(self):
        mem = Memory()
        mem.pack(mem.weapon + 0x200, "<Q", mem.controller)
        report = scope.live_inventory(mem, {"GNames": 0x11000, "GObjects": 0x12000})
        self.assertIsNone(report["sampled_weapon"])
        self.assertIn("selection_error", report)

    def test_offline_never_opens_process_or_overwrites_output(self):
        with tempfile.TemporaryDirectory() as directory:
            log, output = Path(directory) / "mod.log", Path(directory) / "scope.json"
            log.write_text("no arrays found\n", encoding="utf-8")
            with mock.patch.object(scope, "WindowsReader", side_effect=AssertionError("must stay offline")):
                with contextlib.redirect_stdout(io.StringIO()):
                    scope.main(["--log", str(log), "--output", str(output)])
                self.assertEqual(json.loads(output.read_text())["mode"], "offline-log")
                before = output.read_bytes()
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    scope.main(["--log", str(log), "--output", str(output)])
                self.assertEqual(output.read_bytes(), before)


class ScopeDetailTests(unittest.TestCase):
    def setup_definition(self):
        mem = Memory()
        mem.types["StructProperty"] = mem.object("StructProperty", mem.meta)
        mem.types["NameProperty"] = mem.object("NameProperty", mem.meta)
        struct_class = mem.object("ScriptStruct", mem.meta)
        definition = mem.object("WeaponDefinitionData", struct_class)
        mem.prop(definition, "SightPartDefinition", "ObjectProperty", 60, 8)
        descriptor = mem.prop(mem.weapon_class, "DefinitionData", "StructProperty", 0x808, 116)
        mem.pack(descriptor + 0xB8, "<Q", definition)
        part_class = mem.object("WeaponPartDefinition", mem.meta)
        sight = mem.object("sight4", part_class)
        mem.pack(mem.weapon + 0x808 + 60, "<Q", sight)
        mem.finish()
        return mem, descriptor, definition, sight

    def test_follow_sight_only_via_unique_bounded_struct_descriptor(self):
        mem, descriptor, definition, sight = self.setup_definition()
        record = details.inline_definition(mem.reflection(), mem.weapon)
        self.assertEqual(record["descriptor_reference_offset"], 0xB8)
        field = next(f for f in record["fields"] if f["name"] == "SightPartDefinition")
        self.assertEqual(field["value"]["address"], hex(sight))
        self.assertEqual(field["value"]["path"], "sight4")

    def test_duplicate_struct_reference_is_rejected(self):
        mem, descriptor, definition, sight = self.setup_definition()
        mem.pack(descriptor + 0xC0, "<Q", definition)
        with self.assertRaisesRegex(ValueError, "unique"):
            details.inline_definition(mem.reflection(), mem.weapon)

    def test_out_of_bounds_inline_member_is_rejected(self):
        mem, descriptor, definition, sight = self.setup_definition()
        prop = mem.prop(definition, "OtherPart", "ObjectProperty", 112, 8)
        mem.finish()
        with self.assertRaisesRegex(ValueError, "exceeds"):
            details.inline_definition(mem.reflection(), mem.weapon)

    def test_twelve_floats_are_not_assumed_to_be_a_vector(self):
        mem, descriptor, definition, sight = self.setup_definition()
        reflection = mem.reflection()
        prop = next(p for p in reflection.properties(mem.weapon_class) if p["name"] == "DefinitionData")
        wrong = dict(prop, size=12)
        with self.assertRaisesRegex(ValueError, "unique"):
            details.decode(reflection, wrong, struct.pack("<fff", 1, 2, 3))

    def test_outer_cycle_is_rejected(self):
        mem, descriptor, definition, sight = self.setup_definition()
        mem.pack(sight + 0x40, "<Q", sight)
        with self.assertRaisesRegex(ValueError, "Outer"):
            details.object_path(mem.reflection(), sight)

    def test_follow_up_requires_original_equipped_identity(self):
        mem, descriptor, definition, sight = self.setup_definition()
        with self.assertRaises(ValueError):
            details.investigate(mem.reflection(), (mem.controller, mem.pawn, sight), {})


class CaptureApiTests(unittest.TestCase):
    def fixture(self):
        mem = Memory()
        function_class = mem.object("Function", mem.meta)
        target = mem.object("TextureRenderTarget2D", mem.meta)
        function = mem.object("Create", function_class)
        mem.pack(function + 0x40, "<Q", target)
        mem.pack(function + 0xD0, "<I", 0x2400)
        mem.pack(function + 0xE2, "<H", 8)
        ret = mem.prop(function, "ReturnValue", "ObjectProperty", 0, 8)
        mem.pack(ret + 0x70, "<Q", 0x480)
        mem.finish()
        return mem, function_class, target, function

    def test_records_parameter_flags_and_missing_api_without_invocation(self):
        mem, _, _, _ = self.fixture()
        report = capture_api.collect(mem.reflection(), (mem.controller, mem.pawn, mem.weapon),
                                     {"TextureRenderTarget2D": ("Create", "Init")})
        self.assertEqual(report["apis"][0]["status"], "observed")
        prop = report["apis"][0]["properties"][0]
        self.assertTrue(prop["is_parameter"] and prop["is_return"])
        self.assertEqual(report["apis"][1]["status"], "not_found_in_class_chain")

    def test_duplicate_function_is_ambiguous_not_selected(self):
        mem, function_class, target, _ = self.fixture()
        duplicate = mem.object("Create", function_class)
        mem.pack(duplicate + 0x40, "<Q", target)
        mem.finish()
        report = capture_api.collect(mem.reflection(), (mem.controller, mem.pawn, mem.weapon),
                                     {"TextureRenderTarget2D": ("Create",)})
        self.assertEqual(report["apis"][0]["status"], "ambiguous_function")

    def test_inherited_function_resolves_to_its_actual_owner(self):
        mem, function_class, _, _ = self.fixture()
        actor = mem.object("Actor", mem.meta)
        mem.pack(mem.controller_class + 0x78, "<Q", actor)
        spawn = mem.object("Spawn", function_class)
        mem.pack(spawn + 0x40, "<Q", actor)
        mem.pack(spawn + 0xD0, "<I", 0x400)
        mem.finish()
        report = capture_api.collect(mem.reflection(), (mem.controller, mem.pawn, mem.weapon),
                                     {"WillowPlayerController": ("Spawn",)})
        self.assertEqual(report["apis"][0]["status"], "observed")
        self.assertEqual(report["apis"][0]["object"]["path"], "Actor.Spawn")

    def test_wrong_equipped_identity_fails_before_api_scan(self):
        mem, _, _, _ = self.fixture()
        with self.assertRaises(ValueError):
            capture_api.collect(mem.reflection(), (mem.controller, mem.pawn, 0), {})


class CombinedSessionTests(unittest.TestCase):
    def run_mocked_main(self, directory, native_enabled, native_error=None):
        log, output = Path(directory) / "VR.log", Path(directory) / "result.json"
        log.write_text("synthetic", encoding="utf-8")
        reader = mock.Mock()
        inventory = {"validated_identity_candidates": [["0x10000", "0x20000", "0x30000"]]}
        details = {"identity": inventory["validated_identity_candidates"][0]}
        api = {"apis": []}
        args = ["--log", str(log), "--pid", "1", "--output", str(output)]
        if native_enabled:
            args.append("--native")
        with mock.patch.object(session_reader, "WindowsReader", return_value=reader), \
                mock.patch.object(session_reader, "log_inventory", return_value={"array_addresses_from_log": {"GNames": 1, "GObjects": 2}}), \
                mock.patch.object(session_reader, "collect_session", return_value=(inventory, details, api)), \
                mock.patch.object(session_reader, "Reflection", return_value="fresh-reflection"), \
                mock.patch.object(session_reader, "collect_live", return_value={"functions": []}, side_effect=native_error) as native_read, \
                contextlib.redirect_stdout(io.StringIO()):
            if native_error:
                with self.assertRaises(ValueError):
                    session_reader.main(args)
                self.assertFalse(output.exists())
            else:
                session_reader.main(args)
                report = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual("native_capture" in report, native_enabled)
            reader.close.assert_called_once()
            self.assertEqual(native_read.call_count, int(native_enabled))
            if native_enabled:
                self.assertEqual(native_read.call_args.args[1:3], ("fresh-reflection", (0x10000, 0x20000, 0x30000)))

    def test_native_bytes_are_only_collected_with_explicit_flag(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled), tempfile.TemporaryDirectory() as directory:
                self.run_mocked_main(directory, enabled)

    def test_native_identity_failure_closes_reader_and_does_not_publish_success(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_mocked_main(directory, True, ValueError("identity changed"))

    def test_ambiguous_identity_stops_before_follow_up(self):
        with mock.patch.object(session_reader, "live_inventory", return_value={"validated_identity_candidates": []}), \
                mock.patch.object(session_reader, "Reflection") as reflection:
            with self.assertRaisesRegex(ValueError, "exactly one"):
                session_reader.collect_session(mock.Mock(), {})
            reflection.assert_not_called()

    def test_details_and_api_share_validated_identity(self):
        mem = Memory()
        ids = (mem.controller, mem.pawn, mem.weapon)
        initial = {"validated_identity_candidates": [[hex(value) for value in ids]]}
        with mock.patch.object(session_reader, "live_inventory", return_value=initial), \
                mock.patch.object(session_reader, "investigate", return_value={"identity": list(ids)}) as details, \
                mock.patch.object(session_reader, "collect", return_value={"apis": []}) as api:
            result = session_reader.collect_session(mem, {"GNames": 0x11000, "GObjects": 0x12000})
            self.assertEqual(result[0], initial)
            self.assertEqual(details.call_args.args[1], ids)
            self.assertEqual(api.call_args.args[1], ids)
            self.assertIs(details.call_args.args[0], api.call_args.args[0])

    def test_existing_output_rejected_before_opening_game(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing.json"
            output.write_text("user data", encoding="utf-8")
            with mock.patch.object(session_reader, "WindowsReader") as reader:
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    session_reader.main(["--log", "missing.log", "--pid", "1", "--output", str(output)])
                reader.assert_not_called()
            self.assertEqual(output.read_text(), "user data")


if __name__ == "__main__":
    unittest.main()
