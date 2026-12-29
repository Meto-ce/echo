"""Programs: what is open, opening one, bringing it forward, closing it.

Windows are found through ``echo.apps``, the same enumeration the notification
centre's quick reply uses. Launching takes a program name it can resolve or a
path; closing a window is the confirm tier because the program may be holding
something he has not saved.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

IS_WINDOWS = sys.platform.startswith("win")
WM_CLOSE = 0x0010
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# The names he is most likely to type, so "افتح كروم" does not need a path.
KNOWN = {
    "chrome": "chrome", "كروم": "chrome", "google chrome": "chrome",
    "edge": "msedge", "ايدج": "msedge",
    "firefox": "firefox", "فايرفوكس": "firefox",
    "notepad": "notepad", "نوتباد": "notepad", "المفكره": "notepad",
    "explorer": "explorer", "الملفات": "explorer", "file explorer": "explorer",
    "code": "code", "vscode": "code", "vs code": "code",
    "calc": "calc", "الحاسبه": "calc",
    "taskmgr": "taskmgr", "task manager": "taskmgr", "مدير المهام": "taskmgr",
    "cmd": "cmd", "terminal": "wt", "powershell": "powershell",
    "settings": "ms-settings:", "الاعدادات": "ms-settings:",
}


def windows(ctx, guard, limit=40):
    """Every visible window: the program and its title."""
    from echo import apps as host
    try:
        limit = max(1, min(200, int(limit)))
    except (TypeError, ValueError):
        limit = 40
    found = host.windows()
    rows = [f"{exe or '?'} — {title}" for _, exe, title in found[:limit]]
    head = f"{len(found)} نافذة" + (f" (بعت {len(rows)})" if len(found) > len(rows) else "")
    return {"ok": True, "out": head + ("\n" + "\n".join(rows) if rows else ""),
            "count": len(found)}


def launch_tier(ctx, guard, target):
    """A program by name opens at once; a path or a file asks him first."""
    wanted = str(target or "").strip().strip('"').strip("'")
    if wanted.lower() in KNOWN:
        return "control"
    return "confirm" if any(c in wanted for c in "\\/:.") else "control"


def send_tier(ctx, guard, target, text):
    return "confirm" if any(c in str(text or "") for c in "\r\n") else "control"


def launch(ctx, guard, target):
    """Open a program, by a name it knows or by a path."""
    wanted = str(target or "").strip().strip('"').strip("'")
    if not wanted:
        return {"ok": False, "out": "محتاج اسم البرنامج أو مساره"}
    if launch_tier(ctx, guard, target) == "confirm" and not guard.confirmed:
        return {"ok": False, "held": True, "out": "فتح ملف أو مسار محتاج تأكيدك"}
    name = KNOWN.get(wanted.lower(), wanted)
    if name.startswith("ms-settings:"):
        try:
            os.startfile(name)                              # noqa: S606 - Windows shell open
            return {"ok": True, "out": f"فتحت {name}"}
        except (OSError, AttributeError) as exc:
            return {"ok": False, "out": f"مقدرتش أفتح {name}: {exc}"}
    found = shutil.which(name)
    try:
        if found:
            subprocess.Popen([found], creationflags=NO_WINDOW)
        elif IS_WINDOWS:
            os.startfile(name)                              # noqa: S606 - Windows shell open
        else:
            return {"ok": False, "out": f"مفيش برنامج بالاسم ده: {wanted}"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "out": f"مقدرتش أفتح {wanted}: {exc}"}
    return {"ok": True, "out": f"فتحت {wanted}"}


def focus(ctx, guard, target):
    """Bring a running program to the front."""
    from echo import apps as host
    if not host.focus(str(target or "")):
        return {"ok": False, "out": f"مفيش نافذة مفتوحة بالاسم ده: {target}"}
    return {"ok": True, "out": f"جبت {target} قدام"}


def close(ctx, guard, target):
    """Ask a window to close, the way its own X button does."""
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "قفل البرنامج محتاج تأكيدك"}
    from echo import apps as host
    window = host.find(str(target or ""))
    if not window:
        return {"ok": False, "out": f"مفيش نافذة مفتوحة بالاسم ده: {target}"}
    try:
        import ctypes
        ctypes.windll.user32.PostMessageW(window, WM_CLOSE, 0, 0)
    except (AttributeError, OSError) as exc:
        return {"ok": False, "out": f"مقدرتش أقفل {target}: {exc}"}
    return {"ok": True, "out": f"قفلت {target}"}


def send(ctx, guard, target, text):
    """Focus a program and drop text into it; he still presses Enter."""
    if send_tier(ctx, guard, target, text) == "confirm" and not guard.confirmed:
        return {"ok": False, "held": True, "out": "كتابة أكتر من سطر محتاجة تأكيدك"}
    from echo import apps as host
    if not host.send(str(target or ""), str(text or "")):
        return {"ok": False, "out": f"مقدرتش أكتب في {target}"}
    return {"ok": True, "out": f"كتبت في {target} — ابعت بنفسك"}
