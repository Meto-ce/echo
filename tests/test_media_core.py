"""The rebuilt media core: cheap passes, publish-on-change, ordered commands, a manager that heals."""
import asyncio
import threading
import time

from core.bus import MEDIA, Bus
from senses import media
from tests.test_media import FakeManager, FakeSession


class CountingSession(FakeSession):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.prop_reads = 0

    async def try_get_media_properties_async(self):
        self.prop_reads += 1
        return await super().try_get_media_properties_async()


def _sensor():
    bus, seen = Bus(), []
    bus.on(MEDIA, lambda **p: seen.append(p))
    return media.MediaSensor(bus, manager_factory=lambda: None), seen


def test_titles_are_read_once_not_on_every_pass():
    session = CountingSession("spotify", "Song")
    manager = FakeManager([session])
    sensor, _ = _sensor()
    for _ in range(6):
        asyncio.run(sensor._publish(manager))
    assert session.prop_reads == 1
    sensor._dirty.add("spotify")                      # the session said its properties changed
    asyncio.run(sensor._publish(manager))
    assert session.prop_reads == 2


def test_a_steady_track_is_not_republished_every_pass():
    manager = FakeManager([FakeSession("spotify", "Song")])
    sensor, seen = _sensor()
    for _ in range(8):
        asyncio.run(sensor._publish(manager))
    assert len(seen) == 1                             # the first pass; the rest changed nothing on screen
    manager.sessions[0]._info.title = "Other"
    sensor._dirty.add("spotify")
    asyncio.run(sensor._publish(manager))
    assert len(seen) == 2 and seen[-1]["title"] == "Other"


def test_a_pause_or_a_seek_is_published_at_once():
    session = FakeSession("spotify", "Song", position=10.0)
    manager = FakeManager([session])
    sensor, seen = _sensor()
    asyncio.run(sensor._publish(manager))
    session._playing = False
    asyncio.run(sensor._publish(manager))
    assert len(seen) == 2 and seen[-1]["playing"] is False
    session._playing = True
    asyncio.run(sensor._publish(manager))
    session._timeline.position = session._timeline.position.__class__(seconds=150)   # the person dragged the bar
    asyncio.run(sensor._publish(manager))
    assert seen[-1]["sessions"][0]["position"] > 100
    n = len(seen)
    asyncio.run(sensor._publish(manager))
    assert len(seen) == n


def test_rows_say_when_the_position_was_true_and_how_fast_it_runs():
    row = asyncio.run(media.snapshot(FakeManager([FakeSession("a", "T")])))[0]
    assert abs(row["stamp"] - time.time()) < 2 and row["rate"] == 1.0


def test_a_bad_manager_is_replaced():
    class Flaky(FakeManager):
        def __init__(self):
            super().__init__([FakeSession("a", "T")])
            self.broken = True

        def get_sessions(self):
            if self.broken:
                raise OSError("service restarted")
            return super().get_sessions()
    managers = [Flaky(), FakeManager([FakeSession("a", "Fresh")])]

    async def factory():
        return managers.pop(0) if len(managers) > 1 else managers[0]
    bus, seen = Bus(), []
    bus.on(MEDIA, lambda **p: seen.append(p))
    sensor = media.MediaSensor(bus, manager_factory=factory)
    sensor.start()
    deadline = time.time() + 8
    while not any(p["title"] == "Fresh" for p in seen) and time.time() < deadline:
        time.sleep(0.05)
    sensor.stop()
    assert any(p["title"] == "Fresh" for p in seen)


def test_an_unavailable_sensor_says_so_in_its_payload_state():
    sensor = media.MediaSensor(Bus())
    if not sensor.available:
        assert sensor.state == "unavailable"


# -- commands -------------------------------------------------------------------
class SlowFlipper:
    """Takes 150 ms to answer each command, and records the order they arrive in."""
    source_app_user_model_id = "x"

    def __init__(self):
        self.playing, self.log = True, []

    async def try_get_media_properties_async(self):
        return type("I", (), {"title": "T", "artist": "A", "album_title": ""})()

    def get_playback_info(self):
        playing = self.playing
        return type("P", (), {"playback_status": type("S", (), {"value__": 4 if playing else 5})(), "playback_rate": 1.0})()

    def get_timeline_properties(self):
        from datetime import datetime, timedelta, timezone
        return type("T", (), {"position": timedelta(0), "start_time": timedelta(0), "end_time": timedelta(seconds=100),
                              "last_updated_time": datetime.now(timezone.utc)})()

    async def try_play_async(self):
        await asyncio.sleep(0.15)
        self.log.append("play")
        self.playing = True
        return True

    async def try_pause_async(self):
        await asyncio.sleep(0.15)
        self.log.append("pause")
        self.playing = False
        return True

    async def try_change_playback_position_async(self, ticks):
        self.log.append(("seek", ticks))


class OneManager:
    def __init__(self, session):
        self.session = session

    def get_sessions(self):
        return [self.session]

    def get_current_session(self):
        return self.session

    def add_sessions_changed(self, handler):
        pass

    add_current_session_changed = add_sessions_changed


def _live_controller(session):
    bus = Bus()

    async def factory():
        return OneManager(session)
    sensor = media.MediaSensor(bus, manager_factory=factory)
    controller = media.MediaController(sensor=sensor)
    sensor.start()
    deadline = time.time() + 3
    while sensor.manager is None and time.time() < deadline:
        time.sleep(0.02)
    return sensor, controller


def test_commands_for_one_session_never_interleave_and_the_newest_intent_wins():
    session = SlowFlipper()
    sensor, controller = _live_controller(session)
    results = []
    threads = [threading.Thread(target=lambda f=f: results.append(f("x"))) for f in
               (controller.pause, controller.play, controller.pause)]
    for t in threads:
        t.start()
        time.sleep(0.03)
    for t in threads:
        t.join(8)
    sensor.stop()
    assert session.playing is False                          # the last click decided
    assert session.log[-1] == "pause"
    assert session.log.count("play") == 0 or session.log.index("play") < len(session.log) - 1
    assert any(r.get("superseded") for r in results)         # the middle one stepped aside


def test_a_burst_of_seeks_sends_only_the_ones_that_are_still_wanted():
    session = SlowFlipper()

    async def slow_seek(ticks, _orig=session.try_change_playback_position_async):
        await asyncio.sleep(0.15)
        await _orig(ticks)
    session.try_change_playback_position_async = slow_seek
    sensor, controller = _live_controller(session)
    threads = [threading.Thread(target=controller.seek, args=(f, "x")) for f in (0.1, 0.2, 0.3, 0.4, 0.5)]
    for t in threads:
        t.start()
        time.sleep(0.02)
    for t in threads:
        t.join(8)
    sensor.stop()
    seeks = [c for c in session.log if isinstance(c, tuple)]
    assert seeks and seeks[-1][1] == 500_000_000 and len(seeks) < 5


def test_pause_on_a_paused_player_sends_nothing():
    session = SlowFlipper()
    session.playing = False
    sensor, controller = _live_controller(session)
    result = controller.pause("x")
    sensor.stop()
    assert result["ok"] and result["playing"] is False and session.log == []


# -- perf watch ------------------------------------------------------------------
def test_stall_watch_records_where_the_ui_thread_was_stuck(tmp_path):
    from core import perf
    now = [100.0]
    watch = perf.StallWatch(tmp_path / "perf.log", threshold_ms=250, clock=lambda: now[0])
    watch.beat()
    now[0] += 0.1
    assert watch.check() is None                        # a normal gap
    now[0] += 0.5
    entry = watch.check()
    assert entry and entry["late_ms"] >= 500 and "test_stall_watch" in entry["stack"]
    assert watch.check() is None                        # the same stall is reported once
    assert "UI thread stalled" in (tmp_path / "perf.log").read_text(encoding="utf-8")
    watch.beat()
    now[0] += 1.0
    assert watch.check() is not None                    # a new one after a heartbeat


def test_timed_logs_only_slow_blocks(tmp_path):
    from core import perf
    log = tmp_path / "p.log"
    with perf.timed("quick", 500, log):
        pass
    assert not log.exists()
    with perf.timed("slow", 1, log):
        time.sleep(0.02)
    assert "slow took" in log.read_text(encoding="utf-8")
