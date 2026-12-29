"""The mouse: where it is, moving it, clicking, scrolling, dragging.

Everything goes through ``echo.desktop``: physical pixels on the whole virtual
desktop, so a monitor to the left has negative x. With the «human» pace the
pointer glides, and if you move the mouse while it does, echo stops instead of
pulling it back.

A click and a drag are the confirm tier: they land wherever the pointer is, in
whatever program is in front, and nothing on this machine can tell in advance
what is under them. Moving the pointer and scrolling are not.
"""
from __future__ import annotations

from echo import desktop

NO_MOUSE = "الماوس مش متاح على النظام ده"
TAKEN = "وقفت: إنت بتحرك الماوس"
STOPPED = "⛔ وقفت"
GLIDE_STEPS = 18
GLIDE_PAUSE = 0.012


def _number(value, fallback=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _human(ctx) -> bool:
    settings = getattr(getattr(ctx, "notch", None), "settings", None)
    return settings is not None and settings.get("input_pace", "human") == "human"


def _off_screen(x, y):
    screens = " · ".join(f"{m['width']}×{m['height']} من ({m['left']}, {m['top']})"
                         for m in desktop.current.monitors())
    return {"ok": False, "out": f"({x}, {y}) برة كل الشاشات. الشاشات: {screens}"}


def _go(ctx, guard, x, y) -> str:
    """Put the pointer on a pixel; the reason when it could not."""
    desk = desktop.current
    start = desk.position()
    if start is None or not _human(ctx) or start == (x, y):
        return "" if desk.set_position(x, y) else f"مقدرتش أحرك الماوس لـ {x}, {y}"
    last = start
    for step in range(1, GLIDE_STEPS + 1):
        if guard.stopped():
            return STOPPED
        now = desk.position()
        if now is not None and (abs(now[0] - last[0]) > 4 or abs(now[1] - last[1]) > 4):
            return TAKEN
        t = step / GLIDE_STEPS
        ease = t * t * (3 - 2 * t)
        last = (round(start[0] + (x - start[0]) * ease), round(start[1] + (y - start[1]) * ease))
        if not desk.set_position(*last):
            return f"مقدرتش أحرك الماوس لـ {x}, {y}"
        desk.sleep(GLIDE_PAUSE)
    return ""


def position(ctx, guard):
    """Where the pointer is, in screen pixels."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_MOUSE}
    point = desktop.current.position()
    if point is None:
        return {"ok": False, "out": "مقدرتش أعرف مكان الماوس"}
    return {"ok": True, "out": f"{point[0]}, {point[1]}", "x": point[0], "y": point[1]}


def move(ctx, guard, x, y):
    """Put the pointer on a pixel."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_MOUSE}
    left, top = _number(x), _number(y)
    if left is None or top is None:
        return {"ok": False, "out": "محتاج إحداثيات رقمية: x و y"}
    if not desktop.current.on_screen(left, top):
        return _off_screen(left, top)
    problem = _go(ctx, guard, left, top)
    return {"ok": False, "out": problem} if problem else {"ok": True, "out": f"الماوس عند {left}, {top}"}


def _move_undo(ctx, guard, x, y):
    point = desktop.current.position() if desktop.current.available else None
    return {"cap": "mouse.move", "params": {"x": point[0], "y": point[1]}} if point else None


def nudge(ctx, guard, dx, dy):
    """Move the pointer by a distance from where it is."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_MOUSE}
    right, down = _number(dx), _number(dy)
    point = desktop.current.position()
    if right is None or down is None or point is None:
        return {"ok": False, "out": "محتاج مسافة رقمية: dx و dy"}
    return move(ctx, guard, point[0] + right, point[1] + down)


def _nudge_undo(ctx, guard, dx, dy):
    return _move_undo(ctx, guard, 0, 0)


def click(ctx, guard, x=None, y=None, button="left", double=False):
    """One click, optionally after moving the pointer first."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_MOUSE}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "الكليك محتاج تأكيدك"}
    left, top = _number(x), _number(y)
    if (x is not None and left is None) or (y is not None and top is None):
        return {"ok": False, "out": "الإحداثيات لازم تكون أرقام"}
    if (left is None) != (top is None):
        return {"ok": False, "out": "ابعت x و y مع بعض، أو ولا واحد"}
    if left is not None:
        if not desktop.current.on_screen(left, top):
            return _off_screen(left, top)
        problem = _go(ctx, guard, left, top)
        if problem:
            return {"ok": False, "out": problem}
    if guard.stopped():
        return {"ok": False, "out": STOPPED}
    name = "right" if str(button).lower().startswith("r") else "left"
    for _ in range(2 if str(double).lower() in ("true", "1", "yes") else 1):
        desktop.current.button(name, True)
        desktop.current.button(name, False)
    where = f"{left}, {top}" if left is not None else "مكان الماوس"
    kind = "دبل كليك" if str(double).lower() in ("true", "1", "yes") else "كليك"
    return {"ok": True, "out": f"{kind} {name} على {where}"}


def scroll(ctx, guard, amount):
    """Scroll the wheel: positive is up, one notch is one."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_MOUSE}
    steps = _number(amount)
    if steps is None:
        return {"ok": False, "out": "محتاج عدد للتمرير"}
    desktop.current.wheel(steps)
    return {"ok": True, "out": f"مررت {steps} خطوة"}


def _scroll_undo(ctx, guard, amount):
    steps = _number(amount)
    return {"cap": "mouse.scroll", "params": {"amount": -steps}} if steps else None


def drag(ctx, guard, x1, y1, x2, y2):
    """Press at one point, move, release at another."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_MOUSE}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "السحب محتاج تأكيدك"}
    points = [_number(value) for value in (x1, y1, x2, y2)]
    if any(value is None for value in points):
        return {"ok": False, "out": "السحب محتاج أربع إحداثيات رقمية"}
    for x, y in (points[:2], points[2:]):
        if not desktop.current.on_screen(x, y):
            return _off_screen(x, y)
    desk = desktop.current
    problem = _go(ctx, guard, points[0], points[1])
    if problem:
        return {"ok": False, "out": problem}
    desk.button("left", True)
    try:
        # A few intermediate moves: many programs ignore a press that teleports.
        for step in range(1, 9):
            if guard.stopped():
                return {"ok": False, "out": STOPPED}
            desk.set_position(points[0] + (points[2] - points[0]) * step // 8,
                              points[1] + (points[3] - points[1]) * step // 8)
            desk.sleep(0.015)
    finally:
        desk.button("left", False)                  # never leave the button down
    return {"ok": True, "out": f"سحبت من {points[0]}, {points[1]} إلى {points[2]}, {points[3]}"}
