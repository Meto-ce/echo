"""What ran, how to take it back, how to run it again, and how to stop it."""
from __future__ import annotations

from echo import journal


def _control(ctx):
    skill = getattr(getattr(ctx, "notch", None), "by_id", {}).get("control")
    return getattr(skill, "instance", None)


def list(ctx, guard, count=10):
    """The last things that ran, newest first, and which can be undone."""
    rows = journal.Journal(guard.data).recent(count)
    lines = [f"{row['id']} · {'✓' if row.get('ok') else '⚠'} {row.get('cap')} · {row.get('via')}"
             + (" · ينفع تتراجع" if row.get("inverse") and not row.get("undone") else "")
             for row in rows]
    return {"ok": True, "out": "\n".join(lines) or "لسه مفيش حاجة اتنفذت", "count": len(rows)}


def preview(ctx, guard, target, input=None):
    """What a capability would do with these values, without doing it."""
    control = _control(ctx)
    if control is None:
        return {"ok": False, "out": "مهارة control مش متاحة"}
    return control.preview(str(target), dict(input or {}), guard=guard)


def _named(row, params) -> str:
    return f"{row['cap']} " + " · ".join(f"{k}={v}" for k, v in params.items())


def _undo_preview(ctx, guard, ident=""):
    row = journal.Journal(guard.data).undoable(ident)
    if row is None:
        return "مفيش خطوة ينفع أتراجع عنها"
    return f"تراجع عن: {_named(row, row['params'])}"


def _repeat_preview(ctx, guard, ident=""):
    row = journal.Journal(guard.data).repeatable(ident)
    return f"إعادة: {_named(row, row['params'])}" if row else "مفيش خطوة ينفع أعيدها"


def undo_tier(ctx, guard, ident=""):
    control = _control(ctx)
    row = journal.Journal(guard.data).undoable(ident) if guard is not None else None
    if control is None or row is None:
        return "control"
    inverse = row["inverse"]
    return control.tier(inverse["cap"], inverse["params"], guard=guard)


def undo(ctx, guard, ident=""):
    """Take back the newest step that can be taken back, or the one named."""
    control = _control(ctx)
    book = journal.Journal(guard.data)
    row = book.undoable(ident)
    if control is None or row is None:
        return {"ok": False, "out": "مفيش خطوة ينفع أتراجع عنها"}
    inverse = row["inverse"]
    if control.tier(inverse["cap"], inverse["params"], guard=guard) == "confirm" \
            and not guard.confirmed:
        return {"ok": False, "held": True, "out": f"التراجع عن {row['cap']} محتاج تأكيدك"}
    result = control.call(inverse["cap"], inverse["params"], guard=guard, via="undo")
    if result.get("ok"):
        book.mark_undone(row["id"])
    return {"ok": bool(result.get("ok")),
            "out": f"تراجعت عن {row['cap']}: {result.get('out', '')}"}


def repeat_tier(ctx, guard, ident=""):
    control = _control(ctx)
    row = journal.Journal(guard.data).repeatable(ident) if guard is not None else None
    if control is None or row is None:
        return "control"
    return control.tier(row["cap"], row["params"], guard=guard)


def repeat(ctx, guard, ident=""):
    """Run the last step again, through the same checks as the first time."""
    control = _control(ctx)
    row = journal.Journal(guard.data).repeatable(ident)
    if control is None or row is None:
        return {"ok": False, "out": "مفيش خطوة ينفع أعيدها"}
    return control.call(row["cap"], row["params"], guard=guard, via="repeat")


def stop(ctx, guard):
    """Stop everything running now: steps, plans and the voice."""
    notch = getattr(ctx, "notch", None)
    if notch is None or not hasattr(notch, "stop_all"):
        return {"ok": False, "out": "مفيش حاجة أوقفها"}
    notch.stop_all()
    return {"ok": True, "out": "⛔ وقفت كل حاجة"}
