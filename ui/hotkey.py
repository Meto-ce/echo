"""
Global hotkey (Windows only): RegisterHotKey plus a native event filter.

Untested on a real Windows machine; on any other platform it quietly does nothing.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QAbstractNativeEventFilter

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
WM_HOTKEY = 0x0312
HOTKEY_ID = 0xEC40


def parse(text: str) -> tuple[int, int] | None:
    """'ctrl+alt+e' -> (modifiers, virtual-key) or None."""
    parts = [p.strip() for p in (text or "").lower().split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods, key = 0, parts[-1]
    for part in parts[:-1]:
        if part not in MODS:
            return None
        mods |= MODS[part]
    if len(key) == 1 and key.isalnum():
        return mods | 0x4000, ord(key.upper())          # MOD_NOREPEAT
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return mods | 0x4000, 0x70 + int(key[1:]) - 1
    return None


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback) -> None:
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.callback()
                return True, 0
        return False, 0


def install(app, text: str, callback):
    """Returns the filter (keep a reference) or None when unavailable."""
    if sys.platform != "win32":
        return None
    parsed = parse(text)
    if parsed is None:
        return None
    import ctypes
    if not ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, parsed[0], parsed[1]):
        print(f"[hotkey] could not register {text}")
        return None
    filt = HotkeyFilter(callback)
    app.installNativeEventFilter(filt)
    app.aboutToQuit.connect(lambda: ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID))
    return filt
