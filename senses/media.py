"""
Every Windows media session, read and controlled.

The sensor keeps one Windows session manager alive and subscribes to its change
events, so a pause, a new track or a new tab shows up in the notch immediately;
a slow poll underneath only keeps the progress bar honest.

A music app and a browser tab both publish here, so the notch does not care
where the sound comes from. The sensor only reads; MediaController acts, and
both go through the same session ids so a click on a chip hits the right one.
"""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from datetime import datetime, timezone

from core.bus import MEDIA, Bus
from senses import players as players_mod

PLAYING = "PLAYING"

# WinRT answers in microseconds when it answers at all; a player that is closing, or a
# manager that is wedged, can leave an operation pending forever. nova-island polls the
# operation's status and cancels it after a limit (media.rs `wait`); asyncio gives the same
# guarantee with wait_for, and the pass then simply carries on without that value.
MANAGER_TIMEOUT_S = 8.0
PROPS_TIMEOUT_S = 3.0
ART_TIMEOUT_S = 3.0

# Album art lives here, not in the bus payload: a 100 KB JPEG copied through a Qt signal every poll is
# pure waste. A session row carries `art_key`; the panel looks the bytes up with `art_bytes(key)`.
_ART: dict[str, bytes] = {}
_ART_LIMIT = 24


def art_bytes(key: str) -> bytes | None:
    return _ART.get(key) if key else None


def _remember_art(key: str, data: bytes) -> None:
    _ART[key] = data
    while len(_ART) > _ART_LIMIT:
        _ART.pop(next(iter(_ART)))


async def _read_thumbnail(info) -> bytes | None:
    """The cover image of a session as raw bytes (PNG/JPEG), or None. Needs winrt-Windows.Storage.Streams."""
    ref = getattr(info, "thumbnail", None)
    if ref is None:
        return None
    try:
        from winrt.windows.storage.streams import Buffer, InputStreamOptions
        from winrt.windows.storage.streams import DataReader
        stream = await ref.open_read_async()
        size = int(stream.size)
        if size <= 0 or size > 6_000_000:
            return None
        buffer = Buffer(size)
        await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
        reader = DataReader.from_buffer(buffer)
        data = bytearray(buffer.length)
        reader.read_bytes(data)
        return bytes(data)
    except Exception:
        return None


def _controls(playback) -> dict:
    """What this session says it can do. Browsers often cannot seek or skip; the panel greys those out."""
    controls = getattr(playback, "controls", None)
    if controls is None:
        return {"can_toggle": True, "can_next": True, "can_prev": True, "can_seek": True}

    def flag(name: str, default: bool = True) -> bool:
        value = getattr(controls, name, None)
        return default if value is None else bool(value)

    return {
        "can_toggle": flag("is_play_pause_toggle_enabled") or flag("is_play_enabled") or flag("is_pause_enabled"),
        "can_next": flag("is_next_enabled"),
        "can_prev": flag("is_previous_enabled"),
        "can_seek": flag("is_playback_position_enabled"),
    }


def _status_playing(status) -> bool:
    """Is this playback status PLAYING?

    winrt hands back an enum, and which attribute carries the number has changed between
    versions: `value__` on the old projection, a plain int or `value` on the new one. A wrong
    read here means the notch believes nothing is playing, so every shape is tried before the
    name is.
    """
    if status is None:
        return False
    for attribute in ("value__", "value"):
        value = getattr(status, attribute, None)
        if value is not None:
            try:
                return int(value) == 4
            except (TypeError, ValueError):
                pass
    try:
        return int(status) == 4
    except (TypeError, ValueError):
        pass
    return str(status).upper().endswith(PLAYING)


def _pretty_app(session) -> str:
    raw = getattr(session, "source_app_user_model_id", "") or ""
    if "!" in raw:
        raw = raw.split("!")[-1]
    if raw.lower().endswith(".exe"):
        raw = raw[:-4]
    return raw.replace("_", " ").strip()


def _manager_module():
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as Manager,
    )
    return Manager


def _seconds(delta) -> float:
    try:
        return float(delta.total_seconds())
    except Exception:
        return 0.0


def _unique_ids(sessions) -> list[tuple[str, object]]:
    """(id, session) pairs. Two tabs of one browser share an app id, so repeats get '#2', '#3' ..."""
    seen: dict[str, int] = {}
    out = []
    for session in sessions:
        base = getattr(session, "source_app_user_model_id", "") or ""
        seen[base] = seen.get(base, 0) + 1
        out.append((base if seen[base] == 1 else f"{base}#{seen[base]}", session))
    return out


def find_session(sessions, session_id: str, fallback=None):
    pairs = _unique_ids(sessions)
    if session_id:
        for uid, session in pairs:
            if uid == session_id:
                return session
    return fallback if fallback is not None else (pairs[0][1] if pairs else None)


def _live_position(timeline, playing: bool, rate) -> float:
    """The position *now*: Windows reports it as of `last_updated_time`, so add the time since."""
    start = _seconds(getattr(timeline, "start_time", None))
    position = _seconds(getattr(timeline, "position", None))
    end = _seconds(getattr(timeline, "end_time", None))
    if playing:
        stamp = getattr(timeline, "last_updated_time", None)
        try:
            elapsed = (datetime.now(timezone.utc) - stamp).total_seconds() if stamp is not None else 0.0
        except Exception:
            elapsed = 0.0
        position += max(0.0, min(elapsed, 3600.0)) * float(rate or 1.0)
    position -= start
    duration = max(0.0, end - start)
    return min(position, duration) if duration else max(0.0, position)


async def snapshot(manager, want_art: bool = False, art_seen: dict | None = None,
                   cache: dict | None = None, dirty: set | None = None) -> list[dict]:
    """Every open session, in the order Windows reports them.

    A session that fails to read is skipped, but only itself: one broken tab never blanks the panel.

    With a `cache` (the sensor's), the slow part - the title, artist and cover, an async WinRT call per
    session - is read once and again only when `dirty` says that session's properties changed. What is
    read on every pass is the cheap synchronous part: status and timeline. That is what lets the sensor
    look at a playing track every second without it costing anything.
    """
    found = []
    for uid, session in _unique_ids(manager.get_sessions()):
        try:
            playback = session.get_playback_info()
            timeline = session.get_timeline_properties()
            playing = _status_playing(getattr(playback, "playback_status", None))
            props = None
            if cache is not None and uid in cache and not (dirty and (uid in dirty or "*" in dirty)):
                props = cache[uid]
            if props is None:
                try:
                    info = await asyncio.wait_for(session.try_get_media_properties_async(), PROPS_TIMEOUT_S)
                except asyncio.TimeoutError:
                    continue                              # a session that will not answer is skipped, not waited on
                props = {"title": getattr(info, "title", "") or "", "artist": getattr(info, "artist", "") or "",
                         "album": getattr(info, "album_title", "") or "", "art_key": ""}
                title, artist = props["title"], props["artist"]
                if want_art and (title or artist):
                    key = f"{uid}|{title}|{artist}"
                    if key in _ART:
                        props["art_key"] = key
                    elif art_seen is None or key not in art_seen:
                        if art_seen is not None:
                            art_seen[key] = True          # ask once per track, even when there is no cover
                        try:
                            data = await asyncio.wait_for(_read_thumbnail(info), ART_TIMEOUT_S)
                        except asyncio.TimeoutError:
                            data = None
                        if data:
                            _remember_art(key, data)
                            props["art_key"] = key
                if cache is not None:
                    cache[uid] = props
            title, artist = props["title"], props["artist"]
            rate = float(getattr(playback, "playback_rate", None) or 1.0)
            row = {
                "id": uid,
                "app": _pretty_app(session),
                "title": title,
                "artist": artist,
                "album": props["album"],
                "playing": playing,
                "rate": rate,
                "stamp": time.time(),                 # when `position` was true: the panel adds the time since
                "position": _live_position(timeline, playing, rate),
                "duration": max(0.0, _seconds(getattr(timeline, "end_time", None))
                                - _seconds(getattr(timeline, "start_time", None))),
                "art_key": props["art_key"],
            }
            row.update(_controls(playback))
            found.append(row)
        except Exception:
            continue
    return found


def read_sessions() -> list[dict]:
    Manager = _manager_module()

    async def _read():
        return await snapshot(await Manager.request_async())

    return asyncio.run(_read())


class MediaSensor:
    """Keeps a session manager alive, listens for changes, and puts the sessions on the bus.

    How it stays cheap and dependable:

    * events first - a pause, a new track or a new tab wakes it at once; the timer underneath
      is only a safety net (once a second while something plays, `poll_ms` when nothing does);
    * what a session is called (title, artist, cover) is read from WinRT once and again only when
      that session says its properties changed; each pass otherwise reads two cheap properties;
    * a pass publishes only when something the screen shows has changed, or the position has
      drifted from where a clock running since the last publish would be (a seek), or every few
      seconds as a heartbeat. The panel and the notch run the clock between publishes, so a steady
      track costs the UI nothing;
    * if the Windows manager goes bad it is thrown away and asked for again, with backoff.
    """

    HEARTBEAT_S = 5.0
    DRIFT_S = 1.2
    PLAYING_INTERVAL_S = 1.0
    GRACE_SECONDS = 3.0                              # keep reading fast for this long after a stop
    MAX_BAD_PASSES = 3

    def __init__(self, bus: Bus, poll_ms: int = 2000, manager_factory=None, album_art: bool = True) -> None:
        self.bus = bus
        self.album_art = bool(album_art)
        self._art_seen: dict[str, bool] = {}
        self._props: dict[str, dict] = {}                # session id -> title/artist/album/art_key
        self._dirty: set[str] = {"*"}                    # ids whose properties must be read again
        self.manager = None                              # the live session manager, for MediaController
        self.players = players_mod.FallbackPlayers()      # VLC/AIMP/Winamp/MPC-HC: players with no session at all
        self.state = "starting"                          # starting | ok | retrying | unavailable
        self.last_error = ""
        self.poll_ms = max(500, int(poll_ms))
        self._stop = threading.Event()
        self._factory = manager_factory
        self.available = manager_factory is not None or sys.platform == "win32"
        if self.available and manager_factory is None:
            try:
                _manager_module()
            except Exception:
                self.available = False
        if not self.available:
            self.state = "unavailable"
        self.thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self._current = ""
        self._playing_any = False
        self._stopped_at = 0.0                       # when playback last stopped (fast cadence grace)
        self._hooked: dict[str, list] = {}               # session id -> [(session, event name, token)]
        self._last_sig = None                            # what the last publish looked like
        self._last_rows: dict[str, dict] = {}
        self._last_at = 0.0
        self._force = True
        self.published = 0                               # how many times the bus was told (tests, diagnostics)

    def start(self) -> None:
        if not self.available:
            print("[media] winrt-Windows.Media.Control مش متاح، السنسور مقفول")
            return
        if self.thread is not None:
            return
        self.thread = threading.Thread(target=lambda: asyncio.run(self._main()), name="echo-media", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.poke()

    def poll_now(self) -> None:
        self._force = True
        self.poke()

    def poke(self) -> None:
        """Ask for a refresh right away (safe from any thread, including WinRT's callbacks)."""
        if self._loop is not None and self._wake is not None:
            try:
                self._loop.call_soon_threadsafe(self._wake.set)
            except RuntimeError:
                pass

    # -- worker ---------------------------------------------------------------
    async def _get_manager(self):
        delay = 2.0
        while not self._stop.is_set():                           # Windows may not be ready yet: retry, do not die
            try:
                manager = await asyncio.wait_for(
                    self._factory() if self._factory else _manager_module().request_async(), MANAGER_TIMEOUT_S)
                if manager is not None:
                    self.state, self.last_error = "ok", ""
                    return manager
                raise RuntimeError("no session manager")
            except Exception as error:
                self.state, self.last_error = "retrying", f"{type(error).__name__}: {error}"
                print(f"[media] {self.last_error}")
                await asyncio.sleep(delay)
                delay = min(30.0, delay * 2)
        return None

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        while not self._stop.is_set():
            manager = await self._get_manager()
            if manager is None:
                return
            self.manager = manager
            self._hooked.clear()
            self._dirty.add("*")
            self._subscribe(manager, manager_level=True)
            bad = 0
            while not self._stop.is_set() and bad < self.MAX_BAD_PASSES:
                try:
                    self._subscribe(manager)
                    await self._publish(manager)
                    bad = 0
                except Exception as error:                       # one bad pass must not end the sensor
                    bad += 1
                    self.last_error = f"{type(error).__name__}: {error}"
                try:
                    await asyncio.wait_for(self._wake.wait(), self._interval())
                except asyncio.TimeoutError:
                    pass
                self._wake.clear()
                await asyncio.sleep(0.08)                # let a burst of events settle into one read
            if bad >= self.MAX_BAD_PASSES:                   # the manager itself is bad: build a new one
                self.manager, self.state = None, "retrying"
                self._props.clear()
                await asyncio.sleep(1.0)

    def _interval(self) -> float:
        """How long to wait before reading again. Events wake the loop sooner; this is the safety net:
        once a second while something plays (a seek in the player is noticed within it), `poll_ms` when
        nothing does, so an idle machine stays idle.

        The fast cadence is kept for a few seconds after playback stops, because the panel confirms a
        change from two polls in a row: dropping to `poll_ms` the instant a track ends made a pause
        take two seconds to reach the button and the progress bar, and a resume just as long to come
        back.
        """
        if self._playing_any or (time.monotonic() - self._stopped_at) < self.GRACE_SECONDS:
            return self.PLAYING_INTERVAL_S
        return max(1.0, self.poll_ms / 1000)

    def _subscribe(self, manager, manager_level: bool = False) -> None:
        """Hook every change event we can; failures only cost us instant updates, never correctness.

        Hooks are keyed by the session id (the WinRT wrapper objects are new on every get_sessions(), so
        id() of them is meaningless and the old set grew forever). When a session goes away its
        hooks are removed, so nothing accumulates over a long run.
        """
        def everything(*_):
            self._dirty.add("*")
            self._force = True
            self.poke()
        try:
            if manager_level:
                manager.add_sessions_changed(everything)
                manager.add_current_session_changed(everything)
                return
            live = dict(_unique_ids(manager.get_sessions()))
            for uid in [u for u in self._hooked if u not in live]:
                for session, name, token in self._hooked.pop(uid):
                    try:
                        getattr(session, name.replace("add_", "remove_"))(token)
                    except Exception:
                        pass
                self._props.pop(uid, None)
            for uid, session in live.items():
                if uid in self._hooked:
                    continue
                def props_changed(*_, uid=uid):
                    self._dirty.add(uid)
                    self.poke()
                def state_changed(*_):
                    self.poke()
                entries = []
                for name, handler in (("add_media_properties_changed", props_changed),
                                      ("add_playback_info_changed", state_changed),
                                      ("add_timeline_properties_changed", state_changed)):
                    try:
                        entries.append((session, name, getattr(session, name)(handler)))
                    except Exception:
                        continue
                self._hooked[uid] = entries
        except Exception:
            pass

    @staticmethod
    def _signature(rows: list[dict], current: str) -> tuple:
        """Everything the screen shows except the moving position."""
        return (current, tuple((r["id"], r["app"], r["title"], r["artist"], r["playing"], r["duration"],
                                r["art_key"], r.get("can_toggle"), r.get("can_next"), r.get("can_prev"),
                                r.get("can_seek"), r.get("rate")) for r in rows))

    def _drifted(self, rows: list[dict]) -> bool:
        """True when a session's position is not where a clock started at the last publish would put it."""
        for row in rows:
            before = self._last_rows.get(row["id"])
            if before is None:
                return True
            expected = before["position"]
            if before["playing"]:
                expected += max(0.0, row["stamp"] - before["stamp"]) * float(before.get("rate") or 1.0)
            if abs(row["position"] - expected) > self.DRIFT_S:
                return True
        return False

    async def _publish(self, manager) -> None:
        dirty = set(self._dirty)
        self._dirty -= dirty
        try:
            sessions = await snapshot(manager, want_art=self.album_art, art_seen=self._art_seen,
                                      cache=self._props, dirty=dirty)
        except Exception as error:                       # the manager itself failed: _main counts it and rebuilds
            self.last_error = f"{type(error).__name__}: {error}"
            raise
        if len(self._art_seen) > 200:
            self._art_seen.clear()
        if not any(s["playing"] for s in sessions):
            # SMTC has nothing playing (VLC 3 and Winamp publish no session at all). Ask the
            # fallbacks; they feed the same rows, so the rest of the pipeline needs no special case.
            extra = self.players.read()
            if extra is not None and (extra["playing"] or not sessions):
                sessions.append(extra)
        ids = [s["id"] for s in sessions]
        playing = [s for s in sessions if s["playing"]]
        if self._current in ids and (not playing or any(s["id"] == self._current for s in playing)):
            current = self._current                      # do not flap between two sessions
        elif playing:
            current = playing[0]["id"]
        else:
            current = ids[0] if ids else ""
        self._current = current
        was_playing = self._playing_any
        self._playing_any = bool(playing)
        if was_playing and not self._playing_any:
            self._stopped_at = time.monotonic()
        signature = self._signature(sessions, current)
        now = time.monotonic()
        if not (self._force or signature != self._last_sig or now - self._last_at >= self.HEARTBEAT_S
                or self._drifted(sessions)):
            return                                       # nothing the screen shows has changed
        self._force, self._last_sig, self._last_at = False, signature, now
        self._last_rows = {s["id"]: s for s in sessions}
        chosen = next((s for s in sessions if s["id"] == current), {}) or {}
        self.published += 1
        self.bus.emit(MEDIA, sessions=sessions, current=current, title=chosen.get("title", ""),
                      artist=chosen.get("artist", ""), playing=bool(chosen.get("playing")),
                      state=self.state, error=self.last_error if not sessions else "")


class MediaController:
    """Play, pause, skip and seek. Every call names the session it means.

    When it is built with the running `MediaSensor`, calls run on the sensor's event loop against its
    already-open session manager (a few ms) instead of opening a new loop and a new manager per click.

    Commands for one session never interleave, and the newest intent wins: while a play/pause is
    waiting its turn a newer play/pause for the same session replaces it, and a seek that is still
    waiting is dropped when a newer seek arrives (dragging the slider sends many). A superseded
    command answers {"ok": True, "playing": None, "superseded": True} so the panel keeps what is on
    screen and lets the newest command report.
    """

    def __init__(self, manager_factory=None, sensor: "MediaSensor | None" = None) -> None:
        self._factory = manager_factory
        self._sensor = sensor
        self._gen: dict[tuple[str, str], int] = {}
        self._gen_lock = threading.Lock()
        self._locks: dict[tuple[int, str], asyncio.Lock] = {}
        self.available = manager_factory is not None or sensor is not None or sys.platform == "win32"
        if self.available and manager_factory is None and sensor is None:
            try:
                _manager_module()
            except Exception:
                self.available = False

    def attach(self, sensor: "MediaSensor") -> None:
        self._sensor = sensor

    # -- plumbing -------------------------------------------------------------
    def _ticket(self, session_id: str, kind: str) -> int:
        with self._gen_lock:
            key = (session_id, kind)
            self._gen[key] = self._gen.get(key, 0) + 1
            return self._gen[key]

    def _stale(self, session_id: str, kind: str, ticket: int) -> bool:
        with self._gen_lock:
            return self._gen.get((session_id, kind), 0) != ticket

    def _run(self, make, timeout: float):
        """Run `make(manager)` (a coroutine function) on the sensor's loop if it is up, else on its own."""
        sensor = self._sensor
        if sensor is not None and sensor._loop is not None and sensor.manager is not None \
                and sensor.thread is not None and sensor.thread.is_alive():
            future = asyncio.run_coroutine_threadsafe(make(sensor.manager), sensor._loop)
            try:
                return future.result(timeout=timeout)
            finally:
                sensor.poll_now()                        # show the new state without waiting for the poll
        return asyncio.run(make(None))

    async def _manager(self, manager):
        if manager is not None:
            return manager
        return await (self._factory() if self._factory else _manager_module().request_async())

    async def _serialised(self, session_id: str, kind: str, ticket: int, body):
        """Wait for this session's turn; give up if a newer command of the same kind queued behind us."""
        loop = asyncio.get_running_loop()
        lock = self._locks.setdefault((id(loop), session_id), asyncio.Lock())
        async with lock:
            if self._stale(session_id, kind, ticket):
                return {"ok": True, "playing": None, "superseded": True, "message": ""}
            return await body()

    def _with_session(self, session_id: str, action, kind: str = "other") -> str:
        if not self.available:
            return "التحكم في الميديا محتاج winrt-Windows.Media.Control"
        ticket = self._ticket(session_id, kind)

        async def make(manager=None):
            manager = await self._manager(manager)

            async def body():
                sessions = list(manager.get_sessions())
                if not sessions:
                    return "مفيش حاجة شغالة."
                chosen = find_session(sessions, session_id, fallback=manager.get_current_session())
                return await action(chosen)
            result = await self._serialised(session_id, kind, ticket, body)
            return "" if isinstance(result, dict) and result.get("superseded") else result
        try:
            return self._run(make, 6.0)
        except Exception as error:
            return f"فشل: {error}"

    # -- play / pause -----------------------------------------------------------
    def toggle(self, session_id: str = "") -> dict:
        return self._command(session_id, "toggle")

    def play(self, session_id: str = "") -> dict:
        return self._command(session_id, "play")

    def pause(self, session_id: str = "") -> dict:
        return self._command(session_id, "pause")

    def _fallback(self, session_id: str, action: str) -> dict:
        """A click aimed at VLC/AIMP/Winamp/MPC-HC: one command to that window, then what it says now."""
        players = getattr(self._sensor, "players", None)
        if players is None:
            return {"ok": False, "playing": None, "message": "مفيش تحكم للاعبين دول."}
        now = players.read() or {}
        playing = bool(now.get("playing"))
        want = (not playing) if action == "toggle" else (action == "play")
        if action in ("next", "prev"):
            sent = players.command(action)
            return {"ok": sent, "playing": playing, "message": "اللي بعده" if action == "next" else "اللي قبله"}
        if want == playing:                                  # already there: do not toggle away from it
            return {"ok": True, "playing": playing, "message": "تشغيل" if playing else "إيقاف مؤقت"}
        sent = players.command("toggle")
        for _ in range(6):                                   # VLC needs a moment to open or close its stream
            time.sleep(0.15)
            now = players.read() or {}
            if bool(now.get("playing")) == want:
                return {"ok": True, "playing": want, "message": "تشغيل" if want else "إيقاف مؤقت"}
        return {"ok": bool(sent), "playing": bool(now.get("playing")),
                "message": "اللاعب ما استجابش" if sent else "مش لاقي نافذة اللاعب."}

    def _command(self, session_id: str, action: str) -> dict:
        """Play or pause, then read the session's real status, and retry once if it did not take.

        Returns {ok, playing, message}: `playing` is what the session says now, not what we
        hoped for, so the button can follow the player instead of the click.
        """
        if session_id.startswith("player:"):
            return self._fallback(session_id, action)
        if not self.available:
            return {"ok": False, "playing": None,
                    "message": "التحكم في الميديا محتاج winrt-Windows.Media.Control"}
        ticket = self._ticket(session_id, "state")

        async def make(manager=None):
            manager = await self._manager(manager)

            async def body():
                sessions = list(manager.get_sessions())
                if not sessions:
                    return {"ok": False, "playing": None, "message": "مفيش حاجة شغالة."}
                session = find_session(sessions, session_id, fallback=manager.get_current_session())
                if session is None:
                    return {"ok": False, "playing": None, "message": "مش لاقي الجلسة دي."}

                def status() -> bool:
                    try:
                        return _status_playing(getattr(session.get_playback_info(), "playback_status", None))
                    except Exception:
                        return False

                before = status()
                want = (not before) if action == "toggle" else (action == "play")
                if action != "toggle" and before == want:       # already there: nothing to send
                    return {"ok": True, "playing": want, "message": "تشغيل" if want else "إيقاف مؤقت"}
                problem = ""
                # One click is one action. The first call is the toggle the button promises; if the
                # player has not reported the new state after 400 ms, the second call asks for the
                # state we want by name (play or pause), never a second toggle - a second toggle is
                # what made stopping a video take two clicks.
                for attempt in range(2):
                    try:
                        if attempt == 0 and action == "toggle":
                            accepted = await session.try_toggle_play_pause_async()
                        elif want:
                            accepted = await session.try_play_async()
                        else:
                            accepted = await session.try_pause_async()
                        if accepted is False and attempt == 1:
                            problem = "اللاعب رفض الأمر"
                    except Exception as error:
                        problem = f"{type(error).__name__}: {error}"
                    await asyncio.sleep(0.4 if attempt == 0 else 0.25)   # players report a beat late
                    if status() == want:
                        return {"ok": True, "playing": want, "message": "تشغيل" if want else "إيقاف مؤقت"}
                    if self._stale(session_id, "state", ticket):          # the person already changed their mind
                        return {"ok": True, "playing": None, "superseded": True, "message": ""}
                now = status()
                return {"ok": False, "playing": now,
                        "message": (f"اللاعب ما استجابش ({'شغال' if now else 'واقف'})"
                                    + (f": {problem}" if problem else ""))}
            return await self._serialised(session_id, "state", ticket, body)
        try:
            return self._run(make, 10.0)
        except Exception as error:
            return {"ok": False, "playing": None, "message": f"فشل: {error}"}

    # -- skip / seek ------------------------------------------------------------
    def skip(self, direction: str, session_id: str = "") -> str:
        async def action(session):
            if direction == "next":
                await session.try_skip_next_async()
                return "اللي بعده"
            await session.try_skip_previous_async()
            return "اللي قبله"
        return self._with_session(session_id, action, kind="skip")

    def seek(self, fraction: float, session_id: str = "") -> str:
        fraction = max(0.0, min(1.0, float(fraction)))

        async def action(session):
            timeline = session.get_timeline_properties()
            start = _seconds(getattr(timeline, "start_time", None))
            total = _seconds(getattr(timeline, "end_time", None)) - start
            if total <= 0:
                return "مفيش مدة معروفة"
            seconds = start + total * fraction
            await session.try_change_playback_position_async(int(seconds * 10_000_000))   # Int64, 100 ns ticks
            return f"{int(seconds - start)} ثانية"
        return self._with_session(session_id, action, kind="seek")

    def seek_by(self, delta_seconds: float, session_id: str = "") -> str:
        """Jump forward or back by a number of seconds, from the live position."""
        async def action(session):
            timeline = session.get_timeline_properties()
            start = _seconds(getattr(timeline, "start_time", None))
            end = _seconds(getattr(timeline, "end_time", None))
            if end - start <= 0:
                return "مفيش مدة معروفة"
            playback = session.get_playback_info()
            playing = _status_playing(getattr(playback, "playback_status", None))
            now = _live_position(timeline, playing, getattr(playback, "playback_rate", 1.0)) + start
            target = max(start, min(end, now + float(delta_seconds)))
            await session.try_change_playback_position_async(int(target * 10_000_000))
            return f"{int(target - start)} ثانية"
        return self._with_session(session_id, action, kind="seek")
