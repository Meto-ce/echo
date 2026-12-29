"""echo's own logs, and what this machine's echo actually is.

Reading them is how a step finds out why something failed instead of guessing,
and ``env`` is the first line of every diagnosis: the version, the interpreter,
whether this is a built app, the folders.
"""
from __future__ import annotations

import locale
import os
import platform
import shutil
import sys
from pathlib import Path

LOG_LIMIT = 500


def read(ctx, guard, name="hands.log", lines=40):
    """The tail of one log inside echo's data folder."""
    wanted = str(name or "hands.log").strip()
    path = Path(guard.data) / wanted
    if not guard.inside(path):
        return {"ok": False, "out": f"برة مجلد البيانات: {path}"}
    if not path.is_file():
        return {"ok": False, "out": f"مفيش لوج بالاسم ده: {path.name}"}
    try:
        lines = max(1, min(LOG_LIMIT, int(lines)))
    except (TypeError, ValueError):
        lines = 40
    try:
        rows = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أقرا اللوج: {exc}"}
    tail = rows[-lines:]
    return {"ok": True, "out": f"{path.name} · {len(rows)} سطر · آخر {len(tail)}\n"
                               + "\n".join(tail), "lines": len(rows)}


def env(ctx, guard):
    """What this echo is running on, in the lines a diagnosis needs."""
    from echo import music
    notch = getattr(ctx, "notch", None)
    skills = getattr(notch, "skills", None) or []
    lines = [
        f"echo {getattr(notch, 'version', '')}",
        f"system {platform.platform()}",
        f"python {sys.version.split()[0]} · {sys.executable}",
        f"frozen {'yes' if getattr(sys, 'frozen', False) else 'no'}",
        f"python on PATH {shutil.which('python') or shutil.which('python3') or '-'}",
        f"py on PATH {shutil.which('py') or '-'}",
        f"project {getattr(notch, 'root', guard.root)}",
        f"data {getattr(notch, 'data_dir', guard.data)}",
        f"cwd {os.getcwd()}",
        f"encoding {locale.getpreferredencoding(False)}",
        f"skills {', '.join(getattr(skill, 'id', '') for skill in skills) or '-'}",
        f"ytmusicapi {'installed' if music.available() else 'missing'}",
    ]
    return {"ok": True, "out": "\n".join(lines)}
