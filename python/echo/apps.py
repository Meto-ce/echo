"""Other apps' windows: find one, bring it forward, drop text into it.

Used by the quick reply in the notification centre: the notch cannot type, so it
hands the words to the app that can, and leaves the send button to the user.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import time

_IS_WINDOWS = sys.platform.startswith("win")

user32 = ctypes.windll.user32 if _IS_WINDOWS else None
kernel32 = ctypes.windll.kernel32 if _IS_WINDOWS else None
shell32 = ctypes.windll.shell32 if _IS_WINDOWS else None

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_V = 0x56


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUTunion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTunion)]


def _exe_of(hwnd) -> str:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value.rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(handle)
    return ""


def windows() -> list:
    """(hwnd, exe, title) for every visible top-level window."""
    if not _IS_WINDOWS:
        return []
    found = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        found.append((hwnd, _exe_of(hwnd), buffer.value))
        return True

    try:
        user32.EnumWindows(callback_type(callback), 0)
    except Exception:  # noqa: BLE001 - enumerating must never raise
        pass
    return found


def find(app: str):
    """The best window for an app name, preferring a real window over a helper."""
    wanted = (app or "").strip().lower().replace(" ", "")
    if not wanted:
        return None
    best = None
    for hwnd, exe, title in windows():
        haystack = (exe + title.lower()).replace(" ", "")
        if wanted and wanted in haystack:
            score = 2 if wanted in exe else 1
            if best is None or score > best[0]:
                best = (score, hwnd)
    return best[1] if best else None


def focus(app: str) -> bool:
    """Bring the app forward. Returns False when it is not running."""
    hwnd = find(app)
    if not hwnd:
        return False
    try:
        user32.ShowWindow(hwnd, SW_RESTORE)
        # Windows refuses SetForegroundWindow to a process that is not in front;
        # a tap on Alt makes this process the last input one, which lifts that.
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.18)
        return True
    except Exception:  # noqa: BLE001
        return False


def _set_clipboard(text: str) -> bool:
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        data = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(data)
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, size)
        kernel32.GlobalUnlock(handle)
        user32.SetClipboardData(CF_UNICODETEXT, handle)
        return True
    finally:
        user32.CloseClipboard()


def _tap(keys) -> None:
    events = (INPUT * len(keys))()
    for index, (code, up) in enumerate(keys):
        events[index].type = INPUT_KEYBOARD
        events[index].u.ki.wVk = code
        events[index].u.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
    user32.SendInput(len(keys), events, ctypes.sizeof(INPUT))


def paste(text: str) -> bool:
    """Put the text in the clipboard and press Ctrl+V in whatever has focus."""
    if not _IS_WINDOWS or not text:
        return False
    if not _set_clipboard(text):
        return False
    time.sleep(0.05)
    _tap([(VK_CONTROL, False), (VK_V, False), (VK_V, True), (VK_CONTROL, True)])
    return True


def send(app: str, text: str) -> bool:
    """Focus the app, then paste. The user still presses Enter."""
    if not focus(app):
        return False
    return paste(text)
