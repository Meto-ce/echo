"""Players that never publish a Windows media session: VLC, AIMP, Winamp, MPC-HC.

echo's media pipeline reads SMTC, which is the API a well-behaved player publishes to. A
VLC 3 window publishes nothing there, and neither does a plain Winamp install, so while one
of those was playing the notch had no session to show: no title, no bars to follow and a
play button with nothing behind it. This module is the second opinion for that case.

Everything here is written against what each player publishes to the desktop - the window
class or caption it opens, the messages it answers, the memory block it maps - and nothing
else. Those are the players' own interfaces; see "Provenance" in docs/media-chain.md.

    VLC 3      a top-level window whose caption ends in " - VLC media player", owned by
               vlc.exe. The caption before that suffix is what is playing. Transport is
               WM_APPCOMMAND to that window. No position, no duration, no cover: VLC 3
               publishes none of them without its web interface, so none is invented.
    AIMP       the window class "AIMP2_RemoteInfo" answers state, position and length, and
               takes play/pause, next, previous and a seek. The shared block of the same
               name carries the track's text fields.
    Winamp     the window class "Winamp v1.7" answers its playback state, position and
               length, and takes its own menu command ids. The track is in the caption.
    MPC-HC     the window class "MediaPlayerClassicW", whose caption is the file being
               played. It reports no state, so its audio is the evidence, and transport is
               WM_APPCOMMAND like VLC.

Three properties hold the file together. Every message to a player is sent with a deadline,
so a player that has stopped pumping its message queue costs one pass and never the UI.
Every reader answers None instead of raising, so an absent player simply means the next
reader gets its turn. And a reader returns the same row shape the SMTC snapshot produces,
so the pipeline, the bars, the pill and the panel treat a VLC track exactly like any other.

`Surface` is the only place that knows about Windows, which is what lets the readers be
tested on any machine (tests/test_players.py hands them a fake desktop).
"""
from __future__ import annotations

import re
import struct
import sys
import time
from pathlib import PureWindowsPath

# -- the players' own published numbers ---------------------------------------
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_APPCOMMAND = 0x0319
AIMP_QUERY = WM_USER + 0x77          # read a property
AIMP_ACTION = WM_USER + 0x75         # run a command

MEDIA_KEY = {"toggle": 14, "next": 11, "prev": 12}                  # APPCOMMAND_MEDIA_*
AIMP_COMMAND_ID = {"toggle": 14, "next": 17, "prev": 18}            # AIMP_RA_CMD_*
WINAMP_MENU_ID = {"prev": 40044, "play": 40045, "pause": 40046, "next": 40048}
AIMP_PROPERTY = {"position": 0x20, "duration": 0x30, "state": 0x40}
AIMP_SET_FLAG = 1
AIMP_PLAYING = 2
WINAMP_STATE_QUERY = 104
WINAMP_TIME_QUERY = 105             # wParam 0 -> milliseconds, 1 -> seconds
WINAMP_SEEK = 106

VLC_CAPTION_SUFFIX = " - VLC media player"
MPC_CAPTION_SUFFIXES = (" - MPC-HC", " - MPC-HC x64")
MPC_CLASS = "MediaPlayerClassicW"
MPC_EMPTY_CAPTIONS = ("", "Media Player Classic Home Cinema", "MPC-HC")
AIMP_CLASS = "AIMP2_RemoteInfo"
WINAMP_CLASS = "Winamp v1.7"
AIMP_BLOCK_BYTES = 2048
AIMP_TEXT_FIELDS = ("album", "artist", "date", "file", "genre", "title")

MESSAGE_DEADLINE_MS = 250            # a player that has not answered by now is not going to
HOLD_SECONDS = 10.0                  # a player stays "playing" this long after its last sound
AUDIBLE_FLOOR = 0.0005               # below this the output is silence, not a quiet passage

PLAYERS = ("vlc", "aimp", "winamp", "mpc")


# -- small parsers, all facts about the formats --------------------------------
_CAPTION_TAIL = re.compile(r"\s*\[(?:paused|stopped)\]\s*$", re.IGNORECASE)
_CAPTION_APP = re.compile(r"\s*-\s*Winamp\s*$", re.IGNORECASE)
_CAPTION_INDEX = re.compile(r"^\d+\s*\.\s*")


def parse_winamp_caption(caption: str) -> tuple[str, str]:
    """"7. Ahmed - Nile Song - Winamp [Paused]" -> ("Nile Song", "Ahmed").

    Winamp puts "<index>. <artist> - <title> - Winamp" plus a bracketed state in its
    caption. Anything that does not carry the artist separator is returned whole as the
    title, because that is all the caption tells us.
    """
    text = _CAPTION_INDEX.sub("", _CAPTION_APP.sub("", _CAPTION_TAIL.sub("", str(caption or "").strip())).strip())
    if " - " not in text:
        return text, ""
    left, right = text.split(" - ", 1)
    if left.strip() and right.strip():
        return right.strip(), left.strip()
    return text, ""


def track_name_from_path(path: str) -> str:
    """A file's name without its folder and its extension: "C:\\v\\Old Film.mkv" -> "Old Film"."""
    name = PureWindowsPath(str(path or "").strip()).name
    stem, dot, suffix = name.rpartition(".")
    return stem if dot and stem and len(suffix) <= 5 else name


def aimp_fields(blob: bytes | None) -> tuple[str, str]:
    """(title, artist) from AIMP's shared block, or ("", "") when it is not a block we know.

    The layout: a u32 header holding the size of the header itself, then six u32 lengths
    (album, artist, date, file name, genre, title), then the six strings as UTF-16 with no
    terminator. Everything is checked before anything is decoded, so a stale or foreign
    block is refused rather than turned into nonsense.
    """
    if not blob or len(blob) < 64:
        return "", ""
    try:
        header = struct.unpack_from("<I", blob, 0)[0]
        lengths = struct.unpack_from("<6I", blob, 40)        # the six lengths sit at 10 * 4 bytes
    except struct.error:
        return "", ""
    if not 64 <= header <= 256 or header + 2 * sum(lengths) > len(blob):
        return "", ""
    fields: dict[str, str] = {}
    cursor = header
    for name, count in zip(AIMP_TEXT_FIELDS, lengths):
        fields[name] = blob[cursor:cursor + 2 * count].decode("utf-16-le", "replace")
        cursor += 2 * count
    title = fields["title"].strip() or track_name_from_path(fields["file"])
    return title, fields["artist"].strip()


class Hearing:
    """The evidence for a player that cannot say whether it is playing.

    VLC and MPC-HC stop their audio stream when paused, so "its session is active and it
    made a sound in the last few seconds" answers the question. The window keeps a track
    from flickering to paused every time the music dips, which is the whole reason it is
    not simply "is the peak above zero right now".
    """

    def __init__(self, hold_seconds: float = HOLD_SECONDS) -> None:
        self.hold_seconds = float(hold_seconds)
        self._last_sound: dict[int, float] = {}

    def audible(self, surface, pid: int, now: float | None = None) -> bool:
        if not pid:
            return False
        moment = time.monotonic() if now is None else float(now)
        active, peak = surface.level(pid)
        if active and peak > AUDIBLE_FLOOR:
            self._last_sound[pid] = moment
        heard = self._last_sound.get(pid)
        return bool(active and heard is not None and (moment - heard) < self.hold_seconds)


class Track:
    """One playing thing, in the shape the SMTC snapshot produces."""

    __slots__ = ("key", "app", "title", "artist", "playing", "position", "duration", "seekable")

    def __init__(self, key: str, app: str, title: str = "", artist: str = "", playing: bool = False,
                 position: float = 0.0, duration: float = 0.0, seekable: bool = False) -> None:
        self.key = key
        self.app = app
        self.title = title or ""
        self.artist = artist or ""
        self.playing = bool(playing)
        self.position = max(0.0, float(position))
        self.duration = max(0.0, float(duration))
        self.seekable = bool(seekable)

    def as_row(self) -> dict:
        return {
            "id": f"player:{self.key}", "app": self.app, "title": self.title, "artist": self.artist,
            "album": "", "playing": self.playing, "rate": 1.0, "stamp": time.time(),
            "position": self.position, "duration": self.duration, "art_key": "",
            "can_toggle": True, "can_next": True, "can_prev": True, "can_seek": self.seekable,
        }


class Surface:
    """Everything Windows-specific, so the readers can be handed a fake one.

    Each method declines rather than raises: an absent feature answers None, False or an
    empty value, and on anything that is not Windows they all decline.
    """

    def __init__(self) -> None:
        self.on_windows = sys.platform == "win32"

    # -- the desktop -----------------------------------------------------------
    def windows(self) -> list[tuple[int, str, int]]:
        """Every top-level window with a caption, as (handle, caption, process id)."""
        if not self.on_windows:
            return []
        import ctypes
        from ctypes import wintypes

        seen: list[tuple[int, str, int]] = []
        user32 = ctypes.windll.user32

        def visit(hwnd, _param):
            caption = ctypes.create_unicode_buffer(512)
            if user32.GetWindowTextW(hwnd, caption, 512):
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                seen.append((int(hwnd), caption.value, int(pid.value)))
            return True

        try:
            user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit), 0)
        except Exception:
            return []
        return seen

    def by_class(self, class_name: str) -> int:
        if not self.on_windows:
            return 0
        import ctypes
        try:
            return int(ctypes.windll.user32.FindWindowW(ctypes.c_wchar_p(class_name), None) or 0)
        except Exception:
            return 0

    def next_by_class(self, class_name: str, after: int) -> int:
        if not self.on_windows:
            return 0
        import ctypes
        try:
            return int(ctypes.windll.user32.FindWindowExW(None, int(after), ctypes.c_wchar_p(class_name), None) or 0)
        except Exception:
            return 0

    def caption(self, hwnd: int) -> str:
        if not self.on_windows or not hwnd:
            return ""
        import ctypes
        buffer = ctypes.create_unicode_buffer(512)
        try:
            ctypes.windll.user32.GetWindowTextW(int(hwnd), buffer, 512)
        except Exception:
            return ""
        return buffer.value

    def owner(self, hwnd: int) -> int:
        if not self.on_windows or not hwnd:
            return 0
        import ctypes
        from ctypes import wintypes
        pid = wintypes.DWORD(0)
        try:
            ctypes.windll.user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        except Exception:
            return 0
        return int(pid.value)

    def image(self, pid: int) -> str:
        """"vlc" for vlc.exe. Empty when the process is gone or cannot be named."""
        if not self.on_windows or not pid:
            return ""
        try:
            import psutil                                   # pycaw pulls it in; it is always here
            name = str(psutil.Process(int(pid)).name()).lower()
            return name[:-4] if name.endswith(".exe") else name
        except Exception:
            pass
        import ctypes
        from ctypes import wintypes
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))      # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ""
            try:
                size = wintypes.DWORD(512)
                path = ctypes.create_unicode_buffer(512)
                if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    return track_name_from_path(path.value).lower()
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return ""
        return ""

    # -- talking to a window ---------------------------------------------------
    def query(self, hwnd: int, message: int, wparam: int, lparam: int,
              deadline_ms: int = MESSAGE_DEADLINE_MS) -> int | None:
        """Ask a window and wait at most `deadline_ms`; None when it did not answer."""
        if not self.on_windows or not hwnd:
            return None
        import ctypes
        ABORT_IF_HUNG = 0x0002
        answer = ctypes.c_size_t(0)
        try:
            sent = ctypes.windll.user32.SendMessageTimeoutW(int(hwnd), int(message), int(wparam), int(lparam),
                                                            ABORT_IF_HUNG, int(deadline_ms), ctypes.byref(answer))
        except Exception:
            return None
        return int(answer.value) if sent else None

    def post(self, hwnd: int, message: int, wparam: int, lparam: int) -> bool:
        if not self.on_windows or not hwnd:
            return False
        import ctypes
        try:
            return bool(ctypes.windll.user32.PostMessageW(int(hwnd), int(message), int(wparam), int(lparam)))
        except Exception:
            return False

    def block(self, name: str, size: int) -> bytes | None:
        """A named shared-memory block as bytes, or None."""
        if not self.on_windows:
            return None
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenFileMappingW.restype = wintypes.HANDLE
        kernel32.MapViewOfFile.restype = ctypes.c_void_p
        mapping = view = None
        try:
            mapping = kernel32.OpenFileMappingW(0x0004, False, ctypes.c_wchar_p(name))   # FILE_MAP_READ
            if not mapping:
                return None
            view = kernel32.MapViewOfFile(mapping, 0x0004, 0, 0, size)
            if not view:
                return None
            return ctypes.string_at(view, size)
        except Exception:
            return None
        finally:
            try:
                if view:
                    kernel32.UnmapViewOfFile(ctypes.c_void_p(view))
                if mapping:
                    kernel32.CloseHandle(mapping)
            except Exception:
                pass

    def level(self, pid: int) -> tuple[bool, float]:
        """(is this process's audio session active, its peak now) - the same source the bars use."""
        if not self.on_windows or not pid:
            return False, 0.0
        try:
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        except Exception:
            return False, 0.0
        active, peak = False, 0.0
        try:
            for session in AudioUtilities.GetAllSessions():
                if getattr(session, "ProcessId", None) != int(pid):
                    continue
                try:
                    active = active or int(getattr(session, "State", 0)) == 1    # AudioSessionStateActive
                except Exception:
                    pass
                try:
                    peak = max(peak, float(session._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue()))
                except Exception:
                    pass
        except Exception:
            return False, 0.0
        return active, peak


class Reader:
    """One player. `read()` gives a Track or None; `send()`/`seek()` drive it."""

    key = ""
    app = ""
    label = ""

    def __init__(self, surface, hearing=None) -> None:
        self.surface = surface
        self.hearing = hearing
        self.window = 0
        self.why = "not checked yet"

    def read(self) -> Track | None:
        raise NotImplementedError

    def send(self, action: str) -> bool:
        return False

    def seek(self, seconds: float) -> bool:
        return False

    def found(self, window: int, note: str) -> None:
        self.window = int(window or 0)
        self.why = note


class Vlc(Reader):
    key, app, label = "vlc", "vlc", "VLC"

    def read(self) -> Track | None:
        for handle, caption, pid in self.surface.windows():
            if not caption.endswith(VLC_CAPTION_SUFFIX):
                continue
            owner = self.surface.image(pid)
            if owner and owner != "vlc":
                continue                                     # another program wearing VLC's caption
            playing_now = caption[: -len(VLC_CAPTION_SUFFIX)].strip()
            if not playing_now:
                continue
            self.found(handle, f"window {handle}, pid {pid}")
            playing = bool(self.hearing and self.hearing.audible(self.surface, pid))
            return Track(self.key, self.app, playing_now, playing=playing)
        self.why = "no VLC window"
        return None

    def send(self, action: str) -> bool:
        key = MEDIA_KEY.get(action)
        return bool(self.window and key and self.surface.post(self.window, WM_APPCOMMAND, self.window, key << 16))


class Aimp(Reader):
    key, app, label = "aimp", "aimp", "AIMP"

    def read(self) -> Track | None:
        handle = self.surface.by_class(AIMP_CLASS)
        if not handle:
            self.why = "no AIMP window"
            return None
        state = self.surface.query(handle, AIMP_QUERY, AIMP_PROPERTY["state"], 0)
        if not state:
            self.why = "its remote window did not answer (AIMP's remote API may be off)"
            return None
        milliseconds = self.surface.query(handle, AIMP_QUERY, AIMP_PROPERTY["position"], 0) or 0
        length = self.surface.query(handle, AIMP_QUERY, AIMP_PROPERTY["duration"], 0) or 0
        title, artist = aimp_fields(self.surface.block(AIMP_CLASS, AIMP_BLOCK_BYTES))
        self.found(handle, f"window {handle}, state {state}")
        return Track(self.key, self.app, title or self.surface.caption(handle), artist,
                     playing=state == AIMP_PLAYING, position=max(0, milliseconds) / 1000.0,
                     duration=max(0, length) / 1000.0, seekable=True)

    def send(self, action: str) -> bool:
        code = AIMP_COMMAND_ID.get(action)
        return bool(self.window and code and self.surface.post(self.window, AIMP_ACTION, code, 0))

    def seek(self, seconds: float) -> bool:
        if not self.window:
            return False
        return self.surface.query(self.window, AIMP_QUERY, AIMP_PROPERTY["position"] | AIMP_SET_FLAG,
                                  int(max(0.0, float(seconds)) * 1000)) is not None


class Winamp(Reader):
    key, app, label = "winamp", "winamp", "Winamp"

    def read(self) -> Track | None:
        handle = self._window()
        if not handle:
            self.why = "no Winamp window"
            return None
        state = self.surface.query(handle, WM_USER, 0, WINAMP_STATE_QUERY)
        if not state:
            self.why = "its window did not answer"
            return None
        milliseconds = self.surface.query(handle, WM_USER, 0, WINAMP_TIME_QUERY) or 0
        seconds = self.surface.query(handle, WM_USER, 1, WINAMP_TIME_QUERY) or 0
        title, artist = parse_winamp_caption(self.surface.caption(handle))
        if not title:
            self.why = "no track in its caption"
            return None
        self.found(handle, f"window {handle}, state {state}")
        return Track(self.key, self.app, title, artist, playing=state == 1,
                     position=max(0, milliseconds) / 1000.0, duration=max(0, seconds), seekable=True)

    def _window(self) -> int:
        """Winamp's own window. AIMP opens one of this class too, so the owner decides."""
        handle = self.surface.by_class(WINAMP_CLASS)
        for _ in range(8):
            if not handle:
                return 0
            if self.surface.image(self.surface.owner(handle)) == "winamp":
                return handle
            handle = self.surface.next_by_class(WINAMP_CLASS, handle)
        return 0

    def send(self, action: str) -> bool:
        if not self.window:
            return False
        if action == "toggle":
            stopped = self.surface.query(self.window, WM_USER, 0, WINAMP_STATE_QUERY) == 0
            action = "play" if stopped else "pause"
        code = WINAMP_MENU_ID.get(action)
        return bool(code and self.surface.post(self.window, WM_COMMAND, code, 0))

    def seek(self, seconds: float) -> bool:
        if not self.window:
            return False
        return self.surface.query(self.window, WM_USER, int(max(0.0, float(seconds)) * 1000),
                                  WINAMP_SEEK) is not None


class MpcHc(Reader):
    key, app, label = "mpc", "mpc-hc", "MPC-HC"

    def __init__(self, surface, hearing=None) -> None:
        super().__init__(surface, hearing)
        self._believed: tuple[bool, float] | None = None     # (state we asked for, when)

    def read(self) -> Track | None:
        handle = self.surface.by_class(MPC_CLASS)
        if not handle:
            self.why = "no MPC-HC window"
            return None
        caption = self.surface.caption(handle)
        for suffix in MPC_CAPTION_SUFFIXES:
            if caption.endswith(suffix):
                caption = caption[: -len(suffix)]
        caption = caption.strip()
        if caption in MPC_EMPTY_CAPTIONS:
            self.why = "nothing open in MPC-HC"
            return None
        playing_now = bool(self.hearing and self.hearing.audible(self.surface, self.surface.owner(handle)))
        if self._believed is not None:
            wanted, asked_at = self._believed
            if playing_now == wanted or (time.monotonic() - asked_at) > HOLD_SECONDS:
                self._believed = None
            else:
                playing_now = wanted                     # a click just went out: believe it for a moment
        self.found(handle, f"window {handle}, {'playing' if playing_now else 'not playing'}")
        return Track(self.key, self.app, track_name_from_path(caption), playing=playing_now)

    def send(self, action: str) -> bool:
        key = MEDIA_KEY.get(action)
        if not self.window or not key:
            return False
        if action == "toggle":
            self._believed = (not bool(self._believed), time.monotonic())
        return self.surface.post(self.window, WM_APPCOMMAND, self.window, key << 16)


class FallbackPlayers:
    """The four readers, asked in turn: the first one playing wins, else the first with a track."""

    ORDER = PLAYERS

    def __init__(self, surface=None) -> None:
        self.surface = surface or Surface()
        self.hearing = Hearing()                               # VLC and MPC-HC are judged by their audio
        self.readers = {reader.key: reader for reader in (Vlc(self.surface, self.hearing),
                                                          Aimp(self.surface, self.hearing),
                                                          Winamp(self.surface, self.hearing),
                                                          MpcHc(self.surface, self.hearing))}
        self.current = ""
        self.seen: dict[str, str] = {}

    def read(self) -> dict | None:
        """One row for the pipeline, or None when none of the four has a track."""
        paused: Track | None = None
        for key in self.ORDER:
            try:
                track = self.readers[key].read()
            except Exception as error:                         # a reader that trips is not the end of the ladder
                self.readers[key].why = f"{type(error).__name__}: {error}"
                track = None
            if track is None:
                continue
            self.seen[key] = track.title
            if track.playing:
                self.current = key
                return track.as_row()
            if paused is None:
                paused, self.current = track, key
        if paused is None:
            self.current = ""
            return None
        return paused.as_row()

    def command(self, action: str) -> bool:
        reader = self.readers.get(self.current)
        return bool(reader and reader.send(action))

    def seek(self, seconds: float) -> bool:
        reader = self.readers.get(self.current)
        return bool(reader and reader.seek(seconds))

    def describe(self) -> list[str]:
        """What each reader saw, for --media-check: one line each, with the reason when it saw nothing."""
        lines = ["fallback players (no Windows media session):"]
        for key in self.ORDER:
            reader = self.readers[key]
            if key in self.seen:
                lines.append(f"  {reader.label:<7} playing: {self.seen[key]}")
            else:
                lines.append(f"  {reader.label:<7} - {reader.why}")
        return lines
