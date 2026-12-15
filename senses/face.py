"""
Face expression: how the user's face looks right now, as a few numbers.

MediaPipe's FaceLandmarker gives 52 "blendshape" scores (eyeBlinkLeft, mouthSmileRight ...)
plus 478 landmarks. `features` boils them down to what echo's eyes can copy:

    blink_l, blink_r   0..1   eyes closed (a wink is one of them high, the other low)
    smile              0..1
    frown              0..1   brows down / nose wrinkled / mouth turned down
    jaw                0..1   mouth open
    roll               radians, head tilt as seen on screen (+ = clockwise)
    yaw                -1..1  head turned toward the screen's right (+) or left (-)
    pitch              -1..1  head up (-) / down (+)

"Left" always means the user's left, which a mirror (the screen) also shows on the left,
so it maps straight onto echo's left eye. Frames are fed unmirrored to the detector.

The model file (`face_landmarker.task`, about 4 MB) is downloaded once with
`py main.py --fetch-models` and kept in models/. Without it, or without mediapipe,
the camera falls back to plain face detection (position only).
"""
from __future__ import annotations

import math
import urllib.request
from pathlib import Path
from core import paths

MODEL_NAME = "face_landmarker.task"
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"

# landmark indices of the 478-point mesh
EYE_OUTER_LEFT, EYE_OUTER_RIGHT = 263, 33        # image coordinates: the user's left eye is on the image's right
CHEEK_LEFT, CHEEK_RIGHT = 454, 234
NOSE_TIP, FOREHEAD, CHIN = 1, 10, 152


def _avg(blend: dict, *names: str) -> float:
    values = [float(blend.get(n, 0.0)) for n in names]
    return sum(values) / len(values)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def features(landmarks, blend: dict) -> dict:
    """landmarks: [(x, y)] normalised to the unmirrored image; blend: {category_name: score}."""
    def point(i):
        return landmarks[i] if i < len(landmarks) else (0.5, 0.5)

    left_eye, right_eye = point(EYE_OUTER_LEFT), point(EYE_OUTER_RIGHT)
    cheek_l, cheek_r = point(CHEEK_LEFT), point(CHEEK_RIGHT)
    nose, top, chin = point(NOSE_TIP), point(FOREHEAD), point(CHIN)

    # on screen (mirrored) the user's left eye is on the left: x flips, y does not
    dx = (1.0 - right_eye[0]) - (1.0 - left_eye[0])          # screen-right eye minus screen-left eye
    dy = right_eye[1] - left_eye[1]
    roll = math.atan2(-dy, -dx) if dx < 0 else math.atan2(dy, dx)
    if abs(roll) > math.pi / 2:
        roll -= math.copysign(math.pi, roll)

    mid_x = (cheek_l[0] + cheek_r[0]) / 2
    half = max(1e-6, abs(cheek_l[0] - cheek_r[0]) / 2)
    yaw = _clamp(-(nose[0] - mid_x) / half * 1.6, -1.0, 1.0)  # unmirrored nose moving image-left = turning right
    mid_y = (top[1] + chin[1]) / 2
    pitch = _clamp((nose[1] - mid_y) / max(1e-6, abs(chin[1] - top[1])) * 3.0 - 0.1, -1.0, 1.0)

    frown = max(_avg(blend, "browDownLeft", "browDownRight") * 1.25,
                _avg(blend, "noseSneerLeft", "noseSneerRight") * 1.5,
                _avg(blend, "mouthFrownLeft", "mouthFrownRight") * 1.4)
    return {
        "blink_l": _clamp(float(blend.get("eyeBlinkLeft", 0.0)) * 1.15),
        "blink_r": _clamp(float(blend.get("eyeBlinkRight", 0.0)) * 1.15),
        "smile": _clamp(_avg(blend, "mouthSmileLeft", "mouthSmileRight") * 1.5),
        "frown": _clamp(frown),
        "jaw": _clamp(float(blend.get("jawOpen", 0.0)) * 1.2),
        "roll": roll,
        "yaw": yaw,
        "pitch": pitch,
    }


def face_centre(landmarks) -> tuple[float, float, float]:
    """(x, y, size) of the face as the camera frame sees it: x,y in -1..1 mirrored, size = width fraction."""
    left, right = landmarks[CHEEK_LEFT], landmarks[CHEEK_RIGHT]
    x = 1.0 - (left[0] + right[0]) / 2
    y = (landmarks[NOSE_TIP][1] + landmarks[FOREHEAD][1]) / 2
    return x * 2 - 1, y * 2 - 1, abs(left[0] - right[0])


def model_path(root: Path) -> Path:
    return paths.under(root, f"models/cv2/{MODEL_NAME}")


def available(root: Path) -> tuple[bool, str]:
    if not model_path(root).is_file():
        return False, "نزّل موديل الوش مرة واحدة: py main.py --fetch-models"
    try:
        import mediapipe  # noqa: F401
    except Exception:
        return False, "حزمة mediapipe مش متسطبة: py -m pip install mediapipe"
    return True, ""


def download_model(root: Path) -> tuple[bool, str]:
    """Download the face model atomically, returning (ok, message)."""
    target = model_path(root)
    if target.is_file():
        return True, str(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response, part.open("wb") as out:
            while chunk := response.read(1 << 16):
                out.write(chunk)
        if part.stat().st_size < 100_000:
            raise OSError("الملف صغير بشكل مريب")
        part.replace(target)
    except Exception as error:
        part.unlink(missing_ok=True)
        return False, str(error)
    return True, str(target)


class FaceTracker:
    """Wraps mediapipe's FaceLandmarker. `landmarker` can be injected (tests)."""

    def __init__(self, root: Path, landmarker=None) -> None:
        self._landmarker = landmarker
        if landmarker is None:
            import mediapipe as mp
            from mediapipe.tasks import python as tasks
            from mediapipe.tasks.python import vision
            options = vision.FaceLandmarkerOptions(
                base_options=tasks.BaseOptions(model_asset_path=str(model_path(root))),
                running_mode=vision.RunningMode.IMAGE, num_faces=1, output_face_blendshapes=True)
            self._landmarker = vision.FaceLandmarker.create_from_options(options)
            self._mp = mp

    def process(self, frame_bgr) -> dict | None:
        """One unmirrored BGR frame -> {'x','y','size','expr'} or None when no face is visible."""
        import cv2
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb) if hasattr(self, "_mp") else rgb
        result = self._landmarker.detect(image)
        if not result.face_landmarks:
            return None
        points = [(p.x, p.y) for p in result.face_landmarks[0]]
        blend = {c.category_name: c.score for c in (result.face_blendshapes[0] if result.face_blendshapes else [])}
        x, y, size = face_centre(points)
        return {"x": x, "y": y, "size": size, "expr": features(points, blend)}

    def close(self) -> None:
        try:
            self._landmarker.close()
        except Exception:
            pass
