"""Read what is selected in the window that has focus, without losing the clipboard.

The only reliable way for a normal app to ask another app for its selection is
Ctrl+C: the focused window copies, we read the clipboard, and then we put back
what was there before. Every step is optional - a clipboard that will not open,
a window that ignores Ctrl+C, a machine that is not Windows - returns "" instead
of raising, because a hotkey must never take the notch down.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_C = 0x43


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUTunion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("padding", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTunion)]


def _api():
    if sys.platform != "win32":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Handles are pointer-sized: without these the clipboard handle is cut in half
    # on 64-bit Windows and the read returns nonsense.
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    return user32, kernel32


def read(user32, kernel32) -> str:
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def write(user32, kernel32, text: str) -> bool:
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return False
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        user32.CloseClipboard()


def _press(user32, key: int, up: bool) -> None:
    event = INPUT(type=INPUT_KEYBOARD)
    event.union.ki = KEYBDINPUT(wVk=key, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0,
                                time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))


def copy_to_clipboard(text: str) -> bool:
    """Put text on the clipboard, the plain way, with no Ctrl+C involved."""
    api = _api()
    if api is None:
        return False
    user32, kernel32 = api
    return write(user32, kernel32, text)


def copy_selection(wait: float = 0.45) -> str:
    """Ctrl+C into the focused window, read what it produced, put the old text back."""
    api = _api()
    if api is None:
        return ""
    user32, kernel32 = api
    before = read(user32, kernel32)
    _press(user32, VK_CONTROL, False)
    _press(user32, VK_C, False)
    _press(user32, VK_C, True)
    _press(user32, VK_CONTROL, True)
    taken = ""
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.02)
        current = read(user32, kernel32)
        if current and current != before:
            taken = current
            break
    if before and taken:
        write(user32, kernel32, before)
    return taken.strip()
