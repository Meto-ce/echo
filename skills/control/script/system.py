"""The system: readings, volume, brightness, the lock, sleep, power, Wi-Fi.

Readings are safe and run at once. Volume and brightness are one tap each and
run at once. Locking, sleeping and shutting down are the confirm tier: they end
what he is doing, and one of them can lose his work.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys

IS_WINDOWS = sys.platform.startswith("win")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NO_SYSTEM = "مهارة النظام مش متاحة في النسخة دي"
ACTIONS = ("up", "down", "mute")


def _probe(ctx):
    return getattr(getattr(ctx, "notch", None), "system", None)


def _uptime() -> float:
    try:
        if IS_WINDOWS:
            kernel32 = ctypes.windll.kernel32
            kernel32.GetTickCount64.restype = ctypes.c_ulonglong
            return kernel32.GetTickCount64() / 1000.0
        with open("/proc/uptime", encoding="ascii") as handle:
            return float(handle.read().split()[0])
    except (OSError, ValueError, AttributeError):
        return 0.0


def _span(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h"
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def status(ctx, guard):
    """CPU, memory, battery, the system drive and how long the machine has been up."""
    probe = _probe(ctx)
    lines = []
    if probe is not None:
        try:
            probe.sample()
        except Exception:                                  # noqa: BLE001 - a reading never breaks a step
            pass
        if probe.cpu is not None:
            lines.append(f"المعالج {probe.cpu}%")
        if probe.memory is not None:
            lines.append(f"الرام {probe.memory}%")
        if probe.battery is not None:
            lines.append(f"البطارية {probe.battery}%" + (" (بتشحن)" if probe.charging else ""))
    root = (os.environ.get("SystemDrive", "C:") + "\\") if IS_WINDOWS else "/"
    try:
        usage = shutil.disk_usage(root)
        free = usage.free / (1024 ** 3)
        lines.append(f"فاضي على {root} {free:.1f} جيجا من {usage.total / (1024 ** 3):.0f}")
    except OSError:
        pass
    up = _uptime()
    if up:
        lines.append(f"شغال من {_span(up)}")
    lines.append(f"النظام {sys.platform}")
    return {"ok": True, "out": "\n".join(lines)}


def volume(ctx, guard, action="up"):
    """One step of the volume, or mute."""
    probe = _probe(ctx)
    if probe is None:
        return {"ok": False, "out": NO_SYSTEM}
    wanted = str(action or "up").strip().lower()
    if wanted not in ACTIONS:
        return {"ok": False, "out": f"الصوت: {', '.join(ACTIONS)} بس"}
    if wanted == "mute":
        probe.toggle_mute()
        return {"ok": True, "out": "ظبطت الكتم"}
    probe.volume_step(1 if wanted == "up" else -1)
    return {"ok": True, "out": "عليت الصوت" if wanted == "up" else "وطيت الصوت"}


def _volume_undo(ctx, guard, action="up"):
    back = {"up": "down", "down": "up", "mute": "mute"}.get(str(action or "up").strip().lower())
    return {"cap": "system.volume", "params": {"action": back}} if back else None


def _brightness_undo(ctx, guard, action="up"):
    back = {"up": "down", "down": "up"}.get(str(action or "up").strip().lower())
    return {"cap": "system.brightness", "params": {"action": back}} if back else None


def brightness(ctx, guard, action="up"):
    """One step of the screen brightness."""
    probe = _probe(ctx)
    if probe is None:
        return {"ok": False, "out": NO_SYSTEM}
    wanted = str(action or "up").strip().lower()
    if wanted not in ("up", "down"):
        return {"ok": False, "out": "السطوع: up أو down بس"}
    probe.brightness_step(1 if wanted == "up" else -1)
    return {"ok": True, "out": "نورت الشاشة" if wanted == "up" else "وطيت السطوع"}


def lock(ctx, guard):
    """Lock the workstation."""
    if not IS_WINDOWS:
        return {"ok": False, "out": "قفل الشاشة على ويندوز بس"}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "قفل الشاشة محتاج تأكيدك"}
    if not ctypes.windll.user32.LockWorkStation():
        return {"ok": False, "out": "مقدرتش أقفل الشاشة"}
    return {"ok": True, "out": "قفلت الشاشة"}


def sleep(ctx, guard):
    """Put the machine to sleep."""
    if not IS_WINDOWS:
        return {"ok": False, "out": "النوم على ويندوز بس"}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "النوم محتاج تأكيدك"}
    try:
        ctypes.windll.powrprof.SetSuspendState(False, True, False)
    except (AttributeError, OSError) as exc:
        return {"ok": False, "out": f"مقدرتش أنيم الجهاز: {exc}"}
    return {"ok": True, "out": "الجهاز هينام"}


def power(ctx, guard, action="shutdown"):
    """Shut down, restart or sign out. Always his word first."""
    if not IS_WINDOWS:
        return {"ok": False, "out": "إدارة الطاقة على ويندوز بس"}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": f"{action} محتاج تأكيدك"}
    flags = {"shutdown": "/s", "restart": "/r", "logoff": "/l"}
    wanted = str(action or "shutdown").strip().lower()
    if wanted not in flags:
        return {"ok": False, "out": f"الطاقة: {', '.join(flags)} بس"}
    try:
        subprocess.run(["shutdown", flags[wanted], "/t", "0"], capture_output=True,
                       timeout=12, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "out": f"مقدرتش أنفذ: {exc}"}
    return {"ok": True, "out": {"shutdown": "الجهاز هيقفل", "restart": "الجهاز هيعيد التشغيل",
                                "logoff": "هسجل خروج"}[wanted]}


def wifi(ctx, guard):
    """Toggle the Wi-Fi adapter, or open the settings when it needs admin rights."""
    probe = _probe(ctx)
    if probe is None:
        return {"ok": False, "out": NO_SYSTEM}
    probe.wifi_toggle()
    return {"ok": True, "out": "ظبطت الواي فاي"}


def settings(ctx, guard, page="wifi"):
    """Open one page of Windows' own settings."""
    probe = _probe(ctx)
    if probe is None:
        return {"ok": False, "out": NO_SYSTEM}
    wanted = str(page or "wifi").strip().lower()
    opened = (probe.open_bluetooth_settings() if wanted.startswith("blue")
              else probe.open_network_settings() if wanted.startswith(("wifi", "network", "net"))
              else probe._open_settings(f"ms-settings:{wanted}"))       # noqa: SLF001 - same package
    if not opened:
        return {"ok": False, "out": f"مقدرتش أفتح إعدادات {wanted}"}
    return {"ok": True, "out": f"فتحت إعدادات {wanted}"}
