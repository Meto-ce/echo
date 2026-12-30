"""System: live readings with their history, and the switches you reach for."""
from __future__ import annotations

import ctypes
import datetime
import os
import shutil
import sys
import time
from collections import deque

from echo.canvas import fade
from echo.ui import UI, Confirm, Note, size_text

HISTORY = 40
IS_WINDOWS = sys.platform.startswith("win")


def create(ctx):
    return Skill()


def uptime_seconds() -> float:
    try:
        if IS_WINDOWS:
            kernel32 = ctypes.windll.kernel32
            kernel32.GetTickCount64.restype = ctypes.c_ulonglong
            return kernel32.GetTickCount64() / 1000.0
        with open("/proc/uptime", encoding="ascii") as handle:
            return float(handle.read().split()[0])
    except (OSError, ValueError, AttributeError):
        return 0.0


def disk_usage():
    """(used fraction, free bytes) of the system drive, or (None, 0)."""
    root = (os.environ.get("SystemDrive", "C:") + "\\") if IS_WINDOWS else "/"
    try:
        usage = shutil.disk_usage(root)
        return (usage.used / usage.total if usage.total else None), usage.free
    except OSError:
        return None, 0


def _span(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h"
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def _launch(target: str) -> bool:
    try:
        os.startfile(target)                       # noqa: S606 - Windows shell open
        return True
    except (OSError, AttributeError):
        return False


class Skill:
    def __init__(self) -> None:
        self.history = {"cpu": deque(maxlen=HISTORY), "memory": deque(maxlen=HISTORY)}
        self.confirm = Confirm()
        self.message = Note()
        self._clock = 0.0
        self._disk = (None, 0)
        self._disk_at = 0.0
        self._shown = {"cpu": None, "memory": None, "gpu": None}

    def tick(self, ctx, dt: float) -> None:
        """Ease the meters towards the last sample, and keep a point a second."""
        probe = ctx.system
        targets = {"cpu": getattr(probe, "cpu", None),
                   "memory": getattr(probe, "memory", None),
                   "gpu": getattr(probe, "gpu_load", None)}
        step = min(1.0, max(0.0, dt) * 6.0)
        for key, value in targets.items():
            if value is None:
                continue
            shown = self._shown.get(key)
            self._shown[key] = float(value) if shown is None else shown + (float(value) - shown) * step
        self._clock += dt
        if self._clock < 1.0:
            return
        self._clock = 0.0
        for key, values in self.history.items():
            value = getattr(ctx.system, key)
            if value is not None:
                values.append(float(value))

    def _drive(self):
        if not self._disk_at or time.monotonic() - self._disk_at > 30:
            self._disk, self._disk_at = disk_usage(), time.monotonic()
        return self._disk

    def _power(self, probe) -> tuple:
        """The third meter: the graphics card when there is one, else the battery."""
        load = getattr(probe, "gpu_load", None)
        temp = getattr(probe, "gpu_temp", None)
        if temp is not None:
            label = f"GPU {int(round(float(temp)))}\u00b0"
        elif load is not None:
            label = "GPU"
        else:
            label = "Battery"
        value = load if load is not None else getattr(probe, "battery", None)
        return label, value

    def _disk_card(self, probe) -> tuple:
        """The disk card: free space next to the share of it that is used."""
        percent = getattr(probe, "disk_percent", None)
        free = getattr(probe, "disk_free", None)
        name = str(getattr(probe, "disk_name", "") or "")
        if percent is None or free is None:
            return "Disk \u2014", None
        label = f"{name or 'Disk'} {int(round(float(free)))} GB free"
        return label, round(100.0 - float(percent), 1)

    def _badge(self, probe) -> str:
        """The card's name, short enough for the badge."""
        name = str(getattr(probe, "gpu_name", "") or "")
        if not name:
            return ""
        return name if len(name) <= 25 else name[:24].rstrip() + "\u2026"

    def state(self, ctx) -> dict:
        probe = ctx.system
        now = datetime.datetime.now()
        battery = probe.battery
        power_label, power_value = self._power(probe)
        disk_label, disk_value = self._disk_card(probe)
        if battery is None:
            status = "On mains power" if not probe.on_battery else "Battery unavailable"
        else:
            status = f"{'Charging' if probe.charging else 'On battery'} \u00b7 {battery}%"
        used, free = self._drive()
        return {"cpu": probe.cpu, "memory": probe.memory, "battery": battery,
                "disk": None if used is None else int(round(used * 100)), "free": free,
                "power_label": power_label, "power_value": power_value,
                "gpu_name": getattr(probe, "gpu_name", None),
                "gpu_badge": self._badge(probe),
                "disk_label": disk_label, "disk_value": disk_value,
                "clock": now.strftime("%H:%M"), "day": now.strftime("%A %d %B"),
                "status": status, "uptime": _span(uptime_seconds()),
                "dnd": bool(ctx.notifications.data["dnd"]),
                "notifications": len(ctx.notifications.data["items"])}

    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "system")
        data = self.state(ctx)
        x, y, w, h = box.x, box.y, box.w, box.h

        ui.header(box, "gauge", "System", f"{data['day']} \u00b7 up {data['uptime']}",
                  title_width=w - 180)
        ui.label(data["clock"], x + w - 140, y - 3, 140, 22, 18, ui.text_color, "right", True)
        ui.label(data["status"], x + w - 140, y + 19, 140, 13, 9, ui.muted, "right")

        top = y + 38
        each = (w - 3 * 8) / 4
        cards = (("CPU", "cpu", "", data["cpu"]),
                 ("Memory", "memory", "", data["memory"]),
                 (data["power_label"], "gpu", data["gpu_badge"], data["power_value"]),
                 (data["disk_label"], "disk", "", data["disk_value"]))
        for index, (label, key, extra, value) in enumerate(cards):
            left = x + index * (each + 8)
            ui.card(left, top, each, 74, "taskmgr" if key in ("cpu", "memory") else "", radius=12)
            ui.caption(label, left + 10, top + 7, each - 20)
            known = isinstance(value, (int, float))
            shown = ctx.notch.glide("system." + key, float(value)) if known else 0.0
            colour = ui.accent
            if known and key == "gpu" and data["power_label"] == "Battery":
                colour = ui.danger if value <= 20 and not ctx.system.charging else ui.success
            elif known and shown >= 90:
                colour = ui.danger
            elif known and shown >= 75:
                colour = ui.warning
            ui.label(f"{int(round(shown))}%" if known else "--", left + 10, top + 22, each - 20,
                     22, 17, ui.text_color, "left", True)
            history = self.history.get(key)
            if history is not None and len(history) > 1:
                ui.spark(left + 10, top + 48, each - 20, 18, history, colour)
            else:
                if extra:
                    ui.label(extra, left + 10, top + 46, each - 20, 13, 8.5, ui.muted)
                ui.bar(left + 10, top + 62, each - 20, 4, shown / 100.0, colour)

        row = top + 82
        half = (w - 8) / 2
        for left, title, down, up, icon in ((x, "Volume", "volume_down", "volume_up", "volume"),
                                            (x + half + 8, "Brightness", "brightness_down",
                                             "brightness_up", "sun")):
            ui.card(left, row, half, 34, radius=10)
            ui.icon(icon, left + 18, row + 17, 15, ui.muted)
            ui.label(title, left + 32, row + 8, half - 130, 18, 11)
            ui.button(down, left + half - 66, row + 5, 28, 24, icon="minus")
            ui.button(up, left + half - 34, row + 5, 28, 24, icon="plus")
            if title == "Volume":
                ui.button("volume_mute", left + half - 100, row + 5, 28, 24, icon="mute")

        row += 42
        armed = self.confirm.armed("sleep")
        tiles = (("wifi", "Wi-Fi", "network", False), ("bluetooth", "Bluetooth", "bluetooth", False),
                 ("dnd", "DND", "moon", data["dnd"]), ("screenshot", "Snip", "camera", False),
                 ("lock", "Lock", "lock", False), ("sleep", "Sure?" if armed else "Sleep", "power", armed),
                 ("settings", "Settings", "gear", False))
        each = (w - (len(tiles) - 1) * 6) / len(tiles)
        for index, (ident, label, icon, active) in enumerate(tiles):
            left = x + index * (each + 6)
            ui.button(ident, left, row, each, 46, kind="primary" if active else "soft", radius=11)
            ink = ui.on_accent if active else ui.text_color
            ui.icon(icon, left + each / 2, row + 17, 16, ink)
            ui.label(label, left + 2, row + 29, each - 4, 14, 8.5, ink, "center")

        row += 52
        if self.message.text:
            ui.label(self.message.text, x, row, w, 14, 9.5, ui.accent)
        if data["notifications"]:
            ui.button("notifications_clear", x + w - 120, row - 2, 120, 18,
                      f"Clear {data['notifications']} notifications", kind="ghost", size=9)
        return True

    def height(self, ctx, width: float) -> float:
        return 38 + 82 + 42 + 52 + 16

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("system.")
        probe = ctx.system
        if ident != "sleep":
            self.confirm.reset()
        if ident == "volume_down":
            probe.volume_step(-1)
        elif ident == "volume_up":
            probe.volume_step(1)
        elif ident == "volume_mute":
            probe.toggle_mute()
        elif ident == "brightness_down":
            probe.brightness_step(-1)
        elif ident == "brightness_up":
            probe.brightness_step(1)
        elif ident == "wifi":
            probe.wifi_toggle()
        elif ident == "bluetooth":
            probe.open_bluetooth_settings()
        elif ident == "dnd":
            ctx.notifications.set_dnd(not ctx.notifications.data["dnd"])
        elif ident == "notifications_clear":
            ctx.notifications.clear()
        elif ident == "screenshot":
            ctx.close()                              # out of the picture first
            _launch("ms-screenclip:")
        elif ident == "lock":
            if IS_WINDOWS:
                ctypes.windll.user32.LockWorkStation()
        elif ident == "sleep":
            if self.confirm.press("sleep"):
                if IS_WINDOWS:
                    ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
            else:
                self.message.say("Press Sleep again to confirm")
        elif ident == "settings":
            _launch("ms-settings:")
        elif ident == "taskmgr":
            _launch("taskmgr.exe")
        else:
            return False
        return True
