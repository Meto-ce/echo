"""What is playing right now, and the controls for it.

Two providers, best first:

* ``smtc``  - Windows' own media session API (what the volume flyout uses):
              title, artist, cover art, position, seek and transport controls.
* ``title`` - reads the window title of a known player. No package needed,
              gives a track name; controls fall back to the media keys.

The provider runs on its own thread so a slow or hung player can never stall a
frame. Everything the UI reads is a plain snapshot dict, and commands return
immediately: the button reacts at once and the real state follows.
"""
from __future__ import annotations

import ctypes
import hashlib
import importlib
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .win import (IS_WINDOWS, NO_WINDOW, VK_MEDIA_NEXT, VK_MEDIA_PLAY_PAUSE, VK_MEDIA_PREV,
                  press_key)

EMPTY = {
    "has_session": False,
    "title": "",
    "artist": "",
    "album": "",
    "app": "",
    "art": "",
    "playing": False,
    "position": 0.0,
    "position_at": 0.0,
    "duration": 0.0,
    "can_seek": False,
    "source": "none",
}

KNOWN_PLAYERS = (
    "spotify", "vlc", "windows media player", "media player", "foobar2000", "musicbee",
    "aimp", "mpc-hc", "groove", "itunes", "amazon music", "deezer", "tidal", "youtube music",
    "youtube", "soundcloud", "bandcamp", "audiomack", "apple music",
)

BROWSERS = ("google chrome", "mozilla firefox", "microsoft edge", "microsoft\u200b edge",
            "brave", "opera", "vivaldi")

# Windows' own media session API. pywinrt ships it in pieces; winsdk is a single
# wheel, so it is the second try when the first has no build for this Python.
MEDIA_PACKAGES = (
    ("winrt-Windows.Media.Control", "winrt-Windows.Foundation",
     "winrt-Windows.Foundation.Collections", "winrt-Windows.Storage.Streams"),
    ("winsdk",),
)

_STATUS_PLAYING = 4
_TICKS_PER_SECOND = 10_000_000
_MEDIA_KEYS = {"playpause": VK_MEDIA_PLAY_PAUSE, "next": VK_MEDIA_NEXT, "prev": VK_MEDIA_PREV}


def _clean(value) -> str:
    return (value or "").strip()


def _seconds(value) -> float:
    if value is None:
        return 0.0
    try:
        if hasattr(value, "total_seconds"):
            return float(value.total_seconds())
        if hasattr(value, "duration"):          # raw WinRT TimeSpan
            return float(value.duration) / _TICKS_PER_SECOND
        return float(value) / _TICKS_PER_SECOND
    except (TypeError, ValueError, OverflowError):
        return 0.0


def live_position(snapshot: dict, now: float | None = None) -> float:
    """The position this instant: players only report it every few seconds."""
    position = float(snapshot.get("position") or 0.0)
    stamp = float(snapshot.get("position_at") or 0.0)
    duration = float(snapshot.get("duration") or 0.0)
    if snapshot.get("playing") and stamp > 0:
        position += max(0.0, (time.monotonic() if now is None else now) - stamp)
    if duration > 0:
        position = min(position, duration)
    return max(0.0, position)


def _winrt(module: str):
    """Import `windows.<module>` from whichever projection is installed."""
    last = None
    for root in ("winrt", "winsdk"):
        try:
            return importlib.import_module(f"{root}.windows.{module}")
        except Exception as exc:  # noqa: BLE001 - try the next projection
            last = exc
    raise ImportError(str(last))


def _has(module: str) -> bool:
    try:
        _winrt(module)
        return True
    except ImportError:
        return False


class Provider:
    name = "none"
    failed = False

    def start(self) -> None:
        pass

    def snapshot(self) -> dict:
        return dict(EMPTY)

    def command(self, action: str) -> bool:
        code = _MEDIA_KEYS.get(action)
        return press_key(code) if code else False

    def stop(self) -> None:
        pass


class _ThreadedProvider(Provider):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = dict(EMPTY)
        self._thread = None
        self._stop = threading.Event()

    def start(self) -> None:
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, name=self.name, daemon=True)
        self._thread.start()

    def _publish(self, state: dict) -> None:
        with self._lock:
            self._state = state

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state)

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:  # pragma: no cover - overridden
        pass


class SmtcProvider(_ThreadedProvider):
    """Windows GlobalSystemMediaTransportControlsSessionManager."""

    name = "smtc"

    def __init__(self, art_dir: Path | None = None) -> None:
        super().__init__()
        self._manager = None
        self._loop = None
        self._wake = None
        self._chosen = ""
        self._art_dir = art_dir
        self._art_key = None
        self._art_path = ""
        self._art_tries = 0

    @staticmethod
    def available() -> bool:
        return IS_WINDOWS and _has("media.control")

    def _run(self) -> None:
        import asyncio
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._poll())
        except Exception:  # noqa: BLE001
            self.failed = True
        finally:
            self._loop.close()

    async def _poll(self) -> None:
        import asyncio
        control = _winrt("media.control")
        self._manager = await control.GlobalSystemMediaTransportControlsSessionManager.request_async()
        self._wake = asyncio.Event()
        errors = 0
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._refresh(), timeout=4.0)
                errors = 0
            except Exception:  # noqa: BLE001 - a player closing mid-read is normal
                errors += 1
                if errors >= 5:
                    self._publish(dict(EMPTY))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    def _pick_session(self):
        """Whatever is actually playing wins; otherwise stay with the last one."""
        manager = self._manager
        current = manager.get_current_session()
        try:
            sessions = list(manager.get_sessions())
        except Exception:  # noqa: BLE001
            sessions = []

        def playing(session) -> bool:
            try:
                return int(session.get_playback_info().playback_status) == _STATUS_PLAYING
            except Exception:  # noqa: BLE001
                return False

        if current is not None and playing(current):
            return current
        for session in sessions:
            if playing(session):
                return session
        for session in sessions:
            if session.source_app_user_model_id == self._chosen:
                return session
        return current or (sessions[0] if sessions else None)

    async def _refresh(self) -> None:
        session = self._pick_session()
        if session is None:
            self._publish(dict(EMPTY))
            return
        app_id = str(session.source_app_user_model_id or "")
        self._chosen = app_id
        info = await session.try_get_media_properties_async()
        playback = session.get_playback_info()
        playing = int(playback.playback_status) == _STATUS_PLAYING

        position = duration = 0.0
        can_seek = False
        try:
            timeline = session.get_timeline_properties()
            start = _seconds(timeline.start_time)
            duration = max(0.0, _seconds(timeline.end_time) - start)
            position = max(0.0, _seconds(timeline.position) - start)
            updated = timeline.last_updated_time
            if playing and isinstance(updated, datetime):
                age = (datetime.now(timezone.utc) - updated).total_seconds()
                # Some players never set the stamp (year 1601): ignore nonsense.
                if 0 < age <= duration + 5:
                    position += age
        except Exception:  # noqa: BLE001 - no timeline, no seek bar
            pass
        try:
            can_seek = duration > 0 and bool(playback.controls.is_playback_position_enabled)
        except Exception:  # noqa: BLE001
            can_seek = duration > 0

        title = _clean(info.title)
        artist = _clean(info.artist)
        album = _clean(info.album_title)
        await self._refresh_art(info, f"{app_id}|{title}|{artist}|{album}")

        self._publish({
            "has_session": True,
            "title": title,
            "artist": artist,
            "album": album,
            "app": _pretty_app(app_id),
            "art": self._art_path,
            "playing": playing,
            "position": min(position, duration) if duration else position,
            "position_at": time.monotonic(),
            "duration": duration,
            "can_seek": can_seek,
            "source": "smtc",
        })

    async def _refresh_art(self, info, key: str) -> None:
        """Save the cover to disk. Players often deliver it late, so re-check."""
        if key != self._art_key:
            self._art_key, self._art_path, self._art_tries = key, "", 0
        if self._art_dir is None or self._art_tries >= 6:
            return
        self._art_tries += 1
        # The first reads after a track change may still return the old cover.
        if self._art_tries not in (1, 3, 6):
            return
        try:
            streams = _winrt("storage.streams")
            if info.thumbnail is None:
                return
            stream = await info.thumbnail.open_read_async()
            size = int(stream.size)
            if not 0 < size <= 8 * 1024 * 1024:
                return
            reader = streams.DataReader(stream)
            await reader.load_async(size)
            data = bytearray(size)
            reader.read_bytes(data)
            self._art_dir.mkdir(parents=True, exist_ok=True)
            path = self._art_dir / (hashlib.sha1(bytes(data)).hexdigest()[:16] + ".img")
            if not path.is_file():
                path.write_bytes(bytes(data))
                old = sorted(self._art_dir.glob("*.img"), key=lambda p: p.stat().st_mtime)
                for extra in old[:-20]:
                    extra.unlink(missing_ok=True)
            self._art_path = str(path)
        except Exception:  # noqa: BLE001 - cover art is optional
            pass

    def command(self, action: str) -> bool:
        if not self._loop or self._manager is None or self._loop.is_closed():
            return super().command(action)
        if not self.snapshot()["has_session"]:
            return super().command(action)
        import asyncio
        asyncio.run_coroutine_threadsafe(self._command(action), self._loop)
        return True

    async def _command(self, action: str) -> None:
        ok = False
        try:
            session = self._pick_session()
            if session is not None:
                if action == "playpause":
                    ok = await session.try_toggle_play_pause_async()
                elif action == "next":
                    ok = await session.try_skip_next_async()
                elif action == "prev":
                    ok = await session.try_skip_previous_async()
                elif action.startswith("seek:"):
                    # WinRT takes the position as 100 ns ticks, not a timedelta.
                    start = _seconds(session.get_timeline_properties().start_time)
                    seconds = start + max(0.0, float(action[5:]))
                    ok = await session.try_change_playback_position_async(
                        int(seconds * _TICKS_PER_SECOND))
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            Provider.command(self, action)  # media keys as the last resort
        if self._wake is not None:
            self._wake.set()


class TitleProvider(_ThreadedProvider):
    """Last resort: read the window title of a known player."""

    name = "title"

    @staticmethod
    def available() -> bool:
        return IS_WINDOWS

    def _run(self) -> None:
        import ctypes.wintypes as wt
        user32 = ctypes.windll.user32
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        while not self._stop.is_set():
            found = []

            def callback(hwnd, _):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                parsed = parse_window_title(buffer.value)
                if parsed:
                    found.append(parsed)
                return True

            try:
                user32.EnumWindows(callback_type(callback), 0)
            except OSError:
                pass

            if found:
                player, artist, track = found[0]
                state = dict(EMPTY, has_session=True, title=track, artist=artist,
                             app=player, playing=True, source="title")
            else:
                state = dict(EMPTY)
            self._publish(state)
            self._stop.wait(2.0)


def parse_window_title(title: str):
    """(player, artist, track) for a known player's window, else None."""
    parts = [p.strip() for p in title.replace("\u2013", "-").replace("\u2014", "-").split(" - ")]
    parts = [p for p in parts if p]
    while parts and parts[-1].lower() in BROWSERS:
        parts.pop()
    if len(parts) < 2:
        return None
    # The player names itself at one end of its title; a song that merely has
    # "media player" in the middle of a file name is not a player.
    for index in (-1, 0):
        name = parts[index].lower()
        if name in KNOWN_PLAYERS or name.replace(" media player", "") in KNOWN_PLAYERS:
            player = parts.pop(index)
            artist = parts.pop(0) if len(parts) > 1 else ""
            return player, artist, " - ".join(parts)
    return None


def _pretty_app(app_id: str) -> str:
    if not app_id:
        return ""
    lowered = app_id.lower()
    for key, label in (("spotify", "Spotify"), ("chrome", "Chrome"), ("msedge", "Edge"),
                       ("firefox", "Firefox"), ("308046b0af4a39cb", "Firefox"),
                       ("zunemusic", "Media Player"), ("vlc", "VLC"), ("brave", "Brave"),
                       ("applemusic", "Apple Music"), ("itunes", "iTunes")):
        if key in lowered:
            return label
    name = app_id.split("!")[0].split("\\")[-1].split("_")[0]
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name.split(".")[-1].title()


class Media:
    """Chooses the best available provider and keeps it running.

    When Windows' media session API is not installed the notch installs it
    itself, once, in the background - nothing for the user to set up.
    """

    MARKER = "media-install-v2.txt"

    def __init__(self, prefer: str = "auto", data_dir=None, auto_install: bool = True) -> None:
        self.provider = Provider()
        self.prefer = prefer
        self.status = "ready"          # ready | installing | failed
        self.detail = ""
        self._data = Path(data_dir) if data_dir else None
        self._installing = False
        self._override = {}
        self._override_until = 0.0
        self.start()
        if auto_install and IS_WINDOWS and prefer in ("auto", "smtc"):
            missing = not SmtcProvider.available() or not _has("storage.streams")
            if missing:
                if self._data is not None and (self._data / self.MARKER).is_file():
                    if not SmtcProvider.available():
                        self.status = "failed"
                else:
                    self.install()

    # -- installing the optional piece ------------------------------------
    def install(self) -> bool:
        if self._installing or not IS_WINDOWS:
            return False
        if getattr(sys, "frozen", False):
            # A built echo has no pip: ``sys.executable`` is echo.exe, so running
            # it with "-m pip" would start the app again, not install anything.
            # The packages are bundled by the build; say so instead.
            self.status, self.detail = "failed", "a built echo bundles its media packages"
            return False
        self._installing = True
        self.status = "installing"
        threading.Thread(target=self._install_worker, name="media-install", daemon=True).start()
        return True

    def _install_worker(self) -> None:
        ok = False
        detail = ""
        for packages in MEDIA_PACKAGES:
            try:
                done = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--quiet",
                     "--disable-pip-version-check", *packages],
                    capture_output=True, text=True, timeout=240, creationflags=NO_WINDOW)
                detail = ((done.stdout or "") + (done.stderr or "")).strip()[-400:]
                if done.returncode == 0:
                    ok = True
                    break
            except Exception as exc:  # noqa: BLE001 - any failure is the same to us
                detail = str(exc)
        if self._data is not None:
            try:
                self._data.mkdir(parents=True, exist_ok=True)
                (self._data / self.MARKER).write_text(
                    ("ok" if ok else "failed") + "\n" + detail + "\n", encoding="utf-8")
            except OSError:
                pass
        importlib.invalidate_caches()
        if ok and self.provider.name != "smtc":
            self.start()
        self._installing = False
        self.status = "ready" if SmtcProvider.available() else "failed"
        self.detail = detail

    def start(self) -> None:
        self.provider.stop()
        art = self._data / "art" if self._data else None
        if self.prefer in ("auto", "smtc") and SmtcProvider.available():
            provider = SmtcProvider(art)
        elif self.prefer in ("auto", "title") and TitleProvider.available():
            provider = TitleProvider()
        else:
            provider = Provider()
        provider.start()
        self.provider = provider

    # -- reading and controlling ------------------------------------------
    def snapshot(self) -> dict:
        if self.provider.failed and self.prefer == "auto" and TitleProvider.available():
            self.prefer = "title"
            self.start()
        state = self.provider.snapshot()
        if self._override and state.get("has_session"):
            if time.monotonic() < self._override_until:
                state.update(self._override)
            else:
                self._override = {}
        return state

    def command(self, action: str) -> bool:
        state = self.snapshot()
        if not self.provider.command(action):
            return False
        # Show the result immediately; the provider confirms a moment later.
        now = time.monotonic()
        if state.get("has_session"):
            position = live_position(state, now)
            if action == "playpause":
                self._override = {"playing": not state["playing"], "position": position,
                                  "position_at": now}
            elif action.startswith("seek:"):
                self._override = {"position": float(action[5:]), "position_at": now}
            else:
                self._override = {}
            self._override_until = now + 1.2
        return True

    @property
    def source(self) -> str:
        return self.provider.name

    def stop(self) -> None:
        self.provider.stop()
