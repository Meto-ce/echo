import asyncio
import time
from datetime import datetime, timedelta, timezone

from core.bus import Bus, MEDIA
from senses import media


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeSession:
    def __init__(self, app, title, playing=True, position=10.0, start=0.0, end=200.0, age=0.0):
        self.source_app_user_model_id = app
        self._info = Obj(title=title, artist="A", album_title="")
        self._playing = playing
        self._timeline = Obj(position=timedelta(seconds=position), start_time=timedelta(seconds=start),
                             end_time=timedelta(seconds=end),
                             last_updated_time=datetime.now(timezone.utc) - timedelta(seconds=age))
        self.calls = []
        self.handlers = []

    async def try_get_media_properties_async(self):
        return self._info

    def get_playback_info(self):
        return Obj(playback_status=Obj(value__=4 if self._playing else 5), playback_rate=1.0)

    def get_timeline_properties(self):
        return self._timeline

    async def try_toggle_play_pause_async(self):
        self.calls.append("toggle")

    async def try_change_playback_position_async(self, ticks):
        self.calls.append(("seek", ticks))

    def add_playback_info_changed(self, handler):
        self.handlers.append(handler)

    add_media_properties_changed = add_timeline_properties_changed = add_playback_info_changed


class FakeManager:
    def __init__(self, sessions):
        self.sessions = sessions
        self.handlers = []

    def get_sessions(self):
        return list(self.sessions)

    def get_current_session(self):
        return self.sessions[0] if self.sessions else None

    def add_sessions_changed(self, handler):
        self.handlers.append(handler)

    add_current_session_changed = add_sessions_changed


def test_two_tabs_of_one_browser_get_distinct_ids_and_the_right_one_is_controlled():
    one, two = FakeSession("chrome.exe", "Tab 1"), FakeSession("chrome.exe", "Tab 2")
    manager = FakeManager([one, two])
    rows = asyncio.run(media.snapshot(manager))
    assert [r["id"] for r in rows] == ["chrome.exe", "chrome.exe#2"]

    async def factory():
        return manager
    result = media.MediaController(factory).toggle("chrome.exe#2")
    # this fake accepts the toggle and never changes its status; it has no play/pause of its own,
    # so the retry cannot ask for one and the controller reports the truth instead of a wish
    assert two.calls == ["toggle"] and one.calls == []
    assert result["ok"] is False and result["playing"] is True


def test_duration_ignores_a_nonzero_start_and_position_moves_while_playing():
    session = FakeSession("app", "T", position=30.0, start=10.0, end=130.0, age=5.0)
    row = asyncio.run(media.snapshot(FakeManager([session])))[0]
    assert row["duration"] == 120.0
    assert 24.5 < row["position"] < 26.5                 # (30 + 5 s elapsed) - 10 s start
    paused = FakeSession("app", "T", playing=False, position=30.0, start=10.0, end=130.0, age=50.0)
    assert asyncio.run(media.snapshot(FakeManager([paused])))[0]["position"] == 20.0


def test_seek_sends_int64_ticks_not_a_timedelta():
    session = FakeSession("app", "T", start=0.0, end=200.0)

    async def factory():
        return FakeManager([session])
    media.MediaController(factory).seek(0.25, "app")
    assert session.calls == [("seek", 500_000_000)]


def test_an_event_refreshes_immediately_without_waiting_for_the_poll():
    manager = FakeManager([FakeSession("spotify", "Song")])
    bus, seen = Bus(), []
    bus.on(MEDIA, lambda **p: seen.append(p))

    async def factory():
        return manager
    sensor = media.MediaSensor(bus, poll_ms=60_000, manager_factory=factory)
    sensor.start()
    deadline = time.time() + 3
    while not seen and time.time() < deadline:
        time.sleep(0.02)
    assert seen and seen[0]["title"] == "Song"
    manager.sessions[0]._info.title = "Next song"
    start = time.time()
    manager.sessions[0].handlers[0]()                    # WinRT fires "media properties changed"
    while len(seen) < 2 and time.time() < start + 3:
        time.sleep(0.02)
    sensor.stop()
    assert len(seen) >= 2 and seen[-1]["title"] == "Next song" and time.time() - start < 1.5


def test_current_session_does_not_flap_between_two_players():
    a, b = FakeSession("a", "A"), FakeSession("b", "B")
    bus = Bus()
    sensor = media.MediaSensor(bus, manager_factory=lambda: None)
    manager = FakeManager([a, b])
    seen = []
    bus.on(MEDIA, lambda **p: seen.append(p["current"]))
    asyncio.run(sensor._publish(manager))
    manager.sessions.reverse()
    asyncio.run(sensor._publish(manager))
    assert seen == ["a", "a"]


def test_the_playing_status_is_read_from_every_shape_winrt_hands_back():
    class WithValue:
        value = 4

    class WithDunder:
        value__ = 4

    class Paused:
        value = 5

    assert media._status_playing(4) is True
    assert media._status_playing(5) is False
    assert media._status_playing(WithValue()) is True
    assert media._status_playing(WithDunder()) is True
    assert media._status_playing(Paused()) is False
    assert media._status_playing("GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING") is True
    assert media._status_playing("GlobalSystemMediaTransportControlsSessionPlaybackStatus.PAUSED") is False
    assert media._status_playing(None) is False
