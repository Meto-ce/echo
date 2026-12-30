"""His scripts: written into data/scripts, run only after «تأكيد»."""
from __future__ import annotations

import re
import sys
from pathlib import Path

NAME = re.compile(r"^[\w\-][\w\-. ]{0,60}\.(py|ps1|cmd|bat)$", re.UNICODE)
RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)\.")
MAX_CODE = 100_000


def _file(guard, name):
    text = str(name or "").strip()
    if not NAME.match(text) or RESERVED.match(text):
        return None
    return Path(guard.data) / "scripts" / text


def create(ctx, guard, name, code, overwrite=False):
    """Save a script without running it."""
    target = _file(guard, name)
    if target is None:
        return {"ok": False, "out": "اسم السكربت لازم ينتهي بـ .py أو .ps1 أو .cmd أو .bat من غير مسار"}
    body = str(code or "")
    if not body.strip() or len(body) > MAX_CODE:
        return {"ok": False, "out": "الكود فاضي أو كبير قوي"}
    if target.exists() and not guard.confirmed:
        if str(overwrite).lower() not in ("true", "1", "yes"):
            return {"ok": False, "out": f"في سكربت بالاسم ده: {target.name} (ابعت overwrite)"}
        return {"ok": False, "held": True, "out": "استبدال سكربت موجود محتاج تأكيدك"}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        # cmd.exe and Windows PowerShell 5 need their own encodings for Arabic
        encoding = "utf-8-sig" if target.suffix.lower() == ".ps1" else "utf-8"
        target.write_text(body, encoding=encoding)
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أكتب السكربت: {exc}"}
    return {"ok": True, "out": f"حفظت {target} ({len(body.splitlines())} سطر) — متنفذش لسه",
            "path": str(target)}


def create_tier(ctx, guard, name, code="", overwrite=False):
    target = _file(guard, name) if guard is not None else None
    return "confirm" if target is not None and target.exists() else "control"


def _does(path: Path) -> str:
    """The first line of a script's own description, if it has one.

    Every script here is written with a docstring that says what it does and
    whether it changes anything; the panel shows that line so he can tell what
    a name means before he runs it.
    """
    try:
        head = path.read_text(encoding="utf-8-sig", errors="replace")[:4000]
    except OSError:
        return ""
    body = ""
    if path.suffix.lower() == ".py":
        found = re.match(r'\s*(?:#![^\n]*\n)?(?:#[^\n]*\n)*\s*[rRuU]?("""|\'\'\')(.*?)\1',
                         head, re.S)
        if found:
            body = found.group(2)
    else:
        for line in head.splitlines():
            text = line.strip()
            if text.startswith("#") and not text.startswith("#!"):
                body = text.lstrip("# ").strip()
                break
            if re.match(r"(?i)^rem\b", text):
                body = text[3:].strip()
                break
    first = next((line for line in body.splitlines() if line.strip()), "")
    return " ".join(first.split()).strip()[:120]


def list(ctx, guard):
    """Every saved script, with what it says it does."""
    folder = Path(guard.data) / "scripts"
    names = sorted(p.name for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []
    rows = [{"name": name, "does": _does(folder / name)} for name in names]
    return {"ok": True, "out": f"{len(names)} سكربت" + "".join("\n" + n for n in names),
            "count": len(names), "rows": rows}


def run(ctx, guard, name, timeout=120):
    """Run a saved script. Always asks first, and shows what it is about to run."""
    target = _file(guard, name)
    if target is None or not target.is_file():
        return {"ok": False, "out": f"مفيش سكربت بالاسم ده: {name}"}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": f"تشغيل {target.name} محتاج تأكيدك"}
    suffix = target.suffix.lower()
    if suffix == ".py":
        python = guard.python()
        if not python:
            return {"ok": False, "out": "مفيش Python على الجهاز"}
        argv = [*python, "-u", str(target)]
    elif not sys.platform.startswith("win"):
        return {"ok": False, "out": "السكربت ده محتاج ويندوز"}
    elif suffix == ".ps1":
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(target)]
    else:
        argv = ["cmd", "/d", "/c", str(target)]
    return guard.spawn(argv=argv, cwd=target.parent, timeout=timeout)
