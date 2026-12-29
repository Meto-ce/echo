"""The one place echo touches the mouse, the keyboard and the windows.

Every capability and the screen layer go through ``desktop.current``, so the
behaviour is the same for every caller and a test can put a fake desktop there
instead of moving the real pointer.

Coordinates are physical pixels of the virtual desktop: a monitor to the left of
the primary one has negative x. That is only true once the process is DPI
aware, and awareness is per process, so this Python process has to ask for it
itself - echo.exe's manifest does not cover it.
"""
from __future__ import annotations

import ctypes
import sys
import time

IS_WINDOWS = sys.platform.startswith("win")
HOST_EXE = "echo.exe"

# Fixed widths on purpose: the layout must be Windows' own on any machine.
WORD, DWORD, LONG = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_int32
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", LONG), ("dy", LONG), ("mouseData", DWORD), ("dwFlags", DWORD),
                ("time", DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", WORD), ("wScan", WORD), ("dwFlags", DWORD),
                ("time", DWORD), ("dwExtraInfo", ULONG_PTR)]


class _UNION(ctypes.Union):
    # The mouse member is the largest one. Without it SendInput is handed the
    # wrong cbSize, rejects the call, and nothing is typed.
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", DWORD), ("u", _UNION)]


INPUT_KEYBOARD = 1
KEY_EXTENDED, KEY_UP, KEY_UNICODE = 0x0001, 0x0002, 0x0004
EXTENDED = frozenset({0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B})
MOUSE = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
WHEEL = 0x0800


def utf16_units(text: str) -> list:
    """The code units Windows types: an emoji is two of them."""
    raw = text.encode("utf-16-le", "surrogatepass")
    return [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]


class Desktop:
    """The real one. Every method is safe to call off Windows and says no."""

    def __init__(self) -> None:
        self._aware = False

    @property
    def available(self) -> bool:
        return IS_WINDOWS

    def _user32(self):
        user32 = ctypes.windll.user32
        if not self._aware:
            self._aware = True
            try:                                    # per-monitor v2
                user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except (AttributeError, OSError):
                try:
                    user32.SetProcessDPIAware()
                except (AttributeError, OSError):
                    pass
        return user32

    # -- displays ----------------------------------------------------------
    def monitors(self) -> list:
        """[{left, top, width, height, primary}] in physical pixels."""
        if not IS_WINDOWS:
            return []
        from ctypes import wintypes as wt
        user32 = self._user32()

        class INFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT),
                        ("dwFlags", wt.DWORD)]

        found = []
        proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.POINTER(wt.RECT), wt.LPARAM)
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        def each(handle, _dc, _rect, _data):
            info = INFO()
            info.cbSize = ctypes.sizeof(INFO)
            if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                r = info.rcMonitor
                found.append({"left": r.left, "top": r.top, "width": r.right - r.left,
                              "height": r.bottom - r.top, "primary": bool(info.dwFlags & 1)})
            return 1

        user32.EnumDisplayMonitors(None, None, proc(each), 0)
        return found

    def on_screen(self, x: int, y: int) -> bool:
        return any(m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]
                   for m in self.monitors())

    # -- the pointer -------------------------------------------------------
    def position(self):
        if not IS_WINDOWS:
            return None
        from ctypes import wintypes as wt
        point = wt.POINT()
        if not self._user32().GetCursorPos(ctypes.byref(point)):
            return None
        return point.x, point.y

    def set_position(self, x: int, y: int) -> bool:
        return bool(IS_WINDOWS and self._user32().SetCursorPos(int(x), int(y)))

    def button(self, name: str, down: bool) -> None:
        flags = MOUSE.get(name, MOUSE["left"])
        self._user32().mouse_event(flags[0 if down else 1], 0, 0, 0, 0)

    def wheel(self, steps: int) -> None:
        self._user32().mouse_event(WHEEL, 0, 0, int(steps) * 120, 0)

    # -- the keyboard ------------------------------------------------------
    def _send(self, events) -> bool:
        """True only when Windows accepted every event."""
        user32 = self._user32()
        array = (INPUT * len(events))()
        for index, (vk, scan, flags) in enumerate(events):
            array[index].type = INPUT_KEYBOARD
            array[index].u.ki.wVk = vk
            array[index].u.ki.wScan = scan
            array[index].u.ki.dwFlags = flags
        return user32.SendInput(len(events), array, ctypes.sizeof(INPUT)) == len(events)

    def send_text(self, text: str) -> bool:
        """Type characters as Unicode: no layout, no IME composition, no clipboard."""
        if not IS_WINDOWS:
            return False
        events = []
        for unit in utf16_units(text):
            if unit in (10, 13):
                events += [(0x0D, 0, 0), (0x0D, 0, KEY_UP)]
            else:
                events += [(0, unit, KEY_UNICODE), (0, unit, KEY_UNICODE | KEY_UP)]
        return self._send(events) if events else True

    def press(self, codes: list) -> bool:
        """A combination: all down in order, all up in reverse."""
        if not IS_WINDOWS:
            return False
        extra = lambda c: KEY_EXTENDED if c in EXTENDED else 0       # noqa: E731
        events = [(c, 0, extra(c)) for c in codes]
        events += [(c, 0, extra(c) | KEY_UP) for c in reversed(codes)]
        return self._send(events)

    # -- windows -----------------------------------------------------------
    def foreground(self):
        """(hwnd, exe, title) of the window in front, or None."""
        if not IS_WINDOWS:
            return None
        from . import apps
        user32 = self._user32()
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        buffer = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), buffer, 512)
        return hwnd, apps._exe_of(ctypes.c_void_p(hwnd)), buffer.value

    def windows(self) -> list:
        from . import apps
        return apps.windows()

    def rect(self, hwnd):
        """(left, top, right, bottom) of one window."""
        if not IS_WINDOWS:
            return None
        from ctypes import wintypes as wt
        box = wt.RECT()
        if not self._user32().GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(box)):
            return None
        return box.left, box.top, box.right, box.bottom

    def focus(self, name: str) -> bool:
        from . import apps
        return apps.focus(name)

    def grab(self):
        """(left, top, width, height, BGRA bytes) of every monitor, or None."""
        if not IS_WINDOWS:
            return None
        self._user32()
        from . import screen
        return screen.grab()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def matches_window(window, wanted: str) -> bool:
    """Whether a (hwnd, exe, title) is the program a name means."""
    name = str(wanted or "").lower().replace(" ", "")
    return bool(window and name and name in (window[1] + window[2].lower()).replace(" ", ""))


def echo_rects(desk) -> list:
    """Where echo's own windows are: never a target, never read as the screen."""
    out = []
    for hwnd, exe, _title in desk.windows():
        if exe.lower() == HOST_EXE:
            box = desk.rect(hwnd)
            if box:
                out.append(box)
    return out


current = Desktop()
