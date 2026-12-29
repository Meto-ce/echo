"""Files and folders: list, read, write, copy, move, delete, find, stat.

Every path is resolved through the guard, so the answer to "may I touch this?"
is the same whether the step came from a reply block, from mock or from a test.
Anything outside echo's own project and its data folder is the confirm tier and
needs his «تأكيد» - the catalogue says so and the guard enforces it.
"""
from __future__ import annotations

import datetime
import fnmatch
import shutil
from pathlib import Path

from echo import journal

OUTSIDE = "برة المشروع"
MAX_READ = 2000
MAX_LINES = 4000


def _place(guard, raw):
    """(path, problem): the path a step named, or why it may not be used."""
    path = guard.resolve(raw)
    if not guard.inside(path) and not guard.reach:
        return None, f"{OUTSIDE}: {path}"
    return path, ""


def _guarded(guard, *paths):
    """True when one of these changes code or settings and he has not said yes."""
    return not guard.confirmed and any(guard.sensitive(p) for p in paths if p not in (None, ""))


def _ask(*paths):
    return {"ok": False, "held": True,
            "out": "ده بيغيّر كود أو إعدادات echo ومحتاج تأكيدك: " + " · ".join(str(p) for p in paths)}


def write_tier(ctx, guard, path, text="", append=False):
    return "confirm" if guard is not None and guard.sensitive(path) else "control"


def copy_tier(ctx, guard, source, destination, overwrite=False):
    if guard is None:
        return "control"
    return "confirm" if guard.sensitive(destination) or _look(guard, source) == "confirm" else "control"


def move_tier(ctx, guard, source, destination, overwrite=False):
    if guard is not None and (guard.sensitive(source) or guard.sensitive(destination)):
        return "confirm"
    return "control"


def _look(guard, *paths):
    """A secret-looking file outside echo's folders is read only on his word."""
    from echo.autonomy import secret
    if guard is not None and any(p and not guard.inside(p) and secret(guard.resolve(p)) for p in paths):
        return "confirm"
    return "read"


def read_tier(ctx, guard, path, lines=200, offset=0):
    return _look(guard, path)


def _refuse(guard, *paths):
    """The first path outside echo's folders, when he has not confirmed it."""
    if guard.confirmed:
        return ""
    for raw in paths:
        if raw in (None, ""):
            continue
        path = guard.resolve(raw)
        if not guard.inside(path):
            return f"{OUTSIDE} ومحتاج تأكيدك: {path}"
    return ""


def list(ctx, guard, path=".", limit=200):
    """What is in a folder, one line each, folders first."""
    folder, problem = _place(guard, path or ".")
    if folder is None:
        return {"ok": False, "out": problem}
    if not folder.is_dir():
        return {"ok": False, "out": f"مفيش فولدر بالمسار ده: {folder}"}
    try:
        limit = max(1, min(500, int(limit)))
    except (TypeError, ValueError):
        limit = 200
    try:
        entries = sorted(folder.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أقرا الفولدر: {exc}"}
    rows = []
    for entry in entries[:limit]:
        try:
            size = entry.stat().st_size
        except OSError:
            size = 0
        rows.append(f"{'/' if entry.is_dir() else ' '} {entry.name}  {size}")
    more = len(entries) - len(rows)
    head = f"{folder} · {len(entries)} عنصر" + (f" (بعت {len(rows)})" if more > 0 else "")
    return {"ok": True, "out": head + ("\n" + "\n".join(rows) if rows else ""),
            "count": len(entries)}


def read(ctx, guard, path, lines=200, offset=0):
    """One text file, by line range."""
    target, problem = _place(guard, path)
    if target is None:
        return {"ok": False, "out": problem}
    if read_tier(ctx, guard, path) == "confirm" and not guard.confirmed:
        return {"ok": False, "held": True, "out": f"الملف ده شكله فيه أسرار ومحتاج تأكيدك: {target}"}
    if not target.is_file():
        return {"ok": False, "out": f"مفيش ملف بالمسار ده: {target}"}
    try:
        lines = max(1, min(MAX_READ, int(lines)))
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        lines, offset = 200, 0
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أقرا {target}: {exc}"}
    rows = text.splitlines()
    chunk = rows[offset:offset + lines]
    head = f"{target} · {len(rows)} سطر · من {offset} بعت {len(chunk)}"
    return {"ok": True, "out": head + ("\n" + "\n".join(chunk) if chunk else ""),
            "lines": len(rows)}


def write(ctx, guard, path, text="", append=False):
    """Write or append text; outside echo's folders it needs his word first."""
    target = guard.resolve(path)
    if not guard.inside(target) and not guard.confirmed:
        return {"ok": False, "held": True,
                "out": f"الكتابة برة المشروع محتاجة تأكيد: {target}"}
    if _guarded(guard, target):
        return _ask(target)
    data = str(text if text is not None else "")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if append:
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(data)
        else:
            target.write_text(data, encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أكتب {target}: {exc}"}
    return {"ok": True, "out": f"كتبت {len(data)} حرف في {target}", "bytes": len(data)}


def _write_undo(ctx, guard, path, text="", append=False):
    target = guard.resolve(path)
    if not target.exists():
        return {"cap": "files.restore", "params": {"path": str(target), "source": ""}}
    kept = journal.Journal(guard.data).backup(target)
    return {"cap": "files.restore", "params": {"path": str(target), "source": kept}} if kept else None


def _move_undo(ctx, guard, source, destination, overwrite=False):
    old, new = guard.resolve(source), guard.resolve(destination)
    if new.exists():
        return None                              # something was replaced: no honest undo
    return {"cap": "files.move", "params": {"source": str(new), "destination": str(old)}}


def _copy_undo(ctx, guard, source, destination, overwrite=False):
    new = guard.resolve(destination)
    if new.exists():
        return None
    return {"cap": "files.restore", "params": {"path": str(new), "source": ""}}


def _mkdir_undo(ctx, guard, path):
    target = guard.resolve(path)
    return None if target.exists() else {"cap": "files.restore",
                                         "params": {"path": str(target), "source": ""}}


def restore_tier(ctx, guard, path, source=""):
    """Free only as the exact undo of something echo itself did."""
    if guard is None:
        return "control"
    if not guard.inside(path) or guard.sensitive(path):
        return "confirm"
    wanted = {"path": str(guard.resolve(path)), "source": str(source or "")}
    owed = journal.Journal(guard.data).owes("files.restore", wanted)
    return "control" if owed else "confirm"


def restore(ctx, guard, path, source=""):
    """Put back what echo set aside; with no source, set aside what is there."""
    book = journal.Journal(guard.data)
    target = guard.resolve(path)
    if restore_tier(ctx, guard, path, source) == "confirm" and not guard.confirmed:
        return {"ok": False, "held": True, "out": f"استرجاع {target} محتاج تأكيدك"}
    if source and not (book.holds(source) and guard.resolve(source).exists()):
        return {"ok": False, "out": "النسخة القديمة مش موجودة عندي"}
    try:
        if target.exists() or target.is_symlink():
            book.trash(target)                   # nothing is destroyed by an undo
        if source:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(guard.resolve(source)), str(target))
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أرجّع {target}: {exc}"}
    return {"ok": True, "out": f"رجّعت {target}" if source else f"شلت {target}"}


def _delete_preview(ctx, guard, path, recursive=True):
    target = guard.resolve(path)
    if not target.exists():
        return f"مفيش حاجة بالمسار ده: {target}"
    inside = sum(1 for _ in target.rglob("*")) if target.is_dir() else 0
    what = f"الفولدر {target} وفيه {inside} عنصر" if target.is_dir() else f"الملف {target}"
    return f"هشيل {what} لسلة echo (data/trash) — ينفع يرجع لمدة {journal.KEEP_DAYS} يوم"


def delete(ctx, guard, path, recursive=True):
    """Move a file or a folder to echo's trash. Always the confirm tier."""
    target = guard.resolve(path)
    if not target.exists() and not target.is_symlink():
        return {"ok": False, "out": f"مفيش حاجة بالمسار ده: {target}"}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": f"المسح محتاج تأكيدك: {target}"}
    if target.is_dir() and not recursive:
        return {"ok": False, "out": f"ده فولدر: {target}"}
    try:
        if Path(guard.data).resolve().is_relative_to(target.resolve()):
            return {"ok": False, "out": "ده فولدر فيه بيانات echo نفسها — مش همسحه"}
        if target.is_symlink():
            target.unlink()
            return {"ok": True, "out": f"شلت الاختصار {target}"}
        kept = journal.Journal(guard.data).trash(target)
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أمسح {target}: {exc}"}
    return {"ok": True, "out": f"مسحت {target} — في سلة echo وينفع ترجعه",
            "undo": {"cap": "files.restore", "params": {"path": str(target), "source": kept}}}


def copy(ctx, guard, source, destination, overwrite=False):
    """Copy a file or a folder."""
    problem = _refuse(guard, source, destination)
    if problem:
        return {"ok": False, "held": True, "out": problem}
    if _guarded(guard, destination) or (not guard.confirmed and _look(guard, source) == "confirm"):
        return _ask(destination)
    origin, trouble = _place(guard, source)
    if origin is None:
        return {"ok": False, "out": trouble}
    if not origin.exists():
        return {"ok": False, "out": f"مفيش حاجة بالمسار ده: {origin}"}
    target = guard.resolve(destination)
    if target.exists() and not overwrite:
        return {"ok": False, "out": f"في حاجة بالاسم ده: {target}"}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if origin.is_dir():
            shutil.copytree(origin, target, dirs_exist_ok=bool(overwrite))
        else:
            shutil.copy2(origin, target)
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أنسخ: {exc}"}
    return {"ok": True, "out": f"نسخت {origin} إلى {target}"}


def move(ctx, guard, source, destination, overwrite=False):
    """Move or rename a file or a folder."""
    problem = _refuse(guard, source, destination)
    if problem:
        return {"ok": False, "held": True, "out": problem}
    if _guarded(guard, source, destination):
        return _ask(source, destination)
    origin, trouble = _place(guard, source)
    if origin is None:
        return {"ok": False, "out": trouble}
    if not origin.exists():
        return {"ok": False, "out": f"مفيش حاجة بالمسار ده: {origin}"}
    target = guard.resolve(destination)
    if target.exists() and not overwrite:
        return {"ok": False, "out": f"في حاجة بالاسم ده: {target}"}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(origin), str(target))
    except (OSError, shutil.Error) as exc:
        return {"ok": False, "out": f"مقدرتش أنقل: {exc}"}
    return {"ok": True, "out": f"نقلت {origin} إلى {target}"}


def mkdir(ctx, guard, path):
    """Make a folder, and any folder above it that is missing."""
    problem = _refuse(guard, path)
    if problem:
        return {"ok": False, "held": True, "out": problem}
    target = guard.resolve(path)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أعمل الفولدر: {exc}"}
    return {"ok": True, "out": f"عملت الفولدر {target}"}


def find(ctx, guard, path=".", pattern="*", limit=100):
    """Files whose name matches a pattern, under one folder."""
    folder, problem = _place(guard, path or ".")
    if folder is None:
        return {"ok": False, "out": problem}
    if not folder.is_dir():
        return {"ok": False, "out": f"مفيش فولدر بالمسار ده: {folder}"}
    try:
        limit = max(1, min(500, int(limit)))
    except (TypeError, ValueError):
        limit = 100
    found = []
    try:
        for entry in folder.rglob("*"):
            if entry.is_file() and fnmatch.fnmatch(entry.name.lower(), str(pattern).lower()):
                found.append(entry)
                if len(found) >= limit:
                    break
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أدور: {exc}"}
    rows = [f"{item.relative_to(folder)}  {item.stat().st_size if item.exists() else 0}"
            for item in found]
    head = f"{folder} · «{pattern}» · {len(rows)} نتيجة"
    return {"ok": True, "out": head + ("\n" + "\n".join(rows) if rows else ""),
            "count": len(rows)}


def stat(ctx, guard, path):
    """One path: kind, size and when it was last changed."""
    target, problem = _place(guard, path)
    if target is None:
        return {"ok": False, "out": problem}
    if not target.exists():
        return {"ok": False, "out": f"مفيش حاجة بالمسار ده: {target}"}
    try:
        info = target.stat()
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أقرا {target}: {exc}"}
    changed = datetime.datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")
    kind = "فولدر" if target.is_dir() else "ملف"
    size = info.st_size if target.is_file() else 0
    return {"ok": True, "out": f"{target} · {kind} · {size} بايت · آخر تعديل {changed}",
            "size": size, "modified": changed}
