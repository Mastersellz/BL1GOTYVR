from pathlib import Path
import hashlib
import unittest

ROOT=Path(__file__).resolve().parents[1]


class LauncherNativeReferenceTests(unittest.TestCase):
    def test_captured_native_fixture_is_pinned_and_scale_difference_is_explicit(self):
        data=(ROOT/'tests/launcher-native-pair-14116.txt').read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         '10a50016c823f3db5bb06eafabe5d49862cb730effb66c1410b45aa818e4667d')
        rows=data.decode().splitlines()
        self.assertEqual(rows[:2],['BL1_NATIVE_LAUNCHER_PAIR_V1',
            '97272ac77fbdddd9fce144da20052ebb4e09bf84bf9e1f242c387e100eddd7da'])
        self.assertEqual(len(rows),26)
        self.assertEqual(float(rows[2+4].split()[-1]),0.)
        self.assertEqual(float(rows[2+12+4].split()[-1]),1.)

    def test_native_reference_planner_is_data_only_not_runtime_activation(self):
        helper=(ROOT/'src/input/LauncherNativeReference.hpp').read_text()
        self.assertIn('reference.componentFrames[4+i]',helper)
        self.assertIn('a.pose.weapon!=b.pose.weapon',helper)
        for forbidden in ('WriteProcessMemory','ReadProcessMemory','VirtualProtect','config::',
                          'TryRefill','m_shotgunReload','SendInput'):
            self.assertNotIn(forbidden,helper)
        for path in ('src/input/InputHook.cpp','src/input/InputHook.hpp',
                     'src/input/WeaponAimSystem.cpp','src/input/WeaponAimSystem.hpp'):
            source=(ROOT/path).read_text(encoding='utf-8')
            self.assertNotIn('LauncherNativeReference.hpp',source)
            self.assertNotIn('PlanLauncherBranchFromNativeReference(',source)


if __name__=='__main__': unittest.main()
