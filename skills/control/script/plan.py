"""Plans: make one, tick its steps, open it as a page."""
from __future__ import annotations


def _store(guard):
    from echo.plans import Plans
    return Plans(guard.data)


def create(ctx, guard, title, steps, goal=""):
    """Save a new plan from a title and its steps."""
    store = _store(guard)
    try:
        plan = store.create(title, steps, goal)
    except (ValueError, OSError) as exc:
        return {"ok": False, "out": str(exc)}
    return {"ok": True, "out": store.text(plan), "id": plan["id"]}


def list(ctx, guard):
    """Every plan and how far it got."""
    from echo.plans import progress
    plans = _store(guard).all()
    rows = [f"{p['id']} · {progress(p):.0%} · {p['title']}" for p in plans[:20]]
    return {"ok": True, "out": f"{len(plans)} خطة" + "".join("\n" + r for r in rows),
            "count": len(plans)}


def show(ctx, guard, ident=""):
    """One plan with its steps; the newest when no id is given."""
    store = _store(guard)
    plan = store.get(ident)
    if plan is None:
        return {"ok": False, "out": "مفيش خطة"}
    return {"ok": True, "out": store.text(plan), "id": plan["id"]}


def update(ctx, guard, step, status="done", ident=""):
    """Change one step: todo, doing, done or blocked."""
    store = _store(guard)
    plan = store.get(ident)
    try:
        plan = store.update(plan["id"] if plan else "", step, status)
    except (ValueError, TypeError, OSError) as exc:
        return {"ok": False, "out": str(exc)}
    return {"ok": True, "out": store.text(plan)}


def export(ctx, guard, ident="", open_page=True):
    """The plan as a page in data/reports."""
    from echo import report
    store = _store(guard)
    plan = store.get(ident)
    if plan is None:
        return {"ok": False, "out": "مفيش خطة"}
    try:
        path = report.save(guard.data, plan["title"], store.html(plan))
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أحفظ: {exc}"}
    if str(open_page).lower() in ("true", "1", "yes"):
        report.open_file(path)
    return {"ok": True, "out": f"صفحة الخطة: {path}", "path": str(path)}
