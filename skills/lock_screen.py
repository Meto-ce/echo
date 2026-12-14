"""Locks the Windows session."""
import ctypes
import sys

NAME = "lock_screen"
DESCRIPTION = "قفل الشاشة"
ARGS = {}


def run(context, **_) -> str:
    if sys.platform != "win32":
        return "قفل الشاشة على ويندوز بس."
    ctypes.windll.user32.LockWorkStation()
    return "اتقفلت."
