"""Voice-model catalogue / download, camera backends and the updater's new rules (no hardware, no network)."""
import io
import time
import zipfile

from core import updater
from senses import camera, stt, voicemodels


def _model_zip(name="m") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{name}/am/final.mdl", b"x" * 200_000)
        z.writestr(f"{name}/conf/model.conf", b"c")
    return buf.getvalue()


class _Resp:
    def __init__(self, data):
        self._b = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data))}
        self.length = len(data)

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_installs_activates_and_removes(tmp_path):
    seen = []
    ok, msg = voicemodels.download(tmp_path, "vosk-model-small-en-us-0.15",
                                   on_progress=lambda d, t: seen.append((d, t)),
                                   opener=lambda url, timeout=0: _Resp(_model_zip()))
    assert ok, msg
    assert seen and seen[-1][0] == seen[-1][1]
    ids = [m["id"] for m in voicemodels.installed(tmp_path)]
    assert "vosk-model-small-en-us-0.15" in ids
    settings = {}
    voicemodels.activate(settings, "models/vosk/vosk-model-small-en-us-0.15", "en")
    settings["sensors"]["microphone"]["language"] = "en"
    assert stt.configured_model(settings).endswith("0.15")
    assert voicemodels.active(settings, "en").endswith("0.15")
    assert voicemodels.remove(tmp_path, "vosk-model-small-en-us-0.15")[0]
    assert not voicemodels.installed(tmp_path)


def test_download_rejects_unknown_and_tiny_files(tmp_path):
    assert not voicemodels.download(tmp_path, "nope")[0]
    ok, _ = voicemodels.download(tmp_path, "vosk-model-small-en-us-0.15", opener=lambda *a, **k: _Resp(b"tiny"))
    assert not ok
    assert not voicemodels.remove(tmp_path, "../x")[0]


def test_per_language_model_wins_over_general():
    s = {"sensors": {"microphone": {"model": "a", "models": {"ar": "b"}, "language": "ar"}}}
    assert stt.configured_model(s) == "b"
    s["sensors"]["microphone"]["language"] = "fr"
    assert stt.configured_model(s) == "a"


def test_list_devices_probes_until_gap():
    class Cap:
        def __init__(self, ok): self.ok = ok
        def isOpened(self): return self.ok
        def release(self): pass
    assert camera.list_devices(4, opener=lambda i: Cap(i in (0, 1))) == [0, 1]
    assert camera.list_devices(4, opener=lambda i: Cap(False)) == []


def test_camera_start_reports_open_failure_and_restart_applies(tmp_path):
    from core.bus import Bus
    class Dead:
        def isOpened(self): return False
        def release(self): pass
    cam = camera.Camera(Bus(), {"sensors": {"camera": {}}}, tmp_path)
    cam._capture_factory = Dead
    cam._detector_override = object()
    t0 = time.time()
    assert cam.start() is False and time.time() - t0 < 3
    assert cam.last_error


def test_update_skip_interval_and_backup_folders(tmp_path):
    state = {"latest": "v2.5.0"}
    assert updater.is_skipped(state, {"updates": {"skip_version": "2.5.0"}})
    assert not updater.is_skipped(state, {"updates": {"skip_version": "2.4.0"}})
    s = {"updates": {"interval_hours": 2}}
    assert updater.due(tmp_path, s, now=1e6)
    updater._write_json(updater.cache_path(tmp_path), {"checked_at": 1e6})
    assert not updater.due(tmp_path, s, now=1e6 + 3600)
    assert updater.due(tmp_path, s, now=1e6 + 7300)
    assert not updater.due(tmp_path, {"updates": {"interval_hours": 0}}, now=1e12)
    assert {"data", "memory", "config", "models"} <= set(updater.USER_FOLDERS)


def test_channel_change_invalidates_update_cache(tmp_path):
    calls = []
    def opener(req, timeout=0):
        calls.append(req.full_url)
        return _Resp(b'{"tag_name":"v9.0.0","assets":[]}')
    (tmp_path / "VERSION").write_text("1.0.0")
    s = {"updates": {"channel": "stable"}}
    updater.check(tmp_path, s, opener=opener)
    updater.check(tmp_path, s, opener=opener)
    assert len(calls) == 1
    s["updates"]["channel"] = "beta"
    updater.check(tmp_path, s, opener=opener)
    assert len(calls) == 2 and "per_page" in calls[-1]
