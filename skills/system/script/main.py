"""System skill: CPU, memory, the graphics card (or battery), clock."""
from __future__ import annotations

import datetime


def create(ctx):
    return Skill()


class Skill:
    def __init__(self) -> None:
        self._shown = {}
        self._last = 0.0

    SOURCES = (("cpu", "cpu"), ("memory", "memory"), ("gpu", "gpu_load"))

    def tick(self, ctx, dt: float) -> None:
        """Ease the meters towards each new sample instead of jumping."""
        for key, attribute in self.SOURCES:
            target = getattr(ctx.system, attribute, None)
            if target is None:
                self._shown.pop(key, None)
            else:
                value = self._shown.get(key, float(target))
                self._shown[key] = value + (target - value) * min(1.0, dt * 5.0)

    def state(self, ctx) -> dict:
        probe = ctx.system
        battery = probe.battery
        if battery is None:
            status = "on mains power" if not probe.on_battery else "battery unavailable"
        else:
            status = f"{'charging' if probe.charging else 'on battery'} \u00b7 {battery}%"
        # The third meter is the graphics card when there is one, and the
        # battery when there is not: a desktop has no battery to show.
        gpu = getattr(probe, "gpu_load", None)
        gpu_temp = getattr(probe, "gpu_temp", None)
        if gpu is not None:
            power_value = self._shown.get("gpu", gpu)
            power_label = f"GPU {gpu_temp}\u00b0" if gpu_temp is not None else "GPU"
        else:
            power_value = battery
            power_label = "Battery"
        disk_percent = getattr(probe, "disk_percent", None)
        disk_free = getattr(probe, "disk_free", None)
        if disk_percent is None or disk_free is None:
            disk_label = "Disk —"
            disk_value = None
        else:
            disk_label = f"{getattr(probe, 'disk_name', 'C:')} {disk_free:.0f} GB free"
            disk_value = round(100 - disk_percent, 1)
        gpu_name = getattr(probe, "gpu_name", None)
        gpu_badge = str(gpu_name or "")
        if len(gpu_badge) > 26:
            gpu_badge = gpu_badge[:24].rstrip() + "…"
        now = datetime.datetime.now()
        return {
            "cpu": self._shown.get("cpu", probe.cpu),
            "memory": self._shown.get("memory", probe.memory),
            "battery": battery,
            "power_value": power_value,
            "power_label": power_label,
            "gpu_name": gpu_name,
            "gpu_badge": gpu_badge,
            "disk_label": disk_label,
            "disk_value": disk_value,
            "disk_percent": disk_percent,
            "clock": now.strftime("%H:%M"),
            "day": now.strftime("%A %d %B"),
            "status": status,
            "dnd": "DND on" if ctx.notifications.data["dnd"] else "DND off",
            "notifications": len(ctx.notifications.data["items"]),
        }

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        probe = ctx.system
        if ident in ("volume_down", "system.volume_down"):
            probe.volume_step(-1)
        elif ident in ("volume_up", "system.volume_up"):
            probe.volume_step(1)
        elif ident in ("volume_mute", "system.volume_mute"):
            probe.toggle_mute()
        elif ident in ("brightness_down", "system.brightness_down"):
            probe.brightness_step(-1)
        elif ident in ("brightness_up", "system.brightness_up"):
            probe.brightness_step(1)
        elif ident in ("wifi", "system.wifi"):
            probe.wifi_toggle()
        elif ident in ("bluetooth", "system.bluetooth"):
            probe.open_bluetooth_settings()
        elif ident in ("dnd", "system.dnd"):
            ctx.notifications.set_dnd(not ctx.notifications.data["dnd"])
        elif ident in ("notifications_clear", "system.notifications_clear"):
            ctx.notifications.clear()
        else:
            return False
        return True
