"""The media bars: real levels, a meter that never blocks the UI, and proof of play in the closed pill."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.media_support import clock_only  # noqa: E402
from senses import audio_meter  # noqa: E402


# -- the shaper ---------------------------------------------------------------
def test_quiet_audio_still_moves_the_bars():
    shaper = audio_meter.Shaper(4)
    quiet = [0.06, 0.08, 0.05, 0.07]
    for _ in range(90):                       # a second and a half of a quiet passage
        shaper.push(quiet, playing=True, dt=1 / 60)
    assert min(shaper.value) > 0.3, shaper.value       # lifted off the floor by the automatic gain


def test_loud_and_quiet_passages_both_use_the_height():
    shaper = audio_meter.Shaper(2)
    for _ in range(120):
        shaper.push([0.9, 0.2], playing=True, dt=1 / 60)
    loud = list(shaper.value)
    for _ in range(120):
        shaper.push([0.09, 0.02], playing=True, dt=1 / 60)
    quiet = list(shaper.value)
    assert loud[0] > 0.7                               # a loud passage uses the full height
    assert quiet[0] > 0.35                             # a tenth of the level still shows the shape
    assert loud[0] > quiet[0]


def test_the_bars_fall_when_nothing_plays():
    shaper = audio_meter.Shaper(2)
    for _ in range(60):
        shaper.push([0.8, 0.8], playing=True, dt=1 / 60)
    assert max(shaper.value) > 0.5
    for _ in range(60):
        shaper.push([0.8, 0.8], playing=False, dt=1 / 60)
    assert max(shaper.value) < 0.1


def test_a_shaper_ignores_junk_without_raising():
    shaper = audio_meter.Shaper(3)
    values = shaper.push(["x", None, 2.0], playing=True, dt=0.016)
    assert len(values) == 3 and all(0.0 <= v <= 1.0 for v in values)


# -- the meter ----------------------------------------------------------------
def test_the_meter_changes_from_frame_to_frame_and_stop_does_not_wait(monkeypatch):
    monkeypatch.setattr(audio_meter.sys, "platform", "linux")
    meter = audio_meter.AudioMeter()
    meter.start()
    try:
        time.sleep(0.12)
        first = meter.levels(9)
        time.sleep(0.12)
        second = meter.levels(9)
        assert first != second and max(second) > 0            # it is moving, not a still picture
        started = time.perf_counter()
        meter.stop()
        assert time.perf_counter() - started < 0.05           # the UI thread never waits for the audio device
        assert meter.playing is False
        meter.set_playing(True)                                # and it comes straight back
        assert meter.playing is True
    finally:
        meter.shutdown()


def test_the_meter_publishes_a_frame_inside_the_unit_range():
    meter = audio_meter.AudioMeter()
    meter._publish([0.4, 0.9, 0.1] + [0.0] * 13, dt=1 / 60)
    levels = meter.levels(16)
    assert len(levels) == 16 and all(0.0 <= value <= 1.0 for value in levels)
    assert meter.loudness > 0


def test_the_sensor_polls_once_a_second_while_something_plays():
    import time

    from core.bus import Bus
    from senses.media import MediaSensor

    sensor = MediaSensor(Bus(), poll_ms=4000)
    sensor._playing_any = False
    sensor._stopped_at = time.monotonic() - sensor.GRACE_SECONDS - 1
    assert sensor._interval() == 4.0
    sensor._playing_any = True
    assert sensor._interval() == sensor.PLAYING_INTERVAL_S


# -- the notch ----------------------------------------------------------------
@pytest.fixture()
def island(tmp_path, monkeypatch):
    import shutil

    import main
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    # the Windows listener says once, in one line, why it cannot listen, and that line outranks the
    # bars. A Windows runner without the winrt package raises it at startup, so these tests would be
    # reading that line instead of the bars: keep the listener out of the way here.
    monkeypatch.setattr("senses.notifications.WindowsNotifications.start", lambda self: False)
    app, widget, rt, *_ = main._make_app()
    clock_only(widget)                      # no audio device needed: the bars come from the clock tier
    widget.close_on_blur = False
    widget.show()
    yield app, widget, rt
    widget.shutdown()


PLAYING = {"sessions": [{"id": "spotify.exe", "app": "Spotify", "title": "Red Right Hand",
                         "artist": "Nick Cave", "playing": True, "position": 30.0, "duration": 200.0}],
           "current": "spotify.exe", "title": "Red Right Hand", "artist": "Nick Cave", "playing": True}


def test_the_minimised_pill_shows_moving_bars_while_media_plays(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False          # the person chose to keep the clock, say
    widget.settings["ui"]["closed_view"] = "clock"
    widget.apply_settings()
    assert widget.media_takeover is False and widget.closed_view == "clock"

    drawn = []
    original = widget._paint_mini_bars

    def spy(painter, w, h, alpha):
        drawn.append((w, h))
        original(painter, w, h, alpha)

    widget._paint_mini_bars = spy
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(400)
    widget.peek_text = ""                                    # the one-line peek comes first, by design
    widget.peek_until = 0.0
    QTest.qWait(120)
    widget.grab()                                            # forces a paint of the closed pill
    assert widget._closed_mode() == "clock"                  # the clock is still what it says
    assert drawn, "the closed pill has to draw the proof-of-play bars"
    assert max(widget.mini.value) > 0.05, widget.mini.value   # and they have real height, not a flat line


def test_media_takeover_still_turns_the_eyes_into_bars(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = True
    widget.settings["ui"]["closed_view"] = "eyes"
    widget.apply_settings()
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(600)
    assert widget._closed_mode() == "media"
    assert widget.morph.value > 0.2                          # the eyes are on their way to becoming bars
    assert max(widget.bars.value) > 0.05


def test_the_takeover_returns_when_the_listener_line_is_over(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = True
    widget.settings["ui"]["closed_view"] = "eyes"
    widget.apply_settings()
    widget.bridge.media.emit(PLAYING)
    widget.peek("حزمة winrt مش متسطبة", 250)      # the one line the notch says when it cannot listen
    QTest.qWait(100)
    assert widget._closed_mode() == "peek"        # the line is read first
    QTest.qWait(500)
    assert widget._closed_mode() == "media"       # and then the takeover takes the pill back
    assert widget.morph.value > 0.2
    assert max(widget.bars.value) > 0.05


def test_the_bars_stop_and_fall_when_the_media_does(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False
    widget.settings["ui"]["closed_view"] = "clock"
    widget.apply_settings()
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(400)
    assert widget.media_playing is True
    widget.bridge.media.emit({**PLAYING, "playing": False})
    QTest.qWait(200)
    assert widget.media_playing is False
    assert widget.meter.playing is False


def test_a_paused_frame_reaches_the_floor_inside_half_a_second():
    meter = audio_meter.AudioMeter(4)
    meter._publish_ready([0.9, 0.8, 0.7, 0.6])
    for _ in range(10):                        # half a second of idle, in the meter's own 50 ms steps
        meter._relax(0.05)
    assert max(meter.levels(4)) == 0.0         # nothing left drifting on the panel's strip
