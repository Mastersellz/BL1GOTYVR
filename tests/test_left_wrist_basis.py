"""Source-bound checks: only known left palm gets new calibration, no target edits."""
from pathlib import Path
import hashlib
import unittest
from world_center_projection import project

ROOT=Path(__file__).resolve().parents[1]
def text(path): return (ROOT/path).read_text(encoding="utf-8-sig")


class LeftWristBasisTests(unittest.TestCase):
    def test_runtime_basis_is_left_only_schema_and_identity_bound(self):
        source=text("src/player/ArmIKSystem.cpp")
        block=source.split("// LEFT_WRIST_BASIS_BEGIN:",1)[1].split("// LEFT_WRIST_BASIS_END",1)[0]
        for required in ("hand == 0", "!targets.componentSpace", "rig.boneCount == 67", "rig.leftWrist == 19",
                         "parents[24] == 19", "parents[28] == 19", "parents[32] == 19", "parents[36] == 19",
                         "m_rig->skeletalMesh == rig.skeletalMesh", "m_rig->componentPose == rig.componentPose",
                         "BuildLeftWristBasis(originalMatrices[19].values, knuckles)", "if (basis.valid)"):
            self.assertIn(required,block)
        for forbidden in ("targetRotation =", "targets.position", "targets.rotation", "calibrationReferenceRotation",
                          "WriteProcessMemory", "config::", "GripAnchor", "wristCalibration[1] =",
                          "unarmedWristCalibration[1] ="):
            self.assertNotIn(forbidden,block)

    def test_basis_has_no_startup_controller_or_fixed_180_degree_offset(self):
        source=text("src/player/LeftWristBasis.hpp")
        self.assertIn("InversePosePoint(wrist, knuckles[i], local[i])",source)
        self.assertIn("local[3] - local[0]",source)
        for forbidden in ("targetRotation", "controllerRotation", "3.14159", "180.0", "GetTickCount", "config::"):
            self.assertNotIn(forbidden,source)

    def test_right_hand_tracking_and_global_quaternion_math_unchanged(self):
        contract=__import__('json').loads(text("tests/accepted-interactions.json"))["nativeFiles"]
        for path in ("src/input/XRInput.cpp","src/input/XRInput.hpp","src/player/TwoBoneIK.cpp", "src/player/TrackingSpace.hpp"):
            self.assertEqual(hashlib.sha256(project(path,text(path)).encode()).hexdigest(),contract[path],path)


if __name__=="__main__": unittest.main()
