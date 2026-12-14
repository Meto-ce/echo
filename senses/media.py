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
from datetime import datetime, timezone

from core.bus import MEDIA, Bus

PLAYING = "PLAYING"


def _status_playing(status) -> bool:
    if status is None:
        return False
    value = getattr(status, "value__", None)
    if value is not None:
        return int(value) == 4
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


async def snapshot(manager) -> list[dict]:
    """Every open session, in the order Windows reports them."""
    found = []
    for uid, session in _unique_ids(manager.get_sessions()):
        try:
            info = await session.try_get_media_properties_async()
            playback = session.get_playback_info()
            timeline = session.get_timeline_properties()
            playing = _status_playing(getattr(playback, "playback_status", None))
            found.append({
                "id": uid,
                "app": _pretty_app(session),
                "title": getattr(info, "title", "") or "",
                "artist": getattr(info, "artist", "") or "",
                "album": getattr(info, "album_title", "") or "",
                "playing": playing,
                "position": _live_position(timeline, playing, getattr(playback, "playback_rate", 1.0)),
                "duration": max(0.0, _seconds(getattr(timeline, "end_time", None))
                                - _seconds(getattr(timeline, "start_time", None))),
            })
        except Exception:
            continue
    return found


def read_sessions() -> list[dict]:
    Manager = _manager_module()

    async def _read():
        return await snapshot(await Manager.request_async())

    return asyncio.run(_read())


class MediaSensor:
    """Keeps a session manager alive, listens for changes, and puts the sessions on the bus."""

    def __init__(self, bus: Bus, poll_ms: int = 2000, manager_factory=None) -> None:
        self.bus = bus
        self.poll_ms = max(500, int(poll_ms))
        self._stop = threading.Event()
        self._factory = manager_factory
        self.available = manager_factory is not None or sys.platform == "win32"
        if self.available and manager_factory is None:
            try:
                _manager_module()
            except Exception:
                self.available = False
        self.thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self._current = ""
        self._hooked: set[int] = set()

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
        self.poke()

    def poke(self) -> None:
        """Ask for a refresh right away (safe from any thread, including WinRT's callbacks)."""
        if self._loop is not None and self._wake is not None:
            try:
                self._loop.call_soon_threadsafe(self._wake.set)
            except RuntimeError:
                pass

    # -- worker ---------------------------------------------------------------
    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        try:
            manager = await (self._factory() if self._factory else _manager_module().request_async())
        except Exception as error:
            print(f"[media] {error}")
            return
        self._subscribe(manager, manager_level=True)
        while not self._stop.is_set():
            self._subscribe(manager)
            await self._publish(manager)
            try:
                await asyncio.wait_for(self._wake.wait(), self.poll_ms / 1000)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            await asyncio.sleep(0.08)                    # let a burst of events settle into one read

    def _subscribe(self, manager, manager_level: bool = False) -> None:
        """Hook every change event we can; failures only cost us instant updates, never correctness."""
        handler = lambda *_: self.poke()                  # noqa: E731
        try:
            if manager_level:
                manager.add_sessions_changed(handler)
                manager.add_current_session_changed(handler)
                return
            for session in manager.get_sessions():
                if id(session) in self._hooked:
                    continue
                self._hooked.add(id(session))
                for name in ("add_media_properties_changed", "add_playback_info_changed",
                             "add_timeline_properties_changed"):
                    getattr(session, name)(handler)
        except Exception:
            pass

    async def _publish(self, manager) -> None:
        try:
            sessions = await snapshot(manager)
        except Exception as error:
            sessions = []
            print(f"[media] {error}")
        ids = [s["id"] for s in sessions]
        playing = [s for s in sessions if s["playing"]]
        if self._current in ids and (not playing or any(s["id"] == self._current for s in playing)):
            current = self._current                      # do not flap between two sessions
        elif playing:
            current = playing[0]["id"]
        else:
            current = ids[0] if ids else ""
        self._current = current
        chosen = next((s for s in sessions if s["id"] == current), {}) or {}
        self.bus.emit(MEDIA, sessions=sessions, current=current, title=chosen.get("title", ""),
                      artist=chosen.get("artist", ""), playing=bool(chosen.get("playing")))


class MediaController:
    """Play, pause, skip and seek. Every call names the session it means."""

    def __init__(self, manager_factory=None) -> None:
        self._factory = manager_factory
        self.available = manager_factory is not None or sys.platform == "win32"
        if self.available and manager_factory is None:
            try:
                _manager_module()
            except Exception:
                self.available = False

    def _with_session(self, session_id: str, action) -> str:
        if not self.available:
            return "التحكم في الميديا محتاج winrt-Windows.Media.Control"

        async def _run():
            manager = await (self._factory() if self._factory else _manager_module().request_async())
            sessions = list(manager.get_sessions())
            if not sessions:
                return "مفيش حاجة شغالة."
            chosen = find_session(sessions, session_id, fallback=manager.get_current_session())
            return await action(chosen)

        try:
            return asyncio.run(_run())
        except Exception as error:
            return f"فشل: {error}"

    def toggle(self, session_id: str = "") -> str:
        async def action(session):
            info = await session.try_get_media_properties_async()
            title = getattr(info, "title", "") or "?"
            await session.try_toggle_play_pause_async()
            return f"تشغيل/إيقاف: {title}"
        return self._with_session(session_id, action)

    def skip(self, direction: str, session_id: str = "") -> str:
        async def action(session):
            if direction == "next":
                await session.try_skip_next_async()
                return "اللي بعده"
            await session.try_skip_previous_async()
            return "اللي قبله"
        return self._with_session(session_id, action)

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
        return self._with_session(session_id, action)
