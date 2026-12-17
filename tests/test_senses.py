import json
import time
import zipfile

import numpy as np
import pytest

from core.bus import Bus, STT, CAMERA
from senses import audio_meter, camera, stt


def test_audio_bands_peak_where_the_tone_is():
    t = np.arange(1024) / 44100
    bands = audio_meter.bands_from_samples(0.5 * np.sin(2 * np.pi * 1000 * t), 16)
    assert 6 <= max(range(16), key=bands.__getitem__) <= 10
    assert max(audio_meter.bands_from_samples(np.zeros(1024), 16)) == 0.0


def test_meter_levels_resample_and_simulate_off_windows(monkeypatch):
    monkeypatch.setattr(audio_meter.sys, "platform", "linux")
    meter = audio_meter.AudioMeter()
    meter.start()
    time.sleep(0.25)
    meter.stop()
    assert meter.mode == "clock"                  # nothing to measure here, so the track drives the bars
    levels = meter.levels(9)
    assert len(levels) == 9 and all(0.0 <= v <= 1.0 for v in levels) and max(levels) > 0


class FakeRecognizer:
    def __init__(self):
        self.calls = 0

    def AcceptWaveform(self, data):
        self.calls += 1
        return self.calls >= 3

    def PartialResult(self):
        return json.dumps({"partial": "افتح"})

    def Result(self):
        return json.dumps({"text": "افتح الكروم"})


def test_stt_emits_partial_then_final_and_stops():
    bus, events = Bus(), []
    bus.on(STT, lambda **p: events.append((p["kind"], p["text"])))
    listener = stt.SpeechListener(bus, ".", {})
    listener._recognizer_factory = FakeRecognizer
    assert listener.start()
    for _ in range(50):
        if not listener.running:
            break
        time.sleep(0.05)
    kinds = [k for k, _ in events]
    assert "partial" in kinds and ("final", "افتح الكروم") in events and events[-1] == ("state", "stopped")


def test_stt_reports_missing_pieces_in_plain_words(tmp_path):
    ok, why = stt.availability(tmp_path, {})
    assert not ok and why


def test_find_model_looks_one_level_down(tmp_path):
    (tmp_path / "vosk-ar" / "am").mkdir(parents=True)
    assert stt.find_model(tmp_path).name == "vosk-ar"
    assert stt.find_model(tmp_path / "nothing") is None


def test_import_vosk_zip_validates_and_replaces_custom_model(tmp_path):
    archive = tmp_path / "custom.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("vosk-custom/am/final.mdl", b"model")
        zipped.writestr("vosk-custom/conf/model.conf", b"config")
    ok, message, target = stt.import_vosk_zip(tmp_path, archive)
    assert ok, message
    assert target == tmp_path / "models" / "vosk" / "custom"
    assert stt.find_model(target).name == "vosk-custom"


def test_import_vosk_zip_rejects_invalid_model(tmp_path):
    archive = tmp_path / "invalid.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("readme.txt", "not a model")
    ok, message, target = stt.import_vosk_zip(tmp_path, archive)
    assert not ok and target is None and "Vosk" in message


def test_camera_detector_loads_and_finds_nothing_in_a_blank_frame():
    detector = camera.load_detector()
    if detector is None:
        pytest.skip("this OpenCV build ships without the Haar cascade files")
    assert camera.find_faces(np.zeros((240, 320, 3), np.uint8), detector) == []


def test_camera_thread_announces_presence_with_a_fake_capture(monkeypatch):
    pytest.importorskip("cv2")                     # Camera.start() needs OpenCV
    bus, seen = Bus(), []
    bus.on(CAMERA, lambda **p: seen.append(p))

    class Cap:
        def isOpened(self): return True
        def read(self): return True, np.zeros((240, 320, 3), np.uint8)
        def release(self): pass

    monkeypatch.setattr(camera, "find_faces", lambda frame, det: [(0.4, -0.2, 0.3)])
    cam = camera.Camera(bus, {"sensors": {"camera": {"fps": 50}}})
    cam._capture_factory = Cap
    cam._detector_override = object()
    assert cam.start()
    time.sleep(0.3)
    cam.stop()
    time.sleep(0.1)
    assert seen and seen[0]["present"] and seen[0]["changed"] and seen[0]["x"] == 0.4
    assert cam.latest_frame() is None                    # nothing is kept after stopping
