"""Read what is selected in the window that has focus, without losing the clipboard.

The only reliable way for a normal app to ask another app for its selection is
Ctrl+C: the focused window copies, we read the clipboard, and then we put back
what was there before. Every step is optional - a clipboard that will not open,
a window that ignores Ctrl+C, a machine that is not Windows - returns "" instead
of raising, because a hotkey must never take the notch down.

Two things this file is careful about, both learned the hard way:

* The hotkey is Ctrl+Alt+S, so when it fires the Alt key is still physically
  down. An app that receives Ctrl+Alt+C copies nothing at all, which looks
  exactly like "no text was selected". We wait for the modifiers to come up and
  release them ourselves before sending anything.
* "Did the clipboard change?" is asked of Windows' sequence number, not of the
  text. Copying a selection that happens to equal what was already on the
  clipboard is a change too, and comparing text alone reports it as a failure.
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
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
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
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    return user32, kernel32


def _open(user32, tries: int = 6):
    """OpenClipboard fails while another app holds it; a few tries covers that."""
    for _ in range(tries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def read(user32, kernel32) -> str:
    if not _open(user32):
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
    if not _open(user32):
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
    # wScan as well as wVk: some apps (Electron, games, remote desktops) read the
    # scan code and ignore a vk-only key event.
    scan = user32.MapVirtualKeyW(key, 0) & 0xFFFF
    event = INPUT(type=INPUT_KEYBOARD)
    event.union.ki = KEYBDINPUT(wVk=key, wScan=scan,
                                dwFlags=KEYEVENTF_KEYUP if up else 0,
                                time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))


def _down(user32, vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _wait_modifiers_up(user32, timeout: float = 0.4) -> None:
    """Let go of Ctrl/Alt/Shift/Win: a held Alt turns our Ctrl+C into Ctrl+Alt+C."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not any(_down(user32, vk) for vk in (VK_MENU, VK_LMENU, VK_RMENU, VK_SHIFT)):
            return
        time.sleep(0.01)
    for vk in (VK_MENU, VK_LMENU, VK_RMENU, VK_SHIFT, VK_LWIN, VK_RWIN):
        if _down(user32, vk):
            _press(user32, vk, True)


def copy_to_clipboard(text: str) -> bool:
    """Put text on the clipboard, the plain way, with no Ctrl+C involved."""
    api = _api()
    if api is None:
        return False
    user32, kernel32 = api
    return write(user32, kernel32, text)


def copy_selection(wait: float = 1.0, restore: bool = True) -> str:
    """Ctrl+C into the focused window, read what it produced, put the old text back."""
    api = _api()
    if api is None:
        return ""
    user32, kernel32 = api
    _wait_modifiers_up(user32)
    before = read(user32, kernel32)
    seq = user32.GetClipboardSequenceNumber()
    _press(user32, VK_CONTROL, False)
    _press(user32, VK_C, False)
    _press(user32, VK_C, True)
    _press(user32, VK_CONTROL, True)
    taken = ""
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.02)
        if user32.GetClipboardSequenceNumber() == seq:
            continue
        current = read(user32, kernel32)
        if current:
            taken = current
            break
    if restore and before and taken and taken != before:
        write(user32, kernel32, before)
    return taken.strip()
