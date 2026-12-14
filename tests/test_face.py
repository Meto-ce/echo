import math
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

from core.bus import Bus, CAMERA
from senses import camera, face


def landmarks(roll=0.0, nose_dx=0.0):
    """A synthetic mesh: only the points `features` reads, laid out like an unmirrored face."""
    pts = [(0.5, 0.5)] * 478
    pts = list(pts)
    cx, cy, half_eyes = 0.5, 0.45, 0.10
    # unmirrored image: the user's left eye (263) is on the image's right
    for index, sign in ((263, 1), (33, -1)):
        x = cx + sign * half_eyes * math.cos(roll)
        y = cy + sign * half_eyes * math.sin(roll)
        pts[index] = (x, y)
    pts[454], pts[234] = (0.65, 0.5), (0.35, 0.5)              # cheeks
    pts[1] = (0.5 + nose_dx, 0.52)
    pts[10], pts[152] = (0.5, 0.2), (0.5, 0.85)
    return pts


def test_a_wink_closes_only_the_matching_eye():
    expr = face.features(landmarks(), {"eyeBlinkLeft": 0.95, "eyeBlinkRight": 0.05})
    assert expr["blink_l"] > 0.9 and expr["blink_r"] < 0.1


def test_smile_and_frown_are_read_from_the_blendshapes():
    smile = face.features(landmarks(), {"mouthSmileLeft": 0.7, "mouthSmileRight": 0.7})
    assert smile["smile"] > 0.8 and smile["frown"] < 0.1
    grimace = face.features(landmarks(), {"browDownLeft": 0.8, "browDownRight": 0.8, "noseSneerLeft": 0.5})
    assert grimace["frown"] > 0.8 and grimace["smile"] == 0.0


def test_head_turn_and_tilt_follow_the_user_as_seen_in_a_mirror():
    right = face.features(landmarks(nose_dx=-0.05), {})          # nose moves image-left = user turns right
    left = face.features(landmarks(nose_dx=0.05), {})
    assert right["yaw"] > 0.3 > -0.3 > left["yaw"]
    tilt = face.features(landmarks(roll=math.radians(20)), {})
    flat = face.features(landmarks(), {})
    assert abs(flat["roll"]) < 0.05 and abs(abs(tilt["roll"]) - math.radians(20)) < 0.08


class FakeLandmarker:
    def detect(self, image):
        pts = [NS(x=x, y=y) for x, y in landmarks()]
        shapes = [NS(category_name="mouthSmileLeft", score=0.9), NS(category_name="mouthSmileRight", score=0.9)]
        return NS(face_landmarks=[pts], face_blendshapes=[shapes])


def test_tracker_turns_a_frame_into_position_plus_expression():
    pytest.importorskip("cv2")           # the tracker needs a camera backend to build a frame
    tracker = face.FaceTracker(".", landmarker=FakeLandmarker())
    out = tracker.process(np.zeros((48, 64, 3), np.uint8))
    assert out["expr"]["smile"] > 0.9 and -1 <= out["x"] <= 1 and 0 < out["size"] < 1


def test_camera_publishes_expressions_when_a_tracker_is_available():
    pytest.importorskip("cv2")           # the camera thread will not start without opencv
    bus, seen = Bus(), []
    bus.on(CAMERA, lambda **p: seen.append(p))

    class Cap:
        def isOpened(self): return True
        def read(self): return True, np.zeros((48, 64, 3), np.uint8)
        def release(self): pass

    cam = camera.Camera(bus, {"sensors": {"camera": {"fps": 60}}})
    cam._capture_factory = Cap
    cam._tracker_override = face.FaceTracker(".", landmarker=FakeLandmarker())
    assert cam.start()
    time.sleep(0.4)
    assert cam.mode == "expression"
    cam.stop()
    time.sleep(0.2)
    assert seen and seen[0]["expr"]["smile"] > 0.9 and seen[0]["present"]


def test_availability_explains_what_is_missing(tmp_path):
    ok, why = face.available(tmp_path)
    assert not ok and ("mediapipe" in why or "fetch-models" in why)
