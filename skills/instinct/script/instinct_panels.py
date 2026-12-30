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
    if view.get("scripts_open"):
        _scripts(p, skill, view, body)
        return
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    mode = view["mode"]
    if view.get("full_pending"):
        # The level buttons stay out of the way: they would show the level he is
        # leaving as the one he is on, while the sheet asks about the other.
        _full_sheet(p, t, view, x, y, w, h)
        return
    p.label(t["level"], x + 2, y, w - 4, 13, 9, p.muted, "left", True)
    y += 14
    each = (w - 4) / 3
    p.canvas.rrect(x, y, w, 30, 10, fade(p.card, 0.9))
    for index, name in enumerate(("ask", "auto", "full")):
        kind = ("danger" if name == "full" else "primary") if mode == name else "ghost"
        p.button(f"mode:{name}", x + 2 + index * each, y + 2, each, 26, t[f"mode_{name}"], kind=kind)
    y += 32
    if mode == "full":
        p.canvas.rrect(x, y, w, 34, 10, fade(p.danger, 0.16))
        p.paragraph(t["full_warning_short"].format(name=view["name"]), x + 10, y + 5, w - 20,
                    9.5, p.danger, limit=2)
        y += 38
    else:
        p.label(t[f"hint_{mode}"], x, y + 3, w, 14, 9.5, p.muted, "center")
        y += 18
    y = _control_card(p, t, view.get("control") or {}, x, y, w)
    tiles = (("scan", "shield", "tool_scan"), ("read_last", "volume", "tool_read"),
             ("stop_all", "close", "tool_stop"), ("reports", "file", "tool_reports"),
             ("scripts_open", "terminal", "tool_scripts"), ("teach", "sparkle", "tool_teach"))
    wide = (w - 12) / 3
    for index, (ident, icon, key) in enumerate(tiles):
        left, top = x + (index % 3) * (wide + 6), y + 6 + (index // 3) * 62
        # Stopping is the one tile that ends something: it reads as such.
        danger = ident == "stop_all"
        if p.hot(ident):
            fill = fade(p.danger if danger else p.accent, 0.24)
        else:
            fill = fade(p.card, 0.95)
        p.canvas.rrect(left, top, wide, 56, 12, fill)
        p.icon(icon, left + wide / 2, top + 19, 18, p.danger if danger else p.accent)
        p.label(t[key].format(name=view["name"]), left + 6, top + 33, wide - 12, 17, 10,
                p.text_color, "center", True)
        p.canvas.hit(ident, left, top, wide, 56)
    top = y + 134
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

        _rows(p, skill, x, top + 22, w, h - (top + 22 - y), len(added), 36, row)


def _control_card(p, t, control, x, y, w):
    """Where the open turn came from, how much of it ran, its last step, any question.

    Four labelled cells instead of one run-on line: the words were all there
    before, but nothing said which was which.
    """
    source = str(control.get("source") or "")
    turn = bool(source)
    from_word = {"app": t["src_app"], "notch": t["src_notch"]}.get(source, t["src_none"])
    steps = (t["steps_used"].format(used=control.get("steps", 0), budget=control.get("budget", 0))
             if turn else t["dash"])
    last = str(control.get("last") or "")[:24] or t["dash"]
    review = int(control.get("review") or 0)
    cells = ((t["ctl_from"], from_word), (t["ctl_steps"], steps),
             (t["ctl_last"], last), (t["ctl_wait"], str(review) if review else t["dash"]))
    p.canvas.rrect(x, y, w, 30, 10, fade(p.accent if review else p.card, 0.16 if review else 0.9))
    each = (w - 12) / 4
    for index, (label, value) in enumerate(cells):
        left = x + 6 + index * each
        p.label(label, left, y + 2, each - 8, 11, 7.5, p.muted, "left", True)
        p.label(value, left, y + 13, each - 8, 14, 9.5, p.text_color, "left", True)
    return y + 34


def _full_sheet(p, t, view, x, y, w, h):
    """The warning full control needs before it switches on: his word, then it runs."""
    body = w - 36
    ask = p.lines(t["full_ask"].format(name=view["name"]), body, 10, 6)
    keeps = p.lines(t["full_keeps"], body, 9.5, 6)
    sheet = min(h - 4, max(196.0, 48 + len(ask) * 15 + 20 + len(keeps) * 14 + 46))
    p.canvas.rrect(x, y, w, sheet, 12, fade(p.danger, 0.14))
    p.icon("shield", x + 26, y + 30, 20, p.danger)
    p.label(t["mode_full"], x + 44, y + 22, w - 70, 20, 13, p.danger, "left", True)
    cursor = y + 46
    for line in ask:
        p.canvas.text(line, x + 18, cursor, body, 15, 10, p.text_color, "center")
        cursor += 15
    cursor += 8
    p.canvas.rrect(x + 18, cursor, body, 1, 0.5, fade(p.danger, 0.35))
    cursor += 10
    for line in keeps:
        p.canvas.text(line, x + 18, cursor, body, 14, 9.5, p.muted, "center")
        cursor += 14
    wide = (w - 42) / 2
    p.button("full_ack", x + 18, y + sheet - 42, wide, 30, t["full_ack"], kind="danger", size=11)
    p.button("full_cancel", x + 24 + wide, y + sheet - 42, wide, 30, t["full_cancel"],
             kind="soft", size=11)


def _scripts(p, skill, view, body):
    """The saved scripts: what each one does, run it, open it, or move it out of the way."""
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    p.button("scripts_back", x, y, 30, 26, icon="chevron-left")
    p.label(t["scripts_title"], x + 40, y + 5, w - 200, 17, 12.5, p.text_color, "left", True)
    p.button("scripts_new", x + w - 146, y, 62, 26, t["script_new"], "plus", "soft", 9.5)
    p.button("scripts_dir", x + w - 78, y, 78, 26, t["open_folder"], kind="soft", size=9.5)
    p.label(t["scripts_hint"], x + 2, y + 30, w - 4, 13, 8.5, p.muted,
            "right" if p.rtl(t["scripts_hint"]) else "left")
    names = view.get("scripts") or []
    run = view.get("script_run") or {}
    running = str(view.get("script_running") or "")
    strip = 30.0 if (run or running) else 0.0
    top = y + 46
    if not names:
        p.label(t["no_scripts"].format(name=view["name"]), x + 2, top + 6, w - 4, 16, 10, p.muted)
        return

    def row(index, at, visible):
        item = names[index]
        name = str(item.get("name") or "")
        armed = view.get("armed_script") == f"delete:{name}"
        asking = view.get("armed_script") == f"run:{name}"
        p.canvas.rrect(x, at, w - 6, 50, 10, fade(p.card, 0.9))
        p.label(name, x + 10, at + 6, w - 214, 15, 10.5, p.text_color, "left", True)
        does = str(item.get("does") or "") or t["script_none"]
        p.label(does, x + 10, at + 23, w - 214, 14, 9, p.muted,
                "right" if p.rtl(does) else "left")
        if visible:
            p.button(f"script_run:{name}", x + w - 196, at + 12, 58, 26,
                     t["run_ask"] if asking else t["run_it"],
                     kind="danger" if asking else "primary", size=9.5)
            p.button(f"script_open:{name}", x + w - 132, at + 12, 56, 26, t["open_it"],
                     kind="soft", size=9.5)
            p.button(f"script_delete:{name}", x + w - 70, at + 12, 64, 26,
                     t["delete_ask"] if armed else t["delete_it"],
                     kind="danger" if armed else "ghost", size=9.5)

    _rows(p, skill, x, top, w, h - (top - y) - strip, len(names), 56, row)
    if strip:
        cy = y + h - strip + 2
        good = bool(run.get("ok")) or bool(running)
        p.canvas.rrect(x, cy, w, 28, 9, fade(p.accent if good else p.danger, 0.14))
        if running:
            text = t["script_running"].format(op=running)
        else:
            head = t["script_out"].format(op=run.get("name", ""))
            text = f"{head} · {run.get('out', '')}" if run.get("out") else head
        p.label(text, x + 10, cy + 6, w - 20, 16, 9.5, p.text_color,
                "right" if p.rtl(text) else "left")
