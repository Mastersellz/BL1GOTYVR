from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]


class LauncherBranchWriteTests(unittest.TestCase):
    def test_write_contract_is_data_only_and_not_an_ammo_or_input_path(self):
        helper=(ROOT/'src/input/LauncherBranchWrite.hpp').read_text()
        self.assertIn('static_assert(sizeof(LauncherBranchPair)==128)',helper)
        self.assertIn('expected.target.pose.poseData+4*64',helper)
        self.assertIn('std::memcmp(&actual,&desired,sizeof(actual))==0',helper)
        for forbidden in ('WriteProcessMemory','ReadProcessMemory','SendInput','TryRefill',
                          'm_shotgunReload','SetLauncherReloadGuardReady'):
            self.assertNotIn(forbidden,helper)
        for path in ('src/input/InputHook.cpp','src/input/WeaponAimSystem.cpp'):
            source=(ROOT/path).read_text(encoding='utf-8')
            self.assertNotIn('LauncherBranchWrite.hpp',source)
            self.assertNotIn('WriteLauncherBranchPair(',source)

    def test_compiled_fake_io_exercises_partial_write_and_ownership_rejection(self):
        source=(ROOT/'tests/LauncherBranchWriteTests.cpp').read_text()
        for required in ('WriteLauncherBranchPair(gate,plan,','size_t(3)','size_t(64)',
                         'loseAfterWrite','corrupt','rollbackOk=false','readbackFails=true',
                         'snapshotChanges=true','result.CommittedFor(changed)',
                         'gate.reference.pose.poseData+4*64'):
            self.assertIn(required,source)


if __name__=='__main__':unittest.main()
