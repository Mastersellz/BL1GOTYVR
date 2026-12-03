"""Keep static CPU evidence separate from native pose recovery and deployment."""
from pathlib import Path
import hashlib
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import build_launcher_branch_fixture as builder


class LauncherBranchFixtureTests(unittest.TestCase):
    def test_exact_static_fixture_is_pinned_and_not_a_native_capture(self):
        data=(ROOT/"tests/launcher-mag1-cpu.txt").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "cb7e0f95f47f1b336322d6bcf7f5f1ea0b7b95dbfdd351037db2e7aa7a3be2c7")
        rows=data.decode().splitlines()
        self.assertEqual(rows[:3],["BL1_LAUNCHER_CPU_V1",builder.SHA256,"6 1023"])
        self.assertEqual(len(rows),3+6+1023)
        weights=[int(row.split()[1]) for row in rows[9:]]
        self.assertEqual(weights.count(4),245)
        self.assertEqual(weights.count(5),24)

    def test_planner_is_not_silently_activated_for_existing_weapons(self):
        for path in ("src/input/InputHook.cpp","src/input/InputHook.hpp",
                     "src/input/WeaponAimSystem.cpp","src/input/WeaponAimSystem.hpp"):
            source=(ROOT/path).read_text(encoding="utf-8")
            self.assertNotIn("LauncherMagazineBranch.hpp",source)
            self.assertNotIn("CaptureLauncherBranch(",source)
        helper=(ROOT/"src/input/LauncherMagazineBranch.hpp").read_text(encoding="utf-8")
        for forbidden in ("WriteProcessMemory", "ReadProcessMemory", "config::", "VirtualProtect",
                          "TryRefill", "PressKey", "BL1VR"):
            self.assertNotIn(forbidden,helper)

    def test_fixture_generation_rejects_partial_cpu_coverage(self):
        for count,referenced in ((1022,1023),(1023,1022)):
            report={"exports":[{"index":40,"path":"mag.mag1","skeletal_first_lod_prefix":{
                "cpuRigidVertices":[{}]*count,"referencedRigidVertices":referenced}}]}
            with self.subTest(count=count,referenced=referenced), \
                    patch.object(builder,"inspect",return_value=report) as inspect:
                with self.assertRaisesRegex(ValueError,"coverage"):
                    builder.build(Path("unused.upk"))
                inspect.assert_called_once_with(Path("unused.upk"),include_cpu_vertices=True)


if __name__=="__main__": unittest.main()
