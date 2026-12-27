"""HUD: the level of the thing you just changed, in the notch.

Windows already handles the media keys, so this never presses anything: the host
sees the key, hands it here, and this reads where the level actually landed and
asks the notch to show it for a moment. Nothing blocks the render thread: the
read happens in a short-lived worker and the bar appears when it is back.
"""
from __future__ import annotations

import importlib
import sys
import threading
import time

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
PACKAGES = (("pycaw", "comtypes"),)


def _volume():
    """The system volume as 0..1 and whether it is muted, through CoreAudio."""
    if sys.platform != "win32":
        return None, False
    try:
        from pycaw.pycaw import AudioUtilities
    except ImportError:
        return None, False
    try:
        speakers = AudioUtilities.GetSpeakers()
        control = speakers.EndpointVolume
        return float(control.GetMasterVolumeLevelScalar()), bool(control.GetMute())
    except Exception:                                  # noqa: BLE001 - no audio device
        return None, False


def _caps_lock():
    """Whether Caps Lock is on, or None where that cannot be known."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return bool(ctypes.WinDLL("user32").GetKeyState(0x14) & 1)
    except (OSError, AttributeError):
        return None


def create(ctx):
    return Hud(ctx)


class Hud:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.installing = False
        self.notes = ""
        self._clock = 0.0
        self._caps = None
        self._charging = None
        self._warned = set()

    def _on(self, ctx, key: str, fallback=True):
        return ctx.skill_settings("hud").get(key, ctx.skill_defaults("hud").get(key, fallback))

    # -- things worth a glance that have no media key ------------------------
    def tick(self, ctx, dt: float) -> None:
        self._clock += dt
        if self._clock < 0.25:
            return
        self._clock = 0.0
        self._watch_caps(ctx)
        self._watch_power(ctx)

    def _watch_caps(self, ctx) -> None:
        on = _caps_lock()
        if on is None:
            return
        if self._caps is not None and on != self._caps and self._on(ctx, "caps"):
            ctx.notch.show_hud("caps", None, seconds=1.4,
                               text="Caps Lock on" if on else "Caps Lock off")
        self._caps = on

    def _watch_power(self, ctx) -> None:
        probe = ctx.system
        level = probe.battery
        if level is None:
            return
        charging = bool(probe.charging)
        if self._charging is not None and charging != self._charging and self._on(ctx, "power"):
            ctx.notch.show_hud("power", level / 100.0, seconds=2.0,
                               text="Charging" if charging else "Unplugged")
        self._charging = charging
        if charging:
            self._warned.clear()
        for limit in (10, 20):
            if not charging and level <= limit and limit not in self._warned:
                self._warned.update(mark for mark in (10, 20) if mark >= limit)
                if self._on(ctx, "power"):
                    ctx.notify("Battery low", f"{level}% left, plug in soon", "battery", "system")

    # -- what a key does ---------------------------------------------------
    def show(self, ctx, key: str) -> None:
        settings = ctx.skill_settings("hud")
        defaults = ctx.skill_defaults("hud")
        wanted = str(key).split("_")[0]
        if not settings.get(wanted, defaults.get(wanted, True)):
            return
        seconds = float(settings.get("seconds", defaults.get("seconds", "1.6")) or 1.6)
        if wanted == "brightness":
            threading.Thread(target=self._read_brightness, args=(ctx, seconds),
                             name="echo-hud", daemon=True).start()
            return
        threading.Thread(target=self._read_volume, args=(ctx, key, seconds),
                         name="echo-hud", daemon=True).start()

    def _read_volume(self, ctx, key: str, seconds: float) -> None:
        time.sleep(0.12)               # let Windows apply the key first
        level, muted = _volume()
        if level is None and not self.installing:
            self._install_once()          # first press pays for the level source
        ctx.notch.show_hud("volume", level, muted=muted, seconds=seconds,
                           style=str(self._on(ctx, "style", "bar")))
        if level is None:
            ctx.log("hud: no volume level yet (pycaw is being installed)")

    def _read_brightness(self, ctx, seconds: float) -> None:
        """The display reports its own level, so the bar can carry a real number."""
        time.sleep(0.12)
        level = None
        try:
            from echo.brightness import level as brightness_level
            level = brightness_level()
        except Exception:                              # noqa: BLE001 - unknown display
            level = None
        ctx.notch.show_hud("brightness", level, seconds=seconds,
                           style=str(self._on(ctx, "style", "bar")))

    def _install_once(self) -> None:
        """CoreAudio needs pycaw; fetch it in the background, once, and carry on."""
        if self.installing or sys.platform != "win32":
            return
        self.installing = True

        def work() -> None:
            import subprocess
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                                "--disable-pip-version-check", *PACKAGES[0]],
                               capture_output=True, timeout=300, creationflags=NO_WINDOW)
                importlib.invalidate_caches()
            except Exception:                          # noqa: BLE001 - no pip, no level
                pass
            finally:
                self.installing = False

        threading.Thread(target=work, name="echo-hud-install", daemon=True).start()
