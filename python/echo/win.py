"""Small Windows helpers shared by the media, system and skill code."""
from __future__ import annotations

import ctypes
import subprocess
import sys
import threading

IS_WINDOWS = sys.platform.startswith("win")

# Python is started without a console, so every child process needs this or a
# black console window flashes on screen.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB3


def press_key(code: int) -> bool:
    """Tap a multimedia key exactly once, the same way a keyboard does."""
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(code, 0, 0x0001, 0)           # EXTENDEDKEY
        user32.keybd_event(code, 0, 0x0001 | 0x0002, 0)  # ... | KEYUP
        return True
    except (AttributeError, OSError):
        return False


def run_background(function, *args) -> None:
    """Run slow work off the render thread so the animation never stalls."""
    threading.Thread(target=function, args=args, daemon=True).start()
