"""Exact accepted-source preservation outside the eight reviewed origin adapters."""
from pathlib import Path
import json
import hashlib
import unittest
from world_center_projection import project

ROOT=Path(__file__).resolve().parents[1]
BASELINE=json.loads((ROOT/'tests/baselines/launcher_0_5_7_5_files.json').read_text(encoding='utf-8'))

class WorldCenterPreservationTests(unittest.TestCase):
    def test_review_is_bound_to_user_accepted_launcher_and_reverses_every_hunk(self):
        review=json.loads((ROOT/'tests/world-center-review.json').read_text())
        self.assertEqual(review['baselineSourceId'],'091b6b126add')
        self.assertEqual(BASELINE['sourceId'],review['baselineSourceId'])
        for path in review['files']:
            with self.subTest(path=path):
                recovered=project(path,(ROOT/path).read_text(encoding='utf-8-sig'))
                self.assertEqual(hashlib.sha256(recovered.encode()).hexdigest(),BASELINE['files'][path])

    def test_all_other_native_sources_and_entire_sdk_remain_text_identical(self):
        review=json.loads((ROOT/'tests/world-center-review.json').read_text())['files']
        for path,expected in BASELINE['files'].items():
            if path in review:continue
            with self.subTest(path=path):
                text=(ROOT/path).read_text(encoding='utf-8-sig')
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),expected)
        expected_new={'src/camera/WorldCenter.hpp','src/xr/StableTrackingSpace.hpp'}
        actual_new={p.relative_to(ROOT).as_posix() for p in (ROOT/'src').rglob('*')
                    if p.is_file() and p.relative_to(ROOT).as_posix() not in BASELINE['files']}
        self.assertEqual(actual_new,expected_new)

    def test_only_explicit_manual_request_can_recenter_existing_session(self):
        source=(ROOT/'src/input/InputHook.cpp').read_text(encoding='utf-8-sig')
        self.assertNotIn('autoRecenterArmed',source)
        self.assertNotIn('autoRecenterAtMs',source)
        self.assertEqual(source.count('camera::RequestRecenter();'),1)
        camera=(ROOT/'src/camera/CameraHook.cpp').read_text(encoding='utf-8-sig')
        self.assertEqual(camera.count('s_recenterRequested.store(true,'),1)
        self.assertIn('s_worldCenter.session!=trackingSession',camera)
        self.assertIn('renderTicket.trackingPoseStamp.fullyTracked,centerGameplayReady',camera)
        self.assertIn('trackingSession!=openXR.GetTrackingSessionGeneration()',camera)
        self.assertIn('WorldCenter candidate=s_worldCenter;',camera)

    def test_head_hands_and_layers_cross_local_boundary_once_with_time_bound_origin(self):
        context=(ROOT/'src/xr/OpenXRContext.cpp').read_text(encoding='utf-8-sig')
        hands=(ROOT/'src/input/XRInput.cpp').read_text(encoding='utf-8-sig')
        frame=(ROOT/'src/xr/FrameLoop.cpp').read_text(encoding='utf-8-sig')
        self.assertIn('m_stableTracking.Record(changed.changeTime,changed.poseValid==XR_TRUE,',context)
        self.assertIn('StableFromLocalAt(locInfo.displayTime,stableFromLocal)',context)
        self.assertIn('ComposeTrackingPoses(localFromStable,submittedView.pose)',context)
        self.assertIn('ComposeTrackingPoses(localFromStable,m_hudPreparedPose)',context)
        self.assertIn('ComposeTrackingPoses(localFromStable,m_reticlePose)',context)
        self.assertIn('ComposeTrackingPoses(localFromStable,m_theaterPose)',context)
        self.assertIn('xr::MapLocatedTrackingPose(stableFromLocal,location.pose,stablePose)',hands)
        self.assertIn('xr::MapLocatedTrackingPose(stableFromLocal,aimLocation.pose,aimLocation.pose)',hands)
        self.assertIn('UpdateControllerStateUnlocked(0,displayTime,originValid ? &stableFromLocal : nullptr)',hands)
        self.assertIn('UpdateControllerStateUnlocked(1,displayTime,originValid ? &stableFromLocal : nullptr)',hands)
        self.assertIn('m_activePair.trackingPoseStamp=trackingPoseStamp',frame)

if __name__=='__main__':unittest.main()
