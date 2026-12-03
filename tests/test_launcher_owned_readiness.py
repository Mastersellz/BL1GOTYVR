"""Compile the actual pose/readiness methods; animation reset must not cancel a grab."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

def function(source,signature):
    start=source.index(signature)
    return source[start:source.index('\n}',start)+2]

class LauncherOwnedReadinessTests(unittest.TestCase):
    def test_real_pose_and_readiness_methods_keep_owned_phase_across_animation_reset(self):
        source=(ROOT/'src/input/InputHook.cpp').read_text(encoding='utf-8-sig')
        harness=(ROOT/'tests/launcher_owned_readiness_harness.cpp.in').read_text()
        for name,signature in (('POSE','bool InputHook::ReadMagazinePose('),
                               ('READINESS','void InputHook::RefreshManualReloadReadiness(')):
            harness=harness.replace('@@'+name+'@@',function(source,signature))
        compiler=os.environ.get('CXX')
        if not compiler and os.name=='nt':
            candidates=list((Path(os.environ['LOCALAPPDATA'])/'Microsoft/WinGet/Packages').glob(
                'MartinStorsjo.LLVM-MinGW.*/llvm-mingw-*/bin/clang++.exe'))
            compiler=str(candidates[0]) if candidates else None
        compiler=compiler or shutil.which('clang++') or shutil.which('g++')
        self.assertTrue(compiler,'C++ compiler required for actual-method regression')
        temp=Path(os.environ['LOCALAPPDATA'])/'Temp/opencode' if os.name=='nt' else None
        with tempfile.TemporaryDirectory(prefix='launcher-owned-readiness-',dir=temp) as directory:
            directory=Path(directory);cpp=directory/'test.cpp';exe=directory/('test.exe' if os.name=='nt' else 'test')
            cpp.write_text(harness,encoding='utf-8')
            build=subprocess.run([compiler,'-std=c++20','-Wall','-Wextra','-I',str(ROOT/'src'),str(cpp),'-o',str(exe)],
                                 capture_output=True,text=True,timeout=90)
            self.assertEqual(build.returncode,0,build.stdout+build.stderr)
            run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=15)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)

if __name__=='__main__':unittest.main()
