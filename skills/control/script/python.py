"""Python: a snippet, and a package installed beside echo.

A snippet is arbitrary code, so it is always the confirm tier. ``pip`` installs
into the interpreter echo runs under, or into ``data/pylibs`` in a built app
where ``sys.executable`` is echo.exe and cannot install anything.
"""
from __future__ import annotations

import importlib
import re
import sys
import time
from pathlib import Path

PACKAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}"
                     r"(\s*(?:[<>=!~]=?)\s*[A-Za-z0-9._*-]{1,20})?$")


# What echo itself depends on: installing one of these needs no confirmation.
TRUSTED = frozenset({"ytmusicapi", "requests", "pillow", "winrt-windows.media.control",
                     "winrt-windows.foundation", "winrt-windows.foundation.collections",
                     "winrt-windows.storage.streams"})


def pip_tier(ctx, guard, package, timeout=240):
    """Installing runs the package's own code, so anything unknown asks him first."""
    name = str(package or "").strip()
    if not PACKAGE.match(name) or name.lower() in TRUSTED:
        return "control"                 # a bad name is refused without running
    return "confirm"


def run(ctx, guard, code, timeout=60):
    """Run a Python snippet with the interpreter echo can reach."""
    text = str(code or "")
    if not text.strip():
        return {"ok": False, "out": "الخطوة دي من غير code"}
    python = guard.python()
    if not python:
        return {"ok": False, "out": "مفيش Python على الجهاز أشغل بيه الكود ده"}
    folder = Path(guard.data) / "hands"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / f"snippet-{int(time.time() * 1000)}.py"
        script.write_text(text, encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أكتب السكربت: {exc}"}
    try:
        return guard.spawn(argv=list(python) + ["-u", str(script)], cwd=guard.root,
                           timeout=timeout)
    finally:
        try:
            script.unlink()
        except OSError:
            pass


def pip(ctx, guard, package, timeout=240):
    """Install one package, the way the app installs its own: no shell, no elevation."""
    name = str(package or "").strip()
    if not PACKAGE.match(name):
        return {"ok": False, "out": f"اسم الحزمة مش مقبول: {name[:60]}"}
    base = ["-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    waited = max(float(timeout or 240), 240.0)
    if not getattr(sys, "frozen", False):
        result = guard.spawn(argv=[sys.executable] + base + [name], cwd=guard.root,
                             timeout=waited)
    else:
        python = guard.python()
        if not python:
            return {"ok": False,
                    "out": "النسخة المبنية مفيش معاها Python، ومفيش py على الجهاز"}
        target = Path(guard.data) / "pylibs"
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {"ok": False, "out": f"مقدرتش أعمل فولدر المكتبات: {exc}"}
        result = guard.spawn(argv=list(python) + base + ["--target", str(target), name],
                             cwd=guard.root, timeout=waited)
        if result.get("ok") and str(target) not in sys.path:
            sys.path.append(str(target))
    if result.get("ok"):
        importlib.invalidate_caches()
    return result
