"""New abilities: written once, kept apart, run in their own process."""
from __future__ import annotations


def _store(guard):
    from echo.extensions import Extensions
    return Extensions(guard.data)


def create(ctx, guard, name, does, code):
    """Save a new ability. Saving never runs it."""
    try:
        _store(guard).create(name, does, code)
    except (ValueError, SyntaxError, OSError) as exc:
        return {"ok": False, "out": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "out": f"حفظت الإضافة {name} — شغلها بـ ext.run"}


def list(ctx, guard):
    """Every added ability."""
    rows = _store(guard).all()
    return {"ok": True, "out": f"{len(rows)} إضافة" + "".join(
        f"\n{r['name']}{' (موثوقة)' if r['trusted'] else ''}: {r['does']}" for r in rows),
        "count": len(rows)}


def show(ctx, guard, name):
    """The code of one ability."""
    code = _store(guard).code(name)
    return {"ok": code is not None, "out": code if code is not None else "مفيش إضافة بالاسم ده"}


def run(ctx, guard, name, input=None, timeout=120):
    """Run an ability with a dict of inputs."""
    store = _store(guard)
    if not guard.confirmed and not store.trusted(name):
        return {"ok": False, "held": True, "out": "تشغيل إضافة محتاج تأكيدك"}
    return store.run(name, input if isinstance(input, dict) else {"value": input}, guard, timeout)


def run_tier(ctx, guard, name, input=None, timeout=120):
    return "control" if guard is not None and _store(guard).trusted(name) else "confirm"


def remove(ctx, guard, name):
    """Delete an ability."""
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "مسح إضافة محتاج تأكيدك"}
    gone = _store(guard).remove(name)
    return {"ok": gone, "out": "اتمسحت" if gone else "مفيش إضافة بالاسم ده"}
