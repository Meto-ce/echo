"""
Screen brightness, for every kind of screen Windows has.

Two real mechanisms exist and neither covers every machine, so both are used:

  ddc   DDC/CI through dxva2.dll (GetMonitorBrightness / SetMonitorBrightness).
        Works on external monitors, and on some laptop panels. In-process, fast.
  wmi   WmiMonitorBrightness / WmiMonitorBrightnessMethods through PowerShell.
        Works on laptop built-in panels. Slow (a process per call), so the result
        of "is this supported" is cached.

`Brightness` asks them in that order, remembers which one answered, and gives
unsupported machines a long pause before asking again instead of spawning
PowerShell every few seconds forever (what the old code did).

Both backends take injectable callables so the logic is tested without Windows.
"""
from __future__ import annotations

import sys
import threading
import time
from typing import Callable

RETRY_UNSUPPORTED_S = 180.0      # how long "this machine has no brightness control" is believed

WMI_GET = ("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
           "-ErrorAction SilentlyContinue | Select-Object -First 1).CurrentBrightness")
# CimInstance objects have no methods, so the call is Invoke-CimMethod. The script holds braces,
# which is why __VALUE__ is substituted with replace() and never str.format().
WMI_SET = ("$m=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
           "-ErrorAction SilentlyContinue | Select-Object -First 1; "
           "if($m){Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
           "-Arguments @{Timeout=[uint32]1;Brightness=[byte]__VALUE__} | Out-Null;'ok'}else{'unsupported'}")


def wmi_set_script(value: int) -> str:
    return WMI_SET.replace("__VALUE__", str(max(0, min(100, int(value)))))


# -- DDC/CI ---------------------------------------------------------------------------
class DdcBackend:
    name = "ddc"

    def __init__(self) -> None:
        self.ok = sys.platform == "win32"

    def _monitors(self):
        """[(handle, description)] for every physical monitor. Caller must destroy them."""
        import ctypes
        from ctypes import wintypes

        user32, dxva2 = ctypes.windll.user32, ctypes.windll.dxva2

        class PHYSICAL_MONITOR(ctypes.Structure):
            _pack_ = 1
            _fields_ = [("handle", wintypes.HANDLE), ("description", wintypes.WCHAR * 128)]

        found: list[tuple] = []
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def callback(hmon, _hdc, _rect, _param):
            count = wintypes.DWORD()
            if dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(count)) and count.value:
                array = (PHYSICAL_MONITOR * count.value)()
                if dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, count.value, array):
                    found.extend((m.handle, m.description) for m in array)
            return True

        user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
        return found

    def _each(self, action):
        """Run action(handle) on every monitor and always release the handles."""
        import ctypes
        monitors = self._monitors()
        results = []
        try:
            for handle, _ in monitors:
                try:
                    results.append(action(handle))
                except Exception:
                    results.append(None)
        finally:
            for handle, _ in monitors:
                try:
                    ctypes.windll.dxva2.DestroyPhysicalMonitor(handle)
                except Exception:
                    pass
        return results

    def get(self) -> int | None:
        if not self.ok:
            return None
        import ctypes
        from ctypes import wintypes

        def read(handle):
            low, cur, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            if not ctypes.windll.dxva2.GetMonitorBrightness(handle, ctypes.byref(low), ctypes.byref(cur),
                                                            ctypes.byref(high)):
                return None
            span = max(1, high.value - low.value)
            return round((cur.value - low.value) * 100 / span)

        try:
            values = [v for v in self._each(read) if v is not None]
        except Exception:
            return None
        return values[0] if values else None

    def set(self, value: int) -> bool:
        if not self.ok:
            return False
        import ctypes
        from ctypes import wintypes

        def write(handle):
            low, cur, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            if not ctypes.windll.dxva2.GetMonitorBrightness(handle, ctypes.byref(low), ctypes.byref(cur),
                                                            ctypes.byref(high)):
                return False
            target = low.value + round((high.value - low.value) * value / 100)
            return bool(ctypes.windll.dxva2.SetMonitorBrightness(handle, target))

        try:
            return any(r for r in self._each(write))
        except Exception:
            return False


# -- WMI (laptop panels) -----------------------------------------------------------------
class WmiBackend:
    name = "wmi"

    def __init__(self, run: Callable[[str, float], str]) -> None:
        self._run = run                      # run(script, timeout) -> text

    def get(self) -> int | None:
        text = self._run(WMI_GET, 8.0)
        for line in reversed(text.strip().splitlines()):
            line = line.strip()
            if line.isdigit():
                return max(0, min(100, int(line)))
        return None

    def set(self, value: int) -> bool:
        text = self._run(wmi_set_script(value), 10.0).lower()
        return "ok" in text and "unsupported" not in text and "__error__" not in text


class Brightness:
    """One object the rest of echo talks to: get() -> 0..100 | None, set(0..100) -> (ok, message)."""

    def __init__(self, backends: list, clock: Callable[[], float] = time.monotonic) -> None:
        self.backends = backends
        self._clock = clock
        self._lock = threading.Lock()
        self._active = None                  # the backend that answered last
        self._dead_until = 0.0
        self._last: int | None = None

    @property
    def supported(self) -> bool:
        return self._active is not None

    def get(self, force: bool = False) -> int | None:
        with self._lock:
            now = self._clock()
            if self._active is None and not force and now < self._dead_until:
                return None
            order = ([self._active] if self._active else []) + [b for b in self.backends if b is not self._active]
            for backend in order:
                try:
                    value = backend.get()
                except Exception:
                    value = None
                if value is not None:
                    self._active, self._last = backend, value
                    return value
            self._active = None
            self._dead_until = now + RETRY_UNSUPPORTED_S
            return None

    def set(self, value: int) -> tuple[bool, str]:
        value = max(0, min(100, int(value)))
        with self._lock:
            order = ([self._active] if self._active else []) + [b for b in self.backends if b is not self._active]
            for backend in order:
                try:
                    if backend.set(value):
                        self._active, self._last = backend, value
                        return True, f"الإضاءة {value}%"
                except Exception:
                    continue
        return False, "الشاشة دي مش بتدعم التحكم في الإضاءة"

    def last(self) -> int | None:
        return self._last
