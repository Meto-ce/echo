"""
Camera with OpenCV: is someone there, and where.

Opt-in. Frames never leave this process and are never written to disk; only a
tiny summary (present, x, y, size) goes out on the bus as CAMERA. A Haar-cascade
face detector keeps it light enough to run at a few frames a second.

x and y are the face centre in [-1, 1] as *the user sees it* (mirrored), so
echo's eyes can look straight at you.
"""
from __future__ import annotations

import threading
import time

from core.bus import CAMERA, Bus

try:
    import cv2
except Exception:
    cv2 = None


def available() -> tuple[bool, str]:
    if cv2 is None:
        return False, "حزمة OpenCV مش متسطبة: py -m pip install opencv-python"
    return True, ""


def backend_flag(name: str = "auto") -> int | None:
    """OpenCV's capture backend for a settings value. DirectShow opens far faster than MSMF on Windows."""
    if cv2 is None:
        return None
    name = str(name or "auto").lower()
    table = {"dshow": "CAP_DSHOW", "msmf": "CAP_MSMF", "any": "CAP_ANY"}
    if name == "auto":
        import sys
        name = "dshow" if sys.platform == "win32" else "any"
    return getattr(cv2, table.get(name, "CAP_ANY"), None)


def open_capture(cfg: dict):
    """A configured VideoCapture: backend, resolution and fps applied, buffer kept short."""
    index = int(cfg.get("index", 0))
    flag = backend_flag(cfg.get("backend", "auto"))
    capture = cv2.VideoCapture(index, flag) if flag is not None else cv2.VideoCapture(index)
    if not capture.isOpened() and flag is not None:        # a backend that cannot open it: let OpenCV choose
        capture.release()
        capture = cv2.VideoCapture(index)
    try:
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, int(cfg.get("width", 640)))
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, int(cfg.get("height", 480)))
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    except Exception:
        pass
    return capture


def list_devices(limit: int = 4, backend: str = "auto", opener=None) -> list[int]:
    """Camera indices that open, probed one by one (stops at the first gap after one is found)."""
    if cv2 is None and opener is None:
        return []
    found: list[int] = []
    for index in range(limit):
        capture = None
        try:
            if opener is not None:
                capture = opener(index)
            else:
                flag = backend_flag(backend)
                capture = cv2.VideoCapture(index, flag) if flag is not None else cv2.VideoCapture(index)
            if capture.isOpened():
                found.append(index)
            elif found:
                break
        except Exception:
            pass
        finally:
            if capture is not None:
                try:
                    capture.release()
                except Exception:
                    pass
    return found


CASCADE = "haarcascade_frontalface_default.xml"


def load_detector(root=None):
    """The face detector, from OpenCV's own data folder or `models/` in the project; None if neither has it."""
    if cv2 is None:
        return None
    from pathlib import Path
    candidates = [Path(cv2.data.haarcascades) / CASCADE]
    if root is not None:
        candidates.append(Path(root) / "models" / "cv2" / CASCADE)
    for path in candidates:
        if path.is_file():
            detector = cv2.CascadeClassifier(str(path))
            if not detector.empty():
                return detector
    return None


def find_faces(frame, detector) -> list[tuple[float, float, float]]:
    """[(x, y, size)] for each face: centre in [-1, 1] (mirrored) and width as a fraction of the frame."""
    height, width = frame.shape[:2]
    scale = 320.0 / max(1, width)
    small = cv2.resize(frame, (int(width * scale), int(height * scale)))
    gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
    boxes = detector.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(40, 40))
    sw, sh = small.shape[1], small.shape[0]
    faces = [(-((x + w / 2) / sw * 2 - 1), (y + h / 2) / sh * 2 - 1, w / sw) for x, y, w, h in boxes]
    return sorted(faces, key=lambda face: -face[2])


class Camera:
    OPEN_TIMEOUT = 6.0
    ABSENT_AFTER = 4.0          # seconds without a face before "present" turns false

    def __init__(self, bus: Bus, settings: dict, root=None) -> None:
        self.bus, self.settings, self.root = bus, settings, root
        self.running = False
        self.present = False
        self.last_error = ""
        self._thread: threading.Thread | None = None
        self._opened = threading.Event()
        self._frame = None
        self._lock = threading.Lock()
        self._capture_factory = None       # tests replace these three
        self._detector_override = None
        self._tracker_override = None
        self.mode = "off"                  # expression | position
        self.absent_after = self.ABSENT_AFTER

    def start(self) -> bool:
        if self.running:
            return True
        ok, why = available()
        if not ok:
            self.last_error = why
            return False
        old = self._thread
        if old is not None and old.is_alive():             # a previous run is still letting go of the device
            old.join(2.0)
        self.last_error = ""
        self._opened.clear()
        self.running = True
        self._thread = threading.Thread(target=self._run, name="echo-camera", daemon=True)
        self._thread.start()
        self._opened.wait(self.OPEN_TIMEOUT)               # know whether it really opened before saying yes
        return self.running

    def stop(self) -> None:
        self.running = False

    def restart(self) -> bool:
        """Apply new camera settings (device, resolution, backend): stop, wait, start."""
        was = self.running
        self.stop()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(3.0)
        return self.start() if was else False

    def latest_frame(self):
        """A copy of the newest frame (BGR, mirrored) for the settings preview, or None."""
        with self._lock:
            return None if self._frame is None else self._frame.copy()

    def _open_tracker(self):
        """The expression tracker when mimic is on and mediapipe + its model are there, else None."""
        cfg = self.settings.get("sensors", {}).get("camera", {}) or {}
        if self._tracker_override is not None:
            return self._tracker_override
        if not cfg.get("mimic", True) or str(cfg.get("tracker", "auto")) == "position":
            return None
        from senses import face
        ok, why = face.available(self.root or ".")
        if not ok:
            self.last_error = why
            return None
        try:
            return face.FaceTracker(self.root or ".")
        except Exception as error:
            self.last_error = f"mediapipe: {error}"
            return None

    def _run(self) -> None:
        cfg = self.settings.get("sensors", {}).get("camera", {}) or {}
        capture = self._capture_factory() if self._capture_factory else open_capture(cfg)
        self.absent_after = max(1.0, float(cfg.get("absent_after_s", self.ABSENT_AFTER)))
        mirror = bool(cfg.get("mirror", True))
        tracker = None if self._detector_override is not None else self._open_tracker()
        detector = None if tracker is not None else (self._detector_override or load_detector(self.root))
        if (detector is None and tracker is None) or not capture.isOpened():
            self.last_error = ("مقدرتش أفتح الكاميرا" if not capture.isOpened()
                               else "مفيش ملف كشف الوشوش (haarcascade) — حطه في models/")
            capture.release()
            self.running = False
            self._opened.set()
            return
        self.mode = "expression" if tracker is not None else "position"
        self._opened.set()
        fps = int(cfg.get("fps", 8))
        delay = 1.0 / max(1, max(fps, 15) if tracker is not None else fps)
        last_seen = 0.0
        try:
            while self.running:
                started = time.time()
                ok, frame = capture.read()
                if not ok:
                    time.sleep(0.2)
                    continue
                mirrored = cv2.flip(frame, 1)      # the detector always works on this one; "mirror" only affects the preview
                with self._lock:
                    self._frame = mirrored if mirror else frame
                now = time.time()
                if tracker is not None:
                    found = tracker.process(frame)                  # the detector wants the unmirrored frame
                    if found:
                        last_seen = now
                        self._announce(True, found["x"], found["y"], found["size"], 1, expr=found["expr"])
                    elif self.present and now - last_seen > self.absent_after:
                        self._announce(False, 0.0, 0.0, 0.0, 0)
                else:
                    faces = find_faces(mirrored, detector)
                    if faces:
                        last_seen = now
                        x, y, size = faces[0]
                        self._announce(True, x, y, size, len(faces))
                    elif self.present and now - last_seen > self.absent_after:
                        self._announce(False, 0.0, 0.0, 0.0, 0)
                time.sleep(max(0.0, delay - (time.time() - started)))
        finally:
            capture.release()
            if tracker is not None and hasattr(tracker, "close"):
                tracker.close()
            with self._lock:
                self._frame = None
            self.running = False
            self.present = False
            self.mode = "off"
            self._opened.set()

    def _announce(self, present: bool, x: float, y: float, size: float, count: int, expr: dict | None = None) -> None:
        changed = present != self.present
        self.present = present
        self.bus.emit(CAMERA, present=present, x=x, y=y, size=size, faces=count, changed=changed, expr=expr)
