"""The five things he found in 2.5.2, each one pinned down: position, pause, clicks, the pill, clarity."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.media_support import clock_only  # noqa: E402
from senses import audio_meter, media  # noqa: E402
from ui.media_panel import StatusFilter, interpolated_position, rebase_position  # noqa: E402

PLAYING = {"sessions": [{"id": "v.exe", "app": "Chrome", "title": "ريد ديد", "artist": "SOLID",
                         "playing": True, "position": 368.0, "duration": 986.0}],
           "current": "v.exe", "title": "ريد ديد", "artist": "SOLID", "playing": True}


# -- 1. the position: re-base only when the session says something new --------
def test_a_repeated_position_does_not_reset_the_clock():
    # this is the freeze he saw: the session keeps reporting 6:08 while it plays
    changed, remembered = rebase_position(368.0, 368.0)
    assert changed is False and remembered == 368.0
    changed, remembered = rebase_position(368.0, 368.009)
    assert changed is False                     # a hair of jitter is not a new timeline


def test_a_changed_position_rebases_the_display():
    changed, remembered = rebase_position(368.0, 380.0)
    assert changed is True and remembered == 380.0
    changed, remembered = rebase_position(368.0, 20.0)      # a seek backwards is a change
    assert changed is True and remembered == 20.0


def test_the_first_position_always_rebases():
    assert rebase_position(None, 12.0) == (True, 12.0)


def test_the_bar_advances_between_polls_that_report_the_same_position(tmp_path, monkeypatch):
    import shutil

    import main
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.show()
    panel = island.media_panel
    panel.on_media(PLAYING)
    panel.on_media(PLAYING)                     # the button needs two agreeing polls
    QTest.qWait(60)
    first = panel._position()
    QTest.qWait(250)
    panel.on_media(PLAYING)                     # same reported position: the clock keeps it moving
    second = panel._position()
    assert second > first + 0.15, (first, second)
    panel.on_media({**PLAYING, "sessions": [{**PLAYING["sessions"][0], "position": 380.0}]})
    assert panel._position() == pytest.approx(380.0, abs=0.2)      # a real change re-bases
    island.shutdown()


def test_a_paused_player_holds_the_bar_still(tmp_path, monkeypatch):
    import shutil

    import main
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.show()
    panel = island.media_panel
    paused = {**PLAYING, "playing": False,
              "sessions": [{**PLAYING["sessions"][0], "playing": False}]}
    panel.on_media(PLAYING)
    panel.on_media(PLAYING)                     # two polls: the button is where the player says
    QTest.qWait(200)
    playing = panel._position()
    QTest.qWait(300)
    assert panel._position() > playing          # it is moving while the session plays
    panel.on_media(paused)                      # ONE poll: the bar stops now, not two polls later
    stopped = panel._position()
    QTest.qWait(300)
    assert panel._position() == pytest.approx(stopped, abs=0.05)
    assert panel._playing is True               # the icon still waits for the second agreeing poll
    panel.on_media(paused)
    assert panel._playing is False              # ...and then it follows
    island.shutdown()


# -- 2. bars must not move while paused ---------------------------------------
def test_the_clock_tier_does_not_publish_while_paused():
    meter = audio_meter.AudioMeter()
    meter.tiers = (lambda: meter._run_clock(),)
    meter.start()
    time.sleep(0.2)
    playing_level = max(meter.levels(8))
    meter.set_playing(False)
    time.sleep(0.6)
    paused_level = max(meter.levels(8))
    meter.shutdown()
    assert playing_level > 0.2
    assert paused_level < 0.1, paused_level        # it falls and stays down


def test_the_panel_strip_does_not_advance_while_paused(tmp_path, monkeypatch):
    import shutil

    import main
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.show()
    wave = island.media_panel.wave
    wave.set_playing(False)
    wave.show()
    QTest.qWait(120)
    phase = wave.phase
    values = list(wave.state.value)
    QTest.qWait(300)
    assert wave.phase == pytest.approx(phase)              # no animation while paused
    assert max(wave.state.value) <= max(values) + 0.001     # and the bars only fall


# -- 3. one click is one action ----------------------------------------------
class Session:
    """A player whose first command is ignored and whose second one works."""

    def __init__(self, playing=True, ignore_first=True):
        self.playing = playing
        self.ignore_first = ignore_first
        self.calls: list[str] = []

    async def try_get_media_properties_async(self):
        class Info:
            title, artist = "T", "A"
        return Info()

    def get_playback_info(self):
        playing = self.playing

        class Playback:
            playback_status = type("S", (), {"value__": 4 if playing else 5})()
        return Playback()

    def get_timeline_properties(self):
        from datetime import datetime, timedelta, timezone
        class Timeline:
            position = timedelta(seconds=10)
            start_time = timedelta(0)
            end_time = timedelta(seconds=100)
            last_updated_time = datetime.now(timezone.utc)
        return Timeline()

    async def try_toggle_play_pause_async(self):
        self.calls.append("toggle")
        if self.ignore_first:
            self.ignore_first = False
            return True                     # accepted, and then nothing happens
        self.playing = not self.playing
        return True

    async def try_play_async(self):
        self.calls.append("play")
        self.playing = True
        return True

    async def try_pause_async(self):
        self.calls.append("pause")
        self.playing = False
        return True

    def add_playback_info_changed(self, handler):
        pass

    add_media_properties_changed = add_timeline_properties_changed = add_playback_info_changed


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


def test_stopping_a_video_is_one_click_and_never_a_second_toggle():
    session = Session(playing=True)

    async def factory():
        return Manager(session)

    result = media.MediaController(factory).toggle("v")
    assert session.calls == ["toggle", "pause"]       # the retry asks for pause by name
    assert result["ok"] is True and result["playing"] is False


def test_a_player_that_obeys_the_first_toggle_gets_only_one_call():
    session = Session(playing=True, ignore_first=False)

    async def factory():
        return Manager(session)

    result = media.MediaController(factory).toggle("v")
    assert session.calls == ["toggle"]
    assert result["playing"] is False


# -- 4. the button still only moves on a confirmed status ---------------------
def test_one_disagreeing_poll_does_not_move_the_button():
    status = StatusFilter(True)
    assert status.push(False) is None
    assert status.push(True) is None
    assert status.playing is True


def test_two_polls_in_a_row_move_the_button():
    status = StatusFilter(True)
    assert status.push(False) is None
    assert status.push(False) is False


def test_a_command_answer_moves_the_button_at_once():
    status = StatusFilter(True)
    assert status.confirm(False) is False
    assert status.push(False) is None


# -- 5. the bars are there, in every closed view, and they are visible --------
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


def _bars_pixels(widget, right=28, width=18):
    """How many accent-coloured pixels are in the pill's bar box, and how tall the tallest run is."""
    image = widget.grab().toImage()
    h, w = image.height(), image.width()
    accent = widget.theme.accent.lstrip("#")
    target = (int(accent[0:2], 16), int(accent[2:4], 16), int(accent[4:6], 16))
    left = max(0, w - right)
    count = 0
    columns: dict[int, int] = {}
    for y in range(h):
        for x in range(left, min(w, left + width)):
            colour = image.pixelColor(x, y)
            if (abs(colour.red() - target[0]) + abs(colour.green() - target[1])
                    + abs(colour.blue() - target[2])) < 90 and colour.alpha() > 40:
                count += 1
                columns[x] = columns.get(x, 0) + 1
    return count, (max(columns.values()) if columns else 0)


@pytest.mark.parametrize("view", ["eyes", "clock", "date", "battery", "stats"])
def test_the_pill_draws_visible_bars_in_every_closed_view(island, view):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False
    widget.settings["ui"]["closed_view"] = view
    widget.apply_settings()
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(400)
    widget.peek_text, widget.peek_until = "", 0.0
    QTest.qWait(150)
    count, tallest = _bars_pixels(widget)
    assert widget._closed_mode() == view
    # the pill draws four bars at least 2.6 px wide and 3 px tall: ~31 px is the floor, and the
    # clock tier puts most of them well above it. Nothing here depends on a sound card.
    assert count >= 20, f"only {count} bar pixels in the {view} view"
    assert tallest >= 3, f"the tallest bar is {tallest}px in the {view} view"


def test_a_paused_pill_has_no_bars_at_all(island):
    from PySide6.QtTest import QTest

    app, widget, rt = island
    widget.settings["ui"]["media_takeover"] = False
    widget.settings["ui"]["closed_view"] = "clock"
    widget.apply_settings()
    widget.bridge.media.emit(PLAYING)
    QTest.qWait(300)
    widget.peek_text, widget.peek_until = "", 0.0
    widget.bridge.media.emit({**PLAYING, "playing": False,
                              "sessions": [{**PLAYING["sessions"][0], "playing": False}]})
    QTest.qWait(900)
    widget.peek_text, widget.peek_until = "", 0.0
    count, _tallest = _bars_pixels(widget)
    assert widget.media_playing is False
    assert count < 8, f"{count} bar pixels still drawn while paused"


def test_the_panel_strip_and_the_pill_share_the_drawing_helper():
    import inspect

    from ui import island as island_module, waveform
    assert "draw_levels" in inspect.getsource(island_module.Island._paint_mini_bars)
    assert waveform.draw_levels.__defaults__ is not None
    source = inspect.getsource(waveform.draw_levels)
    assert "min_width" in source and "bar_w = max(min_width" in source


def test_the_notch_and_the_panel_share_one_meter(tmp_path, monkeypatch):
    import shutil

    import main
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.show()
    assert island.media_panel.wave.meter is island.meter
    island.shutdown()


def test_a_peak_meter_that_stays_silent_falls_through_to_the_clock():
    class SilentPeaks:
        def available(self):
            return True

        def peak(self, app=""):
            return 0.0

    meter = audio_meter.AudioMeter(session_peaks=SilentPeaks())
    meter.tiers = (meter._run_session_peak, lambda: meter._run_clock())
    meter.start()
    for _ in range(120):
        if meter.source == "clock":
            break
        time.sleep(0.05)
    time.sleep(0.2)
    meter.shutdown()
    assert meter.source == "clock"
    assert "silence" in meter.fallback_note
    assert max(meter.levels(8)) > 0.2


def test_a_quiet_source_is_not_mistaken_for_a_dead_one():
    class QuietPeaks:
        def available(self):
            return True

        def peak(self, app=""):
            return 0.02

    meter = audio_meter.AudioMeter(session_peaks=QuietPeaks())
    meter.tiers = (meter._run_session_peak, lambda: meter._run_clock())
    meter.start()
    time.sleep(0.5)
    running = meter.source
    meter.shutdown()
    assert running == "session-peak"
