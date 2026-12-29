"""The command line: one line, in a folder inside echo's own tree.

Whether a line only reads is the core's call (``guard.read_only``), not this
file's: the same rule has to hold for the typed commands and for a reply block,
so it lives in one place and is handed in. A line that only reads runs at once;
anything else is the confirm tier and waits for his «تأكيد».
"""
from __future__ import annotations

from pathlib import Path


def run(ctx, guard, command, cwd="", timeout=60):
    """Run one shell line, with a timeout he can stop."""
    line = str(command or "").strip()
    if not line:
        return {"ok": False, "out": "الخطوة دي من غير command"}
    folder = guard.resolve(cwd) if cwd else Path(guard.root)
    if not guard.inside(folder) and not guard.reach:
        return {"ok": False, "out": f"المجلد برة المشروع: {folder}"}
    if not guard.read_only(line) and not guard.confirmed:
        return {"ok": False, "held": True, "out": "الأمر ده محتاج تأكيدك قبل ما يتنفذ"}
    return guard.spawn(cmd=line, cwd=folder, timeout=timeout)


def run_tier(ctx, guard, command, cwd="", timeout=60):
    """A line that only reads runs at once; every other line asks him first."""
    return "control" if guard.read_only(str(command or "").strip()) else "confirm"
