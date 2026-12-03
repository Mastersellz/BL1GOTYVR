"""Compile ACTUAL selected native methods against fake memory/MinHook, never UE."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def function(source, signature):
    """These selected definitions have their closing brace at column zero."""
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2]


class NativeReloadBlockerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (ROOT / "src/input/WeaponAimSystem.cpp").read_text(encoding="utf-8-sig")
        header = (ROOT / "src/input/WeaponAimSystem.hpp").read_text(encoding="utf-8-sig")
        cls.install = function(source, "void WeaponAimSystem::InstallReloadBlocker()")
        cls.hook = function(source, "static void __fastcall HookedReloadRequest(")
        replacements = {
            "READ_MEM": function(source, "bool ReadMem("),
            "READ_OUTER": function(source, "bool ReadOuter("),
            "FIND_NAMED": function(source, "bool FindUniqueNamedObject("),
            "FIND_OWNED": function(source, "bool FindUniqueOwnedObject("),
            "PROPERTY_LAYOUT": function(source, "bool ReadPropertyLayout("),
            "NATIVE_TARGET": function(source, "bool ResolveNativeExecTarget("),
            "RELOAD_HOOK": cls.hook,
            "RELOAD_INSTALL": cls.install,
            "PRIVATE_RETRY_FIELDS": header.split("    std::atomic<bool> m_reloadBlockerAttempted", 1)[1].split("    std::atomic<uint64_t> m_identityGeneration", 1)[0],
        }
        replacements["PRIVATE_RETRY_FIELDS"] = "    std::atomic<bool> m_reloadBlockerAttempted" + replacements["PRIVATE_RETRY_FIELDS"]
        harness = (ROOT / "tests/native_reload_blocker_harness.cpp.in").read_text(encoding="utf-8")
        for key, value in replacements.items():
            harness = harness.replace("@@" + key + "@@", value)
        if "@@" in harness:
            raise AssertionError("Unresolved extracted-source placeholder")
        temp_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp/opencode" if os.name == "nt" else None
        cls.temp = tempfile.TemporaryDirectory(prefix="native-reload-contract-", dir=temp_root)
        cls.addClassCleanup(cls.temp.cleanup)
        path = Path(cls.temp.name)
        generated = path / "native_reload_contract.cpp"
        generated.write_text(harness, encoding="utf-8")
        compiler = os.environ.get("CXX")
        if not compiler and os.name == "nt":
            # Prefer the existing self-contained MinGW toolchain over a driver
            # requiring a separately initialized Visual Studio shell.
            candidates = list((Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Packages").glob(
                "MartinStorsjo.LLVM-MinGW.*/llvm-mingw-*/bin/clang++.exe"))
            compiler = str(candidates[0]) if candidates else None
        compiler = compiler or shutil.which("clang++") or shutil.which("g++")
        if not compiler:
            raise RuntimeError("C++ compiler required for extracted native reload contract tests")
        cls.binary = path / ("native_reload_contract.exe" if os.name == "nt" else "native_reload_contract")
        built = subprocess.run([compiler, "-std=c++17", "-O0", "-Wall", "-Wextra", "-I", str(ROOT / "src"),
                                str(generated), "-o", str(cls.binary)], capture_output=True, text=True, timeout=90)
        if built.returncode:
            raise AssertionError("Extracted actual-source compilation failed:\n" + built.stdout + built.stderr)

    def run_case(self, *args):
        result = subprocess.run([str(self.binary), *args], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, f"{args}:\n{result.stdout}{result.stderr}")

    def test_unique_exact_predicate_installs_despite_earlier_start_reload(self):
        self.run_case("success")

    def test_ambiguous_or_wrong_outer_identity_and_shared_native_entries_are_rejected(self):
        for variant in ("ambiguous_function", "ambiguous_class", "wrong_owner", "package_name", "package_type",
                        "function_type", "class_type", "shared_entry", "class_number", "function_number", "package_number", "package_outer"):
            with self.subTest(variant=variant):
                self.run_case("identity", variant)

    def test_only_zero_input_scalar_boolean_return_schema_is_accepted(self):
        for variant in ("flags", "script", "num", "params", "return_offset", "missing_child", "child_owner", "child_name",
                        "child_type", "child_number", "next", "dimension", "element", "offset", "input", "optional", "link",
                        "property_next", "mask_zero", "mask_multiple"):
            with self.subTest(variant=variant):
                self.run_case("schema", variant)

    def test_executable_module_function_entry_is_required(self):
        for variant in ("outside", "not_executable", "not_committed", "guard", "not_image", "allocation", "zero", "padding",
                        "return", "jump", "indirect_jump", "no_unwind", "inside_function", "unwind_module", "unwind_end", "unreadable"):
            with self.subTest(variant=variant):
                self.run_case("entry", variant)

    def test_create_failure_retries_without_install_latch_or_repeated_logging(self):
        self.run_case("create_failure")

    def test_foreign_hook_is_never_removed_or_enabled(self):
        self.run_case("foreign")

    def test_enable_failure_removes_only_created_hook_then_retries(self):
        self.run_case("enable_failure")

    def test_failed_owned_cleanup_preserves_provenance_until_retry(self):
        self.run_case("cleanup_failure")

    def test_late_reflection_readiness_can_retry_after_five_seconds(self):
        self.run_case("late_metadata")

    def test_slow_reentrant_install_is_serialized_even_past_retry_deadline(self):
        self.run_case("busy")

    def test_local_block_writes_full_boolean_and_consumes_only_known_terminator(self):
        self.run_case("local")

    def test_npc_disabled_mode_and_invalid_identity_pass_original_arguments_untouched(self):
        for variant in ("npc", "disabled", "invalid_identity"):
            with self.subTest(variant=variant):
                self.run_case("passthrough", variant)

    def test_unknown_vm_token_does_not_get_guessed_consumption_or_vanilla_fallback(self):
        self.run_case("frame_fault")

    def test_installer_has_no_arbitrary_reload_candidates_or_global_hook_operations(self):
        for forbidden in ('"StartReload"', '"BeginReload"', '"Reload"', '"AttemptReload"', '"WeaponReload"', "MH_ALL_HOOKS"):
            self.assertNotIn(forbidden, self.install)
        self.assertIn("forced-path coverage unverified", self.install)

    def test_existing_periodic_caller_remains_available(self):
        caller = (ROOT / "src/input/InputHook.cpp").read_text(encoding="utf-8-sig")
        self.assertIn("WeaponAimSystem::Instance().InstallReloadBlocker();", caller)


if __name__ == "__main__":
    unittest.main()
