"""System skill: CPU, memory, battery, clock."""
from __future__ import annotations

import datetime


def create(ctx):
    return Skill()


class Skill:
    def __init__(self) -> None:
        self._shown = {}
        self._last = 0.0

    def tick(self, ctx, dt: float) -> None:
        """Ease the meters towards each new sample instead of jumping."""
        for key in ("cpu", "memory"):
            target = getattr(ctx.system, key)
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
        now = datetime.datetime.now()
        return {
            "cpu": self._shown.get("cpu", probe.cpu),
            "memory": self._shown.get("memory", probe.memory),
            "battery": battery,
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
