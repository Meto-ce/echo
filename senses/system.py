"""
Windows system state the notch can show and flip.

Wi-Fi and Bluetooth go through the WinRT radio API when it is installed, which
needs no admin rights; otherwise it falls back to netsh and says plainly what
Windows refused. Volume is sent as the keyboard's own volume keys, which works
everywhere with no extra package. Brightness only exists on panels that support
it, and the row hides itself when it does not.
"""
from __future__ import annotations

import asyncio
import ctypes
import subprocess
import sys
import queue
import threading
import time

from core.bus import SYSTEM, Bus
from senses.brightness import Brightness, DdcBackend, WmiBackend

CREATE_NO_WINDOW = 0x08000000
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
KEYEVENTF_KEYUP = 0x0002

POWERSHELL = ("powershell", "-NoProfile", "-NonInteractive", "-Command")
def _run(args: tuple[str, ...], timeout: float = 8.0) -> str:
    if sys.platform != "win32":
        return ""
    try:
        result = subprocess.run(
            list(args), capture_output=True, text=True, timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return (result.stdout or "") + (result.stderr or "")
    except Exception as error:
        return f"__error__{error}"


def _radios():
    """The WinRT radio module, or None when it is not installed."""
    try:
        from winrt.windows.devices import radios
        return radios
    except Exception:
        return None


def _open_endpoint():
    """The default speaker's volume interface via pycaw, or None. Must run on the COM thread."""
    if sys.platform != "win32":
        return None
    try:
        from pycaw.pycaw import AudioUtilities
        device = AudioUtilities.GetSpeakers()
        volume = getattr(device, "EndpointVolume", None)    # newer pycaw
        if volume is not None:
            return volume
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume
        interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))
    except Exception:
        return None


class _ComThread:
    """One thread owns every COM audio call.

    COM objects belong to the thread that made them. The old code rebuilt the endpoint (and called
    CoInitialize) on whatever thread asked, including the UI thread on every pixel of a slider drag.
    Here the endpoint is made once, kept, rebuilt only after a failure, and the slider's "latest
    value wins" so a fast drag never queues hundreds of calls.
    """

    def __init__(self, opener=_open_endpoint) -> None:
        self._open = opener
        self._jobs: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._endpoint = None
        self._pending_level: float | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="echo-audio-com", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        while True:
            job = self._jobs.get()
            if job is None:
                return
            fn, box, done = job
            try:
                if self._endpoint is None:
                    self._endpoint = self._open()
                box["value"] = fn(self._endpoint) if self._endpoint is not None else None
            except Exception as error:
                box["error"] = error
                self._endpoint = None                       # device changed or went away: reopen next time
            finally:
                done.set()

    def call(self, fn, timeout: float = 3.0):
        self._ensure()
        box: dict = {}
        done = threading.Event()
        self._jobs.put((fn, box, done))
        if not done.wait(timeout) or "error" in box:
            return None
        return box.get("value")

    def set_level_latest(self, level: float) -> None:
        """Fire and forget; only the newest value is ever applied."""
        with self._lock:
            already_queued = self._pending_level is not None
            self._pending_level = level
        if already_queued:
            return

        def apply(endpoint):
            with self._lock:
                value, self._pending_level = self._pending_level, None
            if value is None or endpoint is None:
                return None
            endpoint.SetMasterVolumeLevelScalar(max(0.0, min(1.0, float(value))), None)
            if value > 0.01 and endpoint.GetMute():
                endpoint.SetMute(0, None)
            return True

        self._ensure()
        self._jobs.put((apply, {}, threading.Event()))


_COM = _ComThread()


class SystemSense:
    """Every system read and write the notch uses, in one place."""

    def __init__(self) -> None:
        self.windows = sys.platform == "win32"
        self.brightness_control = Brightness([DdcBackend(), WmiBackend(lambda script, t: _run(POWERSHELL + (script,), t))])

    # -- real volume level (needs `pip install pycaw`) ---------------------------
    def get_volume(self) -> float | None:
        """0..1, or None when the level cannot be read (the panel then shows +/- keys)."""
        value = _COM.call(lambda e: float(e.GetMasterVolumeLevelScalar()))
        return value if isinstance(value, float) else None

    def set_volume(self, level: float, wait: bool = False) -> bool:
        """Set the master volume. By default returns at once (the newest value wins), safe on the UI thread."""
        level = max(0.0, min(1.0, float(level)))
        if not self.windows:
            return False
        if wait:
            def apply(endpoint):
                endpoint.SetMasterVolumeLevelScalar(level, None)
                if level > 0.01 and endpoint.GetMute():
                    endpoint.SetMute(0, None)
                return True
            return bool(_COM.call(apply))
        _COM.set_level_latest(level)
        return True

    def is_muted(self) -> bool | None:
        value = _COM.call(lambda e: bool(e.GetMute()))
        return value if isinstance(value, bool) else None

    # -- read ------------------------------------------------------------------
    def radios_available(self) -> bool:
        return _radios() is not None

    @staticmethod
    def _ssid_from(text: str) -> str:
        for line in text.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip().lower()
            if "bssid" in key:
                continue
            if "ssid" in key or "اسم الشبكة" in key:
                value = value.strip()
                if value:
                    return value
        return ""

    def wifi(self) -> dict:
        """Radio state first (no locale involved), netsh for the network name."""
        if not self.windows:
            return {"available": False, "on": False, "detail": "ويندوز بس"}
        module = _radios()
        radio_on = self._radio_state(module, "WIFI") if module is not None else None

        text = _run(("netsh", "wlan", "show", "interfaces"))
        ssid = ""
        connected: bool | None = None
        if text and "__error__" not in text:
            lowered = text.lower()
            if "no wireless interface" in lowered or "لا يوجد" in text:
                connected = False
            else:
                ssid = self._ssid_from(text)
                disconnected = ("disconnected" in lowered) or ("غير متصل" in text)
                connected = bool(ssid) or ("connected" in lowered) or ("متصل" in text)
                if disconnected:
                    connected = False

        if radio_on is None and connected is None:
            return {"available": False, "on": False, "detail": "مش قادر أقرأ الحالة"}

        on = radio_on if radio_on is not None else bool(connected)
        detail = ssid or ("متصل" if on else "مقفول")
        return {"available": True, "on": bool(on), "detail": detail}

    def bluetooth(self) -> dict:
        if not self.windows:
            return {"available": False, "on": False, "detail": "ويندوز بس"}
        module = _radios()
        if module is not None:
            state = self._radio_state(module, "BLUETOOTH")
            if state is not None:
                return {"available": True, "on": state, "detail": "شغال" if state else "مقفول"}
        text = _run(POWERSHELL + (
            "(Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
            "Where-Object {$_.Status -eq 'OK'}).Count",))
        try:
            count = int(text.strip().splitlines()[-1])
        except Exception:
            return {"available": False, "on": False, "detail": "محتاج winrt-Windows.Devices.Radios"}
        return {"available": True, "on": count > 0, "detail": f"{count} جهاز" if count else "مقفول"}

    def brightness(self) -> int | None:
        if not self.windows:
            return None
        return self.brightness_control.get()

    def snapshot(self, with_brightness: bool = False) -> dict:
        payload = {"wifi": self.wifi(), "bluetooth": self.bluetooth()}
        payload["volume"] = self.get_volume()
        payload["muted"] = self.is_muted()
        if with_brightness:
            payload["brightness"] = self.brightness()
        return payload

    # -- write -----------------------------------------------------------------
    def _radio_state(self, module, kind_name: str) -> bool | None:
        try:
            kind = getattr(module.RadioKind, kind_name)
            wanted = module.RadioState

            async def _read():
                radios = await module.Radio.get_radios_async()
                for radio in radios:
                    if radio.kind == kind:
                        return radio.state == wanted.ON
                return None

            return asyncio.run(_read())
        except Exception:
            return None

    def _radio_set(self, kind_name: str, on: bool) -> str | None:
        module = _radios()
        if module is None:
            return None
        try:
            kind = getattr(module.RadioKind, kind_name)
            wanted = module.RadioState.ON if on else module.RadioState.OFF

            async def _write():
                radios = await module.Radio.get_radios_async()
                for radio in radios:
                    if radio.kind == kind:
                        result = await radio.set_state_async(wanted)
                        return str(result)
                return "notfound"

            outcome = asyncio.run(_write())
            return "ok" if outcome == "ok" else outcome
        except Exception as error:
            return f"{type(error).__name__}: {error}"

    def toggle_wifi(self, on: bool) -> str:
        if not self.windows:
            return "ويندوز بس"
        outcome = self._radio_set("WIFI", on)
        if outcome == "ok":
            return "الواي فاي اتغير"
        text = _run(("netsh", "interface", "set", "interface", "name=Wi-Fi",
                     f"admin={'enabled' if on else 'disabled'}"))
        if "__error__" in text:
            return "محتاج صلاحية أدمن لتشغيل/قفل الواي فاي"
        lowered = text.lower()
        if "requires elevation" in lowered or "access is denied" in lowered or "رفض" in lowered:
            return "محتاج صلاحية أدمن لتشغيل/قفل الواي فاي"
        return "الواي فاي اتغير" if not lowered.strip() else text.strip()[:80]

    def toggle_bluetooth(self, on: bool) -> str:
        if not self.windows:
            return "ويندوز بس"
        outcome = self._radio_set("BLUETOOTH", on)
        if outcome == "ok":
            return "البلوتوث اتغير"
        if outcome == "notfound":
            return "مفيش راديو بلوتوث في الجهاز"
        return "محتاج winrt-Windows.Devices.Radios لتغيير البلوتوث"

    def volume(self, action: str, steps: int = 2) -> str:
        if not self.windows:
            return "ويندوز بس"
        key = {"up": VK_VOLUME_UP, "down": VK_VOLUME_DOWN, "mute": VK_VOLUME_MUTE}.get(action)
        if key is None:
            return "action غلط"
        repeat = 1 if action == "mute" else max(1, int(steps))
        try:
            user32 = ctypes.windll.user32
            for _ in range(repeat):
                user32.keybd_event(key, 0, 0, 0)
                user32.keybd_event(key, 0, KEYEVENTF_KEYUP, 0)
        except Exception as error:
            return f"فشل: {error}"
        return {"up": "الصوت على", "down": "الصوت وطي", "mute": "كتم"}[action]

    def set_brightness(self, value: int) -> str:
        if not self.windows:
            return "ويندوز بس"
        return self.brightness_control.set(int(value))[1]

    def capabilities(self) -> dict:
        return {
            "wifi": self.windows,
            "bluetooth": self.windows,
            "volume": self.windows,
            "brightness": self.brightness_control.supported or self.brightness() is not None,
        }


class SystemSensor:
    """Polls system state in the background and puts it on the bus.

    Fast (poll_ms) only while the control centre is on screen; otherwise it sleeps for IDLE_S, since
    nothing paints this data and every poll runs netsh and WinRT calls. `poll_now` and
    `set_active(True)` wake it immediately.
    """

    IDLE_S = 60.0

    def __init__(self, bus: Bus, poll_ms: int = 2500) -> None:
        self.bus = bus
        self.poll_ms = max(800, int(poll_ms))
        self.sense = SystemSense()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._busy = threading.Lock()
        self.thread: threading.Thread | None = None
        self.with_brightness = False
        self.active = False

    def start(self) -> None:
        if self.thread is not None:
            return
        self.thread = threading.Thread(target=self._loop, name="echo-system", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def set_active(self, active: bool) -> None:
        was, self.active = self.active, bool(active)
        if self.active and not was:
            self._wake.set()

    def poll_now(self) -> None:
        self._wake.set()

    def _emit(self, with_brightness: bool = False) -> None:
        if not self._busy.acquire(blocking=False):            # one read at a time, never a pile-up
            return
        try:
            payload = self.sense.snapshot(with_brightness=with_brightness)
            payload["message"] = ""
            self.bus.emit(SYSTEM, **payload)
        except Exception as error:
            print(f"[system] {error}")
        finally:
            self._busy.release()

    def _loop(self) -> None:
        tick = 0
        while not self._stop.is_set():
            self.with_brightness = tick % 3 == 0
            self._emit(self.with_brightness)
            tick += 1
            self._wake.wait(self.poll_ms / 1000 if self.active else self.IDLE_S)
            self._wake.clear()


def battery_state():
    """Battery percentage straight from Windows, with no extra package."""
    try:
        import ctypes

        class Power(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("Reserved1", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_uint32),
                ("BatteryFullLifeTime", ctypes.c_uint32),
            ]

        status = Power()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return None
        percent = int(status.BatteryLifePercent)
        if percent < 0 or percent > 100:
            return None
        return {"percent": percent, "plugged": status.ACLineStatus == 1}
    except Exception:
        return None
