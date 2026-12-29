"""The other three screens: PC check-up, plans and tools."""
from __future__ import annotations

from echo.canvas import fade
from echo.plans import progress


def draw(p, skill, view, body) -> None:
    {"scan": scan, "plans": plans, "tools": tools}[view["tab"]](p, skill, view, body)
    if view["error"] and view["tab"] != "tools":
        p.label(view["error"], body.x, body.y - 3, body.w, 12, 8.5, p.danger, "center")


def _colour(p, level: str) -> str:
    theme = p.ctx.theme
    return {"ok": theme.color("success", "#34D399"), "done": theme.color("success", "#34D399"),
            "warn": theme.color("warning", "#FBBF24"), "doing": theme.color("warning", "#FBBF24"),
            "bad": p.danger, "blocked": p.danger}.get(level, p.muted)


def _empty(p, x, y, w, h, icon, title, hint):
    p.canvas.rrect(x, y, w, h, 14, fade(p.card, 0.95))
    p.canvas.circle(x + w / 2, y + 62, 30, fade(p.accent, 0.16))
    p.icon(icon, x + w / 2, y + 62, 30, p.accent)
    p.label(title, x + 16, y + 106, w - 32, 22, 14.5, p.text_color, "center", True)
    p.paragraph(hint, x + 36, y + 134, w - 72, limit=3)


def _rows(p, skill, x, y, w, h, count, height, paint):
    """A scrolled, clipped list. ``paint(index, top, visible)`` draws one row."""
    skill.panel_max = max(0.0, count * height - h)
    offset = skill.panel_scroll = min(skill.panel_scroll, skill.panel_max)
    p.canvas.clip(x, y, w, h)
    for index in range(count):
        top = y + index * height - offset
        if top + height > y and top < y + h:
            paint(index, top, top >= y - 6 and top + height <= y + h + 6)
    p.canvas.unclip()
    if skill.panel_max:
        thumb = max(18.0, h * h / (count * height))
        p.canvas.rrect(x + w - 3, y + (h - thumb) * offset / skill.panel_max, 3, thumb, 1.5,
                       fade(p.muted, 0.6))


def scan(p, skill, view, body):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    state = skill.scan["state"]
    if state in ("idle", "failed"):
        _empty(p, x, y, w, h, "shield", t["scan_failed" if state == "failed" else "scan_title"],
               t["scan_hint"])
        p.button("scan", x + w / 2 - 90, y + h - 58, 180, 36, t["scan_now"], kind="primary", size=12.5)
        return
    if state == "running":
        p.canvas.rrect(x, y, w, h, 14, fade(p.card, 0.95))
        for dot in range(5):
            lift = max(0.0, 1.0 - abs(((p.ctx.now * 5.0) % 6.0) - dot))
            p.canvas.circle(x + w / 2 - 32 + dot * 16, y + h / 2 - 20 - 7 * lift, 4.5,
                            fade(p.accent, 0.35 + 0.65 * lift))
        p.paragraph(t["scanning"], x + 24, y + h / 2, w - 48, 11.5, p.text_color)
        return
    head, findings = skill.scan["head"], skill.scan["findings"]
    counts = head["counts"]
    tone = _colour(p, "bad" if counts["bad"] else "warn" if counts["warn"] else "ok")
    p.canvas.rrect(x, y, w, 74, 14, fade(p.card, 0.95))
    p.canvas.circle(x + 39, y + 37, 27, fade(tone, 0.16))
    p.canvas.ring(x + 39, y + 37, 27, tone, 3.0)
    p.label(str(head["score"]), x + 14, y + 26, 50, 22, 17, p.text_color, "center", True)
    p.label(head["verdict"], x + 78, y + 14, w - 90, 20, 12.5, p.text_color, "left", True)
    cursor = x + 78
    for level in ("bad", "warn", "unknown", "ok"):
        p.canvas.circle(cursor + 4, y + 50, 4, _colour(p, level))
        p.label(str(counts[level]), cursor + 12, y + 42, 28, 16, 10.5, p.muted)
        cursor += 44

    def row(index, top, visible):
        item = findings[index]
        p.canvas.rrect(x, top, w - 6, 40, 10, fade(p.card, 0.8))
        p.canvas.rrect(x + 8, top + 8, 3, 24, 1.5, _colour(p, item["level"]))
        p.label(item["title"], x + 19, top + 4, w - 34, 16, 11, p.text_color, "left", True)
        p.label(item["detail"], x + 19, top + 21, w - 34, 14, 9.5, p.muted)

    _rows(p, skill, x, y + 80, w, h - 80 - 38, len(findings), 44, row)
    buttons = (("scan_report", t["report"], "primary"), ("scan_ask", t["ask_fix"].format(name=view["name"]) if view["mode"] == "ask" else t["fix"], "soft"),
               ("scan_say", t["read"], "soft"), ("scan", t["rescan"], "soft"))
    each = (w - 18) / 4
    for index, (ident, label, kind) in enumerate(buttons):
        p.button(ident, x + index * (each + 6), y + h - 30, each, 30, label, kind=kind)


def _bar(p, x, y, w, share):
    p.canvas.rrect(x, y, w, 5, 2.5, p.line)
    if share > 0:
        p.canvas.rrect(x, y, max(5.0, w * share), 5, 2.5, p.accent)


def plans(p, skill, view, body):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    found = skill.plans()
    opened = next((item for item in found if item["id"] == skill.plan_id), None)
    if opened:
        _plan(p, skill, view, body, opened)
        return
    if not found:
        _empty(p, x, y, w, h - 40, "check", t["no_plans"], t["no_plans_hint"].format(name=view["name"]))
    else:
        def row(index, top, visible):
            item = found[index]
            share = progress(item)
            ident = f"plan_open:{item['id']}"
            p.canvas.rrect(x, top, w - 6, 44, 11, fade(p.accent, 0.22) if p.hot(ident) else fade(p.card, 0.95))
            p.label(item["title"], x + 14, top + 7, w - 84, 17, 11.5, p.text_color, "left", True)
            p.label(f"{share:.0%}", x + w - 62, top + 7, 44, 17, 10.5, p.muted, "right")
            _bar(p, x + 14, top + 31, w - 34, share)
            if visible:
                p.canvas.hit(ident, x, top, w - 6, 44)

        _rows(p, skill, x, y, w, h - 38, len(found), 49, row)
    p.button("plan_new", x, y + h - 30, w, 30, t["new_plan"].format(name=view["name"]), "plus", "primary")


def _plan(p, skill, view, body, plan):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    p.button("plan_back", x, y, 30, 26, icon="chevron-left")
    p.label(plan["title"], x + 40, y + 5, w - 196, 17, 12.5, p.text_color, "left", True)
    p.button("plan_run", x + w - 140, y, 60, 26, t["run_plan"], kind="soft")
    p.button("plan_export", x + w - 76, y, 76, 26, t["report"], kind="primary")
    _bar(p, x, y + 34, w, progress(plan))
    steps = plan["steps"]

    def row(index, top, visible):
        step = steps[index]
        ident = f"plan_step:{index + 1}"
        tone = _colour(p, step["status"])
        p.canvas.rrect(x, top, w - 6, 36, 10, fade(p.accent, 0.2) if p.hot(ident) else fade(p.card, 0.9))
        p.canvas.ring(x + 19, top + 18, 8, tone, 1.6)
        if step["status"] == "done":
            p.icon("check", x + 19, top + 18, 11, tone)
        elif step["status"] in ("doing", "blocked"):
            p.canvas.circle(x + 19, top + 18, 4, tone)
        detail = step["detail"]
        p.label(step["title"], x + 36, top + (3 if detail else 10), w - 52, 16, 11,
                p.muted if step["status"] == "done" else p.text_color)
        if detail:
            p.label(detail, x + 36, top + 19, w - 52, 14, 9, p.muted)
        if visible:
            p.canvas.hit(ident, x, top, w - 6, 36)

    _rows(p, skill, x, y + 46, w, h - 46, len(steps), 40, row)


def tools(p, skill, view, body):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    mode = view["mode"]
    each = (w - 4) / 3
    p.canvas.rrect(x, y, w, 30, 10, fade(p.card, 0.9))
    for index, name in enumerate(("ask", "auto", "full")):
        kind = ("danger" if name == "full" else "primary") if mode == name else "ghost"
        p.button(f"mode:{name}", x + 2 + index * each, y + 2, each, 26, t[f"mode_{name}"], kind=kind)
    p.label(t[f"hint_{mode}"], x, y + 33, w, 14, 9.5, p.danger if mode == "full" else p.muted, "center")
    tiles = (("scan", "shield", "tool_scan"), ("read_last", "volume", "tool_read"),
             ("stop_all", "close", "tool_stop"), ("reports", "file", "tool_reports"),
             ("scripts_dir", "terminal", "tool_scripts"), ("teach", "sparkle", "tool_teach"))
    wide = (w - 12) / 3
    for index, (ident, icon, key) in enumerate(tiles):
        left, top = x + (index % 3) * (wide + 6), y + 54 + (index // 3) * 62
        p.canvas.rrect(left, top, wide, 56, 12, fade(p.accent, 0.24) if p.hot(ident) else fade(p.card, 0.95))
        p.icon(icon, left + wide / 2, top + 19, 18, p.accent)
        p.label(t[key].format(name=view["name"]), left + 6, top + 33, wide - 12, 17, 10,
                p.text_color, "center", True)
        p.canvas.hit(ident, left, top, wide, 56)
    top = y + 182
    p.label(t["extensions"], x + 2, top, w - 4, 16, 11, p.text_color, "left", True)
    added = skill.added()
    if not added:
        p.label(t["no_ext"].format(name=view["name"]), x + 2, top + 24, w - 4, 16, 10, p.muted)
    else:
        def row(index, at, visible):
            item = added[index]
            p.canvas.rrect(x, at, w - 6, 32, 9, fade(p.card, 0.9))
            p.label(item["name"], x + 12, at + 8, 140, 16, 10.5, p.text_color, "left", True)
            p.label(item["does"], x + 158, at + 9, w - 260, 14, 9.5, p.muted)
            if visible:
                p.button(f"trust:{item['name']}", x + w - 90, at + 5, 78, 22,
                         t["trusted" if item["trusted"] else "trust"],
                         kind="primary" if item["trusted"] else "soft", size=9.5)

        _rows(p, skill, x, top + 22, w, h - 204, len(added), 36, row)
