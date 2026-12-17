"""The bar-source ladder, the progress interpolation, the always-visible bars and the reconcile path."""
import asyncio
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.bus import Bus  # noqa: E402
from tests.media_support import clock_only  # noqa: E402
from senses import audio_meter, media  # noqa: E402


# -- the ladder ---------------------------------------------------------------
def test_the_first_source_that_works_is_the_one_used(monkeypatch):
    calls = []

    def session():
        calls.append("session")
        return True

    def loopback():
        calls.append("loopback")
        return True

    meter = audio_meter.AudioMeter(tiers=(session, loopback))
    meter.start()
    for _ in range(50):
        if meter.source:
            break
        time.sleep(0.02)
    meter.shutdown()
    assert calls == ["session"]
    assert meter.source == ""          # a fake tier does not name itself; the real ones do


def test_a_source_that_raises_falls_through_to_the_next_one():
    seen = []

    def broken():
        raise RuntimeError("no device")

    def works():
        seen.append("clock")
        meter._set_source("clock", "nothing to measure")
        return True

    meter = audio_meter.AudioMeter(tiers=(broken, works))
    meter.start()
    for _ in range(50):
        if meter.source:
            break
        time.sleep(0.02)
    meter.shutdown()
    assert seen == ["clock"] and meter.source == "clock"
    assert meter.source_note == "nothing to measure"


def test_a_source_that_cannot_start_is_skipped():
    def unavailable():
        return False

    def clock():
        meter._set_source("clock", "fallback")
        return True

    meter = audio_meter.AudioMeter(tiers=(unavailable, clock))
    meter.start()
    for _ in range(50):
        if meter.source:
            break
        time.sleep(0.02)
    meter.shutdown()
    assert meter.source == "clock"


def test_the_session_peak_source_needs_a_real_session():
    class NoSessions:
        error = "no audio sessions"

        def available(self):
            return True

        def peak(self, app=""):
            return None

    meter = audio_meter.AudioMeter(session_peaks=NoSessions())
    assert meter._run_session_peak() is False
    assert meter.source == ""


def test_the_session_peak_source_reads_the_loudness_of_the_playing_app():
    class Peaks:
        def __init__(self):
            self.values = [0.7, 0.4, 0.9]

        def available(self):
            return True

        def peak(self, app=""):
            return self.values.pop(0) if len(self.values) > 1 else self.values[0]

    meter = audio_meter.AudioMeter(session_peaks=Peaks())
    meter.tiers = (meter._run_session_peak, lambda: meter._run_clock())
    meter.start()
    time.sleep(0.25)
    meter.shutdown()
    assert meter.source == "session-peak"
    assert max(meter.levels(8)) > 0.05


def test_session_peaks_picks_the_app_that_is_playing():
    class Meter:
        def __init__(self, value):
            self.value = value

        def GetPeakValue(self):
            return self.value

    peaks = audio_meter.SessionPeaks(enumerator=lambda: {"spotify.exe": Meter(0.2), "chrome.exe": Meter(0.8)})
    assert peaks.peak("chrome") == pytest.approx(0.8)
    assert peaks.peak("") == pytest.approx(0.8)             # no hint: the loudest session
    assert peaks.peak("nothing") == pytest.approx(0.8)


def test_a_session_whose_process_has_no_name_still_gives_its_meter():
    class Meter:
        def GetPeakValue(self):
            return 0.7

    # psutil cannot name every session (system sounds, protected apps). Dropping those made the
    # whole tier report "no audio sessions" while the speakers were loud.
    peaks = audio_meter.SessionPeaks(enumerator=lambda: {"session0": Meter()})
    assert peaks.peak("chrome") == pytest.approx(0.7)


def test_the_output_device_meter_is_used_when_no_session_offers_one():
    class Meter:
        def GetPeakValue(self):
            return 0.42

    peaks = audio_meter.SessionPeaks(enumerator=lambda: {}, device_meter=Meter())
    assert peaks.peak("chrome") == pytest.approx(0.42)


def test_an_empty_enumeration_is_retried_on_the_interval_not_on_every_frame():
    calls = []

    def enumerator():
        calls.append(1)
        return {}

    peaks = audio_meter.SessionPeaks(enumerator=enumerator)
    peaks.peak("")
    peaks.peak("")
    peaks.peak("")
    assert len(calls) == 1                    # once, not thirty times a second


def test_a_pause_is_read_fast_for_a_moment_then_the_poll_slows_down():
    sensor = media.MediaSensor(Bus(), poll_ms=2000, manager_factory=lambda: None)
    sensor._playing_any = True
    assert sensor._interval() == sensor.PLAYING_INTERVAL_S
    sensor._playing_any = False
    sensor._stopped_at = time.monotonic()
    assert sensor._interval() == sensor.PLAYING_INTERVAL_S   # two polls to confirm a change: keep them coming
    sensor._stopped_at = time.monotonic() - sensor.GRACE_SECONDS - 1
    assert sensor._interval() == 2.0          # then the configured poll, so an idle machine stays idle


def test_the_clock_fallback_is_deterministic_and_moves_with_the_track():
    first = audio_meter.clock_frame(12.5, 8)
    assert first == audio_meter.clock_frame(12.5, 8)         # same second of the same track
    assert first != audio_meter.clock_frame(13.5, 8)
    assert all(0.0 <= value <= 1.0 for value in first)
    assert max(first) > 0.4


def test_the_meter_says_which_source_is_live():
    meter = audio_meter.AudioMeter()
    meter._set_source("clock", "nothing to measure")
    lines = meter.describe()
    assert any("bar source: clock" in line for line in lines)
    assert any("levels now" in line for line in lines)


# -- the progress bar ---------------------------------------------------------
def test_the_position_glides_between_polls():
    from ui.media_panel import interpolated_position

    assert interpolated_position(30.0, 100.0, 100.0, 200.0, True) == pytest.approx(30.0)
    assert interpolated_position(30.0, 100.0, 100.75, 200.0, True) == pytest.approx(30.75)
    assert interpolated_position(30.0, 100.0, 130.0, 200.0, True) == pytest.approx(60.0)
    assert interpolated_position(30.0, 100.0, 400.0, 50.0, True) == pytest.approx(50.0)     # never past the end
    assert interpolated_position(30.0, 100.0, 130.0, 200.0, False) == pytest.approx(30.0)   # paused: it stays


def test_the_sensor_polls_once_a_second_while_something_plays():
    sensor = media.MediaSensor(Bus(), poll_ms=4000)
    sensor._playing_any = True
    assert sensor._interval() == pytest.approx(sensor.PLAYING_INTERVAL_S)
    sensor._playing_any = False
    sensor._stopped_at = time.monotonic() - sensor.GRACE_SECONDS - 1
    assert sensor._interval() == pytest.approx(4.0)


# -- play/pause ---------------------------------------------------------------
class FlippingSession:
    """A player that really does what it is told."""

    def __init__(self, playing=True):
        self.playing = playing
        self.calls = 0

    async def try_get_media_properties_async(self):
        class Info:
            title = "T"
            artist = "A"
        return Info()

    def get_playback_info(self):
        playing = self.playing

        class Playback:
            playback_status = type("S", (), {"value__": 4 if playing else 5})()
        return Playback()

    def get_timeline_properties(self):
        from datetime import datetime, timedelta, timezone
        class Timeline:
            position = timedelta(0)
            start_time = timedelta(0)
            end_time = timedelta(seconds=100)
            last_updated_time = datetime.now(timezone.utc)
        return Timeline()

    async def try_toggle_play_pause_async(self):
        self.calls += 1
        self.playing = not self.playing
        return True

    async def try_play_async(self):
        self.calls += 1
        self.playing = True
        return True

    async def try_pause_async(self):
        self.calls += 1
        self.playing = False
        return True

    def add_playback_info_changed(self, handler):
        pass

    add_media_properties_changed = add_timeline_properties_changed = add_playback_info_changed


class StubbornSession(FlippingSession):
    """A player that accepts the call and does nothing: the case that used to leave a dead button."""

    async def try_toggle_play_pause_async(self):
        self.calls += 1
        return True


class Manager:
    def __init__(self, session):
        self.session = session

    def get_sessions(self):
        return [self.session]

    def get_current_session(self):
        return self.session

    def add_sessions_changed(self, handler):
        pass

    add_current_session_changed = add_sessions_changed


def test_play_pause_reports_the_players_real_status():
    session = FlippingSession(playing=True)

    async def factory():
        return Manager(session)

    result = media.MediaController(factory).toggle("x")
    assert result["ok"] is True and result["playing"] is False
    assert session.calls == 1


def test_a_player_that_ignores_the_toggle_gets_one_specific_play_or_pause():
    session = StubbornSession(playing=True)

    async def factory():
        return Manager(session)

    result = media.MediaController(factory).toggle("x")
    # the toggle was accepted and did nothing, so the retry asks for "pause" by name: a second
    # toggle would have started the video again, which is the two-click bug he reported
    assert result["ok"] is True and result["playing"] is False
    assert session.calls == 2


def test_play_and_pause_use_the_same_reconcile_path():
    session = FlippingSession(playing=False)

    async def factory():
        return Manager(session)

    controller = media.MediaController(factory)
    assert controller.play("x")["playing"] is True
    assert controller.pause("x")["playing"] is False


# -- the notch ----------------------------------------------------------------
PLAYING = {"sessions": [{"id": "spotify.exe", "app": "Spotify", "title": "Red Right Hand",
                         "artist": "Nick Cave", "playing": True, "position": 62.0, "duration": 224.0}],
           "current": "spotify.exe", "title": "Red Right Hand", "artist": "Nick Cave", "playing": True}


@pytest.fixture()
def island(tmp_path, monkeypatch):
    import shutil

    import main
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, widget, rt, *_ = main._make_app()
    clock_only(widget)                      # no audio device needed: the bars come from the clock tier
    widget.close_on_blur = False
    widget.show()
    yield app, widget, rt
    widget.shutdown()


@pytest.mark.parametrize("view", ["eyes", "clock", "date", "battery", "stats"])
def test_the_bars_are_drawn_in_every_closed_view_while_media_plays(island, view):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False
    widget.settings["ui"]["closed_view"] = view
    widget.apply_settings()
    drawn = []
    original = widget._paint_mini_bars
    widget._paint_mini_bars = lambda painter, w, h, alpha, right=28.0: (drawn.append(right),
                                                                       original(painter, w, h, alpha, right))
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(350)
    widget.peek_text, widget.peek_until = "", 0.0
    QTest.qWait(120)
    widget.grab()
    assert widget._closed_mode() == view
    assert drawn, f"no bars drawn in the {view} view"
    assert max(widget.mini.value) > 0.05


def test_the_bars_are_drawn_over_a_peek_line_too(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False
    widget.settings["ui"]["closed_view"] = "eyes"
    widget.apply_settings()
    drawn = []
    original = widget._paint_mini_bars
    widget._paint_mini_bars = lambda painter, w, h, alpha, right=28.0: (drawn.append(right),
                                                                       original(painter, w, h, alpha, right))
    widget.peek("♪ Red Right Hand", 4000)
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(200)
    assert widget._closed_mode() == "peek"
    widget.grab()
    assert drawn


def test_the_bars_are_drawn_beside_a_notification(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False
    widget.settings["ui"]["closed_view"] = "eyes"
    widget.apply_settings()
    drawn = []
    original = widget._paint_mini_bars
    widget._paint_mini_bars = lambda painter, w, h, alpha, right=28.0: (drawn.append(right),
                                                                       original(painter, w, h, alpha, right))
    widget.bridge.media.emit(PLAYING)
    rt.notifications.post("WhatsApp", "أحمد", "إنت فين؟")
    QTest.qWait(400)
    assert widget._closed_mode() == "note"
    widget.grab()
    assert 62 in drawn                     # left of the "+N" badge, so the two never overlap


def test_the_notch_hands_the_track_to_the_meter(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(120)
    assert widget.meter._position == pytest.approx(62.0)
    assert widget.meter._app == "Spotify"
    assert widget.meter.playing is True


def test_the_button_follows_the_player_not_the_click(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    panel = widget.media_panel
    panel.bridge_ready = True
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(150)
    panel._playing = True
    panel._want_playing = True
    panel._reconcile({"ok": False, "playing": True, "message": "اللاعب ما استجابش"})
    assert panel._playing is True and panel._want_playing is True
    assert panel.play_button.kind == "pause"
    panel._reconcile({"ok": True, "playing": False, "message": "إيقاف مؤقت"})
    assert panel._playing is False and panel.play_button.kind == "play"
    assert panel._busy_until == 0.0
