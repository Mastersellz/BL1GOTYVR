"""Non-launcher source projection + checks of the real integrated launcher path."""
from pathlib import Path
import re
import hashlib
import unittest
from world_center_projection import project

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'tests/baselines/manual_only'


def projected(source):
    if 'WORLD_CENTER_STABLE_GAMEPLAY' in source:
        source=project('src/input/InputHook.cpp',source)
    pattern=r'^[ ]*// (LAUNCHER_NATIVE_[A-Z_]+)_BEGIN\n.*?^[ ]*// \1_END\n'
    source=re.sub(pattern,'',source,flags=re.M|re.S)
    source=source.replace('bool InputHook::PublishMagHold(','void InputHook::PublishMagHold(')
    source=source.replace('    bool PublishMagHold(','    void PublishMagHold(')
    source=source.replace('MagazinePoseView& view, bool readBone, bool nativeLauncher','MagazinePoseView& view, bool readBone')
    source=source.replace('MagazinePoseView& view, bool readBone = true, bool nativeLauncher = false','MagazinePoseView& view, bool readBone = true')
    source=source.replace('if (!ReadMagazinePose(view, !launcher, launcher)) return false;','if (!ReadMagazinePose(view)) return false;')
    source=source.replace('const bool thrown=publishThrowFromHand(velocityXr);','publishThrowFromHand(velocityXr);')
    if '    auto publishThrowFromHand =' in source:
        start=source.index('    auto publishThrowFromHand =');end=source.index('    auto seatMag =',start)
        body=source[start:end].replace('return false;','return;').replace('        return true;\n','')
        source=source[:start]+body+source[end:]
    return source


class LauncherIntegrationTests(unittest.TestCase):
    def test_other_weapon_input_and_reload_paths_remain_identical_to_manual_only_baseline(self):
        for name in ('src/input/InputHook.cpp','src/input/InputHook.hpp'):
            expected=(BASE/name).read_text(encoding='utf-8-sig')
            actual=projected((ROOT/name).read_text(encoding='utf-8-sig'))
            self.assertEqual(actual,expected,name)

    def test_launcher_contact_reference_requires_grab_write_before_phase_commit(self):
        source=(ROOT/'src/input/InputHook.cpp').read_text(encoding='utf-8-sig')
        runtime=(ROOT/'src/input/LauncherMagazineRuntime.cpp').read_text()
        self.assertIn('m_launcherMagazine.ReadContactPose(LauncherContext(view)',source)
        self.assertIn('WriteLauncherBranchPair(snapshot.gate,desired,',runtime)
        self.assertIn('std::memcmp(&actual,&m_written,sizeof(actual))!=0',runtime)
        self.assertIn('m_receipt.CommittedFor(current)',runtime)
        self.assertIn('m_mode!=0 || !ReceiptCurrent(c)',runtime)
        self.assertIn('if (component && tracked==reinterpret_cast<uintptr_t>(component))',source)
        self.assertIn('m_launcherMagazine.Paint(LauncherContext(view),nullptr,&view.launcherCapture,1)',source)
        self.assertIn('if (launcher && hold.mode==0) return RestoreLauncherNativeIdle();',source)
        self.assertIn('return m_launcherMagazine.RestoreNative(LauncherContext(view));',source)

    def test_launcher_seating_acknowledgement_precedes_refill_and_phase_commit(self):
        source=(ROOT/'src/input/InputHook.cpp').read_text(encoding='utf-8-sig')
        body=source.split('    auto seatMag =',1)[1].split('    switch (seq.phase)',1)[0]
        self.assertLess(body.index('!TrySeatLauncherMagazine()'),body.index('RefillEquippedWeaponClip()'))
        self.assertLess(body.index('!TrySeatLauncherMagazine()'),body.index('seq.phase ='))
        self.assertIn('m_launcherMagazine.Paint(context,nullptr,&hold.launcherCapture,0)',source)
        self.assertIn('m_launcherMagazine.SeatedReceipt(context)',source)

    def test_live_scale_is_not_replaced_and_third_person_never_written(self):
        runtime=(ROOT/'src/input/LauncherMagazineRuntime.cpp').read_text()
        self.assertNotIn('reference.pose.poseData+',runtime)
        self.assertNotIn('.scale=1',runtime)
        self.assertNotIn('SetSkelControl',runtime)
        self.assertIn('m_io.Empty()',runtime)
        self.assertIn('ValidatedHiddenControlCanonical',runtime)


if __name__=='__main__':unittest.main()
