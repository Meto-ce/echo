"""The whole media chain, end to end, with a fake Windows in place of winrt.

The unit tests around this file check one piece each: the ladder, the shaper, the
position arithmetic, the pill's pixels. That is how five rounds of "fixed" happened
while something else in the chain was still loose. This file runs the real chain
instead, from the session object to the painted pixels:

    FakeWindowsSession  (the shape winrt hands us, with a position that advances
                         with real time and a playing flag we can flip)
        -> senses.media.MediaSensor      the real one, its own thread and event loop
        -> core.bus MEDIA
        -> ui.island.Island._on_media    the real slot, on the UI thread
        -> senses.audio_meter.AudioMeter the real meter and its tier ladder
        -> ui.island.Island._tick        the real frame loop
        -> the painted pill and the media panel's progress bar, seek slider and button

Nothing here is mocked except the Windows API at the one place it enters the app
(`manager_factory`), so a hop that is not connected makes these tests fail.
"""
from __future__ import annotations

import os
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from core.bus import MEDIA  # noqa: E402
from senses import audio_meter, media  # noqa: E402
from tests.media_support import clock_only  # noqa: E402

PLAYING_VALUE = 4                     # winrt GlobalSystemMediaTransportControlsSessionPlaybackStatus
PAUSED_VALUE = 5

TITLE = "ريد ديد"
ARTIST = "SOLID"
APP = "chrome"


class FakeWindowsSession:
    """One Windows media session, shaped exactly as the sensor reads it.

    The position is a *timeline property*: Windows writes it when the session pushes a
    timeline update and leaves it alone in between, which is the whole reason the display
    has to add the wall clock itself. `get_timeline_properties()` reproduces that: a frozen
    `position` with a `last_updated_time` that says how long ago it was pushed.
    """

    def __init__(self, playing: bool = True, position: float = 10.0, duration: float = 200.0) -> None:
        self.source_app_user_model_id = APP
        self._playing = bool(playing)
        self._duration = float(duration)
        self._pushed = float(position)                  # the position Windows last wrote
        self._pushed_at = time.monotonic()
        self.calls: list[str] = []                      # every command the controller sent
        self.handlers: list = []
        self._info = SimpleNamespace(title=TITLE, artist=ARTIST, album_title="", thumbnail=None)

    # -- the position as the player sees it right now ---------------------------
    def position_now(self) -> float:
        if not self._playing:
            return self._pushed
        return min(self._duration, self._pushed + (time.monotonic() - self._pushed_at))

    def _push(self) -> None:
        """Write the timeline: what a player does on play, pause, seek or a new track."""
        self._pushed = self.position_now()
        self._pushed_at = time.monotonic()

    # -- what winrt gives the sensor --------------------------------------------
    async def try_get_media_properties_async(self):
        return self._info

    def get_playback_info(self):
        return SimpleNamespace(playback_status=SimpleNamespace(value__=PLAYING_VALUE if self._playing else PAUSED_VALUE),
                               playback_rate=1.0, controls=None)

    def get_timeline_properties(self):
        age = max(0.0, time.monotonic() - self._pushed_at)
        return SimpleNamespace(position=timedelta(seconds=self._pushed),
                               start_time=timedelta(0),
                               end_time=timedelta(seconds=self._duration),
                               last_updated_time=datetime.now(timezone.utc) - timedelta(seconds=age))

    # -- the change events the sensor hooks -------------------------------------
    def _changed(self) -> None:
        for handler in list(self.handlers):
            handler()

    def add_playback_info_changed(self, handler):
        self.handlers.append(handler)

    add_media_properties_changed = add_timeline_properties_changed = add_playback_info_changed

    # -- what a click ends up calling -------------------------------------------
    async def try_play_async(self):
        self.calls.append("play")
        if not self._playing:
            self._pushed, self._pushed_at = 0.0, time.monotonic()
        self._playing = True
        self._changed()
        return True

    async def try_pause_async(self):
        self.calls.append("pause")
        if self._playing:
            self._push()
        self._playing = False
        self._changed()
        return True

    async def try_toggle_play_pause_async(self):
        self.calls.append("toggle")
        if self._playing:
            self._push()
            self._playing = False
        else:
            self._playing = True
            self._pushed_at = time.monotonic()
        self._changed()
        return True

    async def try_change_playback_position_async(self, ticks):
        self.calls.append("seek")
        self._pushed = max(0.0, min(self._duration, ticks / 10_000_000))
        self._pushed_at = time.monotonic()

    # -- the person using the player itself ------------------------------------
    def pause_from_outside(self) -> None:
        """He paused in Spotify, or the browser tab did: the session changes, nothing in echo did."""
        if self._playing:
            self._push()
        self._playing = False
        self._changed()

    def play_from_outside(self) -> None:
        self._playing = True
        self._pushed_at = time.monotonic()
        self._changed()


class FakeWindowsManager:
    def __init__(self, session: FakeWindowsSession) -> None:
        self.session = session

    def get_sessions(self):
        return [self.session]

    def get_current_session(self):
        return self.session

    def add_sessions_changed(self, handler):
        pass

    add_current_session_changed = add_sessions_changed


class FakeWindows:
    """The injection point: the one place winrt enters the app is `MediaSensor`'s manager factory."""

    def __init__(self, session: FakeWindowsSession) -> None:
        self.manager = FakeWindowsManager(session)

    async def request_async(self):
        return self.manager


# -- the harness ---------------------------------------------------------------
@pytest.fixture
def chain(tmp_path, monkeypatch):
    """The real app, with the real sensor driving it, and only Windows faked."""
    import main

    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, _unused_sensor, _system, _log = main._make_app()

    session = FakeWindowsSession()
    sensor = media.MediaSensor(rt.bus, poll_ms=400, manager_factory=FakeWindows(session).request_async)
    island.media_sensor = sensor                     # the notch polls this one
    island.controller.attach(sensor)                 # clicks run on its loop, like the real app
    island.media_takeover = False                    # the pill keeps its own view: the bars are the proof
    island.closed_view = "clock"
    clock_only(island)                               # the clock tier: no audio device, no pycaw, no machine state
    island.show()
    sensor.start()
    QTest.qWait(500)                                 # its first pass, then the springs settle
    try:
        yield SimpleNamespace(app=app, island=island, sensor=sensor, session=session,
                              bus=rt.bus, panel=island.media_panel, meter=island.meter, rt=rt)
    finally:
        sensor.stop()
        island.shutdown()


def pill_bars(island) -> list:
    """The columns of the minimised pill's proof-of-play bars, as (top, bottom) or None.

    Reads the pixels the island actually painted, in the box `Island._paint_mini_bars`
    draws in, so a bar that is not drawn cannot pass.
    """
    image = island.grab().toImage()
    width, height = island.width(), island.height()
    left, top = int(width - 28), int(height * 0.26)
    span = max(1, int(height * 0.48))
    columns = []
    for x in range(left, min(width, left + 18)):
        bright = []
        for y in range(top, min(height, top + span)):
            colour = QColor(image.pixel(x, y))
            if colour.alpha() > 120 and colour.lightness() > 70:
                bright.append(y)
        columns.append((min(bright), max(bright)) if bright else None)
    return columns


def bar_height(columns) -> int:
    spans = [(bottom - top + 1) for column in columns if column for top, bottom in [column]]
    return max(spans) if spans else 0


# -- 0. the chain is connected, hop by hop ------------------------------------
def test_the_chain_is_connected_from_the_session_to_the_pixels(chain):
    payloads: list[dict] = []
    chain.bus.on(MEDIA, lambda **payload: payloads.append(payload))
    chain.sensor.poll_now()
    QTest.qWait(400)

    # the sensor read the fake Windows session and published it
    assert payloads, "the sensor published nothing: session -> bus is broken"
    latest = payloads[-1]
    assert latest["sessions"][0]["title"] == TITLE
    assert latest["playing"] is True
    assert latest["sessions"][0]["position"] > 10.0        # the timeline advanced with real time

    # the bus reached the notch, on the UI thread
    assert chain.island.media_playing is True
    assert chain.island.media_title == TITLE
    assert chain.island.media_app == APP

    # the notch's meter was told what to measure
    assert chain.meter.playing is True

    # the panel got the same payload through its own connection, and its strip is the notch's meter
    assert chain.panel.sessions and chain.panel.sessions[0]["title"] == TITLE
    assert chain.panel.wave.meter is chain.meter

    # and the controller a click uses is the one attached to the sensor we started
    assert chain.island.controller._sensor is chain.sensor


# -- 1. the bars move while it plays, in the meter and in the pill -------------
def test_the_bars_are_alive_while_the_session_plays(chain):
    assert chain.meter.playing is True
    assert chain.meter.source in audio_meter.SOURCES, chain.meter.source

    first = chain.meter.levels(16)
    assert max(first) > 0.05, first                    # non-zero, not a flat line
    QTest.qWait(350)
    second = chain.meter.levels(16)
    assert max(second) > 0.05, second
    assert max(abs(a - b) for a, b in zip(first, second)) > 0.02, (first, second)

    # and the pill draws them: real columns with real height, not an empty box
    QTest.qWait(120)
    drawn = pill_bars(chain.island)
    assert any(column is not None for column in drawn), drawn
    assert bar_height(drawn) >= 3, drawn
    QTest.qWait(250)
    later = pill_bars(chain.island)
    assert later != drawn, "the pill's bars did not change between two frames"


# -- 2. a pause stops everything, and the pill draws no bars at all -----------
def test_pausing_drops_the_bars_and_the_pill_stops_drawing_them(chain):
    QTest.qWait(200)
    assert max(chain.meter.levels(16)) > 0.05

    chain.session.pause_from_outside()                  # paused in the player, not in echo
    QTest.qWait(900)

    assert chain.island.media_playing is False, "the pause never reached the notch"
    assert max(chain.meter.levels(16)) < 0.05, chain.meter.levels(16)   # fallen within half a second
    QTest.qWait(400)
    assert max(chain.meter.levels(16)) < 0.05, "the bars drifted back up while paused"
    assert all(column is None for column in pill_bars(chain.island)), pill_bars(chain.island)


# -- 3. the progress bar moves while playing and holds while paused -----------
def test_the_progress_advances_while_playing_and_holds_when_paused(chain):
    island, panel = chain.island, chain.panel
    island.open_island()
    island.set_section("media")
    QTest.qWait(600)
    assert panel.isVisible()

    start_position, start_fraction = panel._position(), panel.seek.value()
    QTest.qWait(2000)
    assert panel._position() > start_position + 1.2, (start_position, panel._position())
    assert panel.seek.value() > start_fraction, (start_fraction, panel.seek.value())
    assert panel.elapsed.text() != "0:00"

    chain.session.pause_from_outside()
    QTest.qWait(900)
    held = panel._position()
    QTest.qWait(800)
    assert abs(panel._position() - held) < 0.15, (held, panel._position())


# -- 4. one click is one command, and the state flips once --------------------
def test_one_click_on_the_button_is_one_command(chain):
    island, panel, session = chain.island, chain.panel, chain.session
    island.open_island()
    island.set_section("media")
    QTest.qWait(600)
    assert session._playing is True

    session.calls.clear()
    panel.play_button.click()
    QTest.qWait(1600)

    assert session.calls == ["pause"], session.calls      # one command, named, never a second toggle
    assert session._playing is False
    assert panel._playing is False                         # the button follows the player
    QTest.qWait(600)
    assert island.media_playing is False                   # and the notch's bars followed the same state


# -- 5. every closed view draws the bars while it plays ----------------------
def test_the_pill_draws_bars_in_every_closed_view(chain):
    island = chain.island
    if island.is_open:
        island.close_island()
    island.media_takeover = False
    island.note = None
    island.peek_text = ""
    island.note_queue.clear()

    for view in ("eyes", "clock", "date", "battery", "stats"):
        island.closed_view = view
        QTest.qWait(450)                                   # the pill springs to the new view's size
        assert island.media_playing is True, view
        drawn = pill_bars(island)
        assert any(column is not None for column in drawn), (view, drawn)
        assert bar_height(drawn) >= 3, (view, drawn)
        QTest.qWait(220)
        assert pill_bars(island) != drawn, f"{view}: the pill's bars are a still picture"


# -- 6. no Windows session at all: a VLC window still drives everything --------
class EmptyWindowsManager:
    """SMTC with nothing in it: exactly what a machine playing in VLC 3 looks like."""

    def get_sessions(self):
        return []

    def get_current_session(self):
        return None

    def add_sessions_changed(self, handler):
        pass

    add_current_session_changed = add_sessions_changed


class EmptyWindows:
    async def request_async(self):
        return EmptyWindowsManager()


def test_a_vlc_window_with_no_windows_session_still_drives_the_notch(tmp_path, monkeypatch):
    import main
    from senses import players
    from tests.test_players import vlc_desktop

    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, _unused, _system, _log = main._make_app()

    desktop = vlc_desktop()
    sensor = media.MediaSensor(rt.bus, poll_ms=400, manager_factory=EmptyWindows().request_async)
    sensor.players = players.FallbackPlayers(desktop)      # the fake desktop has VLC playing a video
    island.media_sensor = sensor
    island.controller.attach(sensor)
    island.media_takeover = False
    island.closed_view = "clock"
    clock_only(island)                               # deterministic bars, whatever this machine has
    island.show()
    sensor.start()
    try:
        QTest.qWait(800)

        # the fallback found VLC and the notch believes it, even though SMTC is empty
        assert island.media_playing is True, "the VLC fallback never reached the notch"
        assert island.media_title == "Old Film"
        assert island.media_app == "vlc"

        # so the bars have something to follow, and the pill proves it
        assert max(island.meter.levels(16)) > 0.05
        drawn = pill_bars(island)
        assert any(column is not None for column in drawn), drawn
        QTest.qWait(250)
        assert pill_bars(island) != drawn

        # and a click on the panel's button becomes a media key to that window
        island.open_island()
        island.set_section("media")
        QTest.qWait(500)
        island.media_panel.play_button.click()
        QTest.qWait(1600)
        assert desktop.posted, "the click never reached the VLC window"
        assert desktop.posted[-1][1] == players.WM_APPCOMMAND
        assert desktop.posted[-1][3] >> 16 == players.MEDIA_KEY["toggle"]
    finally:
        sensor.stop()
        island.shutdown()
