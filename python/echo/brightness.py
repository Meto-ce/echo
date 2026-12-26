"""Screen brightness, straight from the display, without PowerShell.

Windows exposes per-monitor brightness through dxva2: fast enough to run on the
key press itself, and it reports the level back, so the notch can show a real
number instead of a bar with no value. Laptop panels answer; most external
monitors do not, and then everything here returns None and the caller falls
back to the old WMI route.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

_IS_WINDOWS = sys.platform == "win32"
MONITOR_DEFAULTTOPRIMARY = 1


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [("hPhysicalMonitor", wintypes.HANDLE),
                ("szPhysicalMonitorDescription", wintypes.WCHAR * 128)]


def _dxva2():
    if not _IS_WINDOWS:
        return None
    try:
        lib = ctypes.WinDLL("dxva2", use_last_error=True)
    except OSError:
        return None
    lib.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    lib.GetPhysicalMonitorsFromHMONITOR.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)]
    lib.GetMonitorBrightness.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
    lib.SetMonitorBrightness.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    lib.DestroyPhysicalMonitors.argtypes = [
        wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)]
    return lib


def _with_monitor(work):
    """Run `work` against the primary monitor's handles, then let them go."""
    lib = _dxva2()
    if lib is None:
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    handle = user32.MonitorFromWindow(None, MONITOR_DEFAULTTOPRIMARY)
    if not handle:
        return None
    count = wintypes.DWORD(0)
    if not lib.GetNumberOfPhysicalMonitorsFromHMONITOR(handle, ctypes.byref(count)):
        return None
    if not count.value:
        return None
    array = (PHYSICAL_MONITOR * count.value)()
    if not lib.GetPhysicalMonitorsFromHMONITOR(handle, count, array):
        return None
    try:
        return work(lib, array)
    finally:
        lib.DestroyPhysicalMonitors(count, array)


def _bounds(lib, monitor):
    low, now, high = wintypes.DWORD(0), wintypes.DWORD(0), wintypes.DWORD(0)
    if not lib.GetMonitorBrightness(monitor.hPhysicalMonitor, ctypes.byref(low),
                                    ctypes.byref(now), ctypes.byref(high)):
        return None
    return int(low.value), int(now.value), int(high.value)


def current() -> int | None:
    """Brightness 0..100, or None when this display cannot report it."""
    def read(lib, array):
        for monitor in array:
            bounds = _bounds(lib, monitor)
            if bounds is not None:
                return bounds[1]
        return None
    return _with_monitor(read)


def step(direction: int, amount: int = 10) -> int | None:
    """Move the brightness one step and return where it landed."""
    def change(lib, array):
        for monitor in array:
            bounds = _bounds(lib, monitor)
            if bounds is None:
                continue
            low, now, high = bounds
            target = max(low, min(high, now + direction * amount))
            if lib.SetMonitorBrightness(monitor.hPhysicalMonitor, target):
                return target
        return None
    return _with_monitor(change)


def level() -> float | None:
    """Brightness as 0..1, the shape the notch's HUD bar wants."""
    value = current()
    if value is None:
        return None
    return max(0.0, min(1.0, value / 100.0))
