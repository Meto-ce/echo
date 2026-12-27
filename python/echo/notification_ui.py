"""Trusted core renderer for the built-in notification skill."""
from __future__ import annotations

from .canvas import app_icon, fade
from .ui import UI, ago, wrap
from .view import Box

ROW = 54.0


def draw_notification_skill(skill, ctx, canvas, box) -> bool:
    """A compact inbox: filters, app marks, a full view and quick replies."""
    ui = UI(ctx, canvas, "notifications")
    x, y, w, h = box.x, box.y, box.w, box.h
    centre = ctx.notifications
    data = skill.state(ctx)
    windows = data["windows_label"] == "Windows on"
    armed = skill.confirm.armed("clear")

    actions = [("notifications.test", "", "bell", "soft"),
               ("notifications.win", "Windows", "monitor", "primary" if windows else "soft"),
               ("notifications.dnd", "DND", "moon",
                "primary" if data["dnd_label"] == "DND on" else "soft")]
    if data["total"]:
        actions.append(("notifications.clear", "Sure?" if armed else "Clear", "trash",
                        "danger" if armed else "soft"))
    status = skill.flash or data["status"]
    top = ui.header(box, "bell", "Inbox", status, actions)

    target = skill._find(centre, skill.reply_to) if skill.reply_to else None
    full = skill._find(centre, skill.expanded) if skill.expanded else None
    if target is not None:
        _row(ui, target, x, top, w)
        _reply(ui, skill, x, top + ROW + 8, w)
        return True
    if full is not None:
        _full(ui, full, x, top, w, max(120.0, y + h - top))
        return True

    end = ui.chips(x, top, [(f"notifications.filter:{key}", label, key == skill.filter)
                            for key, label in (("all", "All"), ("unread", "Unread"),
                                               ("muted", "Muted apps"))], h=20, size=9)
    if data["unread"]:
        ui.button("notifications.readall", end + 4, top, 92, 20, "Mark all read",
                  kind="ghost", size=9)
    row_y = top + 26

    if skill.filter == "muted":
        muted = skill.muted_apps(centre)
        if not muted:
            ui.empty(x, row_y, w, max(80.0, y + h - row_y), "mute", "No apps are muted",
                     "Open a message and press Mute to silence its app")
        for index, app in enumerate(muted[:5]):
            ui.card(x, row_y, w, 30)
            app_icon(canvas, app, x + 18, row_y + 15, 20)
            ui.label(app, x + 36, row_y + 7, w - 130, 16, 11)
            ui.button(f"notifications.unmute:{index}", x + w - 74, row_y + 4, 68, 22, "Unmute",
                      size=9.5)
            row_y += 36
        return True

    items, pages = skill.shown(centre)
    ui.pager(x + w, top, skill.page, pages)
    if not items:
        ui.empty(x, row_y, w, max(80.0, y + h - row_y), "check", "You're all caught up",
                 "New notifications will appear here")
        return True
    for item in items:
        _row(ui, item, x, row_y, w)
        row_y += ROW + 6
    return True


def _row(ui, item, x, y, w) -> None:
    canvas = ui.canvas
    row_id = str(item.get("id", ""))
    ui.card(x, y, w, ROW, f"notifications.expand:{row_id}", radius=11)
    app_icon(canvas, item.get("app", ""), x + 24, y + ROW / 2, 28)
    if not item.get("read", False):
        canvas.circle(x + 37, y + 14, 4.5, ui.card_color)
        canvas.circle(x + 37, y + 14, 3.2, ui.accent)
    text_x, room = x + 46, w - 46 - 170
    ui.label(f"{item.get('app') or 'Windows'} \u00b7 {ago(item.get('time'))}", text_x, y + 4,
             room, 13, 8.5, ui.muted)
    ui.label(item.get("title", ""), text_x, y + 18, room, 16, 10.8, ui.text_color, "left", True)
    ui.label(item.get("body", ""), text_x, y + 35, room, 14, 9, ui.muted)

    first = (("notifications.install", "Update", "download")
             if "update" in (item.get("actions") or [])
             else ("notifications.open", "Open", "external"))
    buttons = ((first[0], "", first[2]), ("notifications.reply", "", "send"),
               ("notifications.dismiss", "", "close"))
    for index, (ident, label, icon) in enumerate(buttons):
        ui.button(f"{ident}:{row_id}", x + w - 100 + index * 32, y + 14, 28, 26, label, icon)


def _full(ui, item, x, y, w, h) -> None:
    """One message with all of its words."""
    row_id = str(item.get("id", ""))
    ui.card(x, y, w, h, radius=12)
    app_icon(ui.canvas, item.get("app", ""), x + 24, y + 24, 28)
    ui.label(f"{item.get('app') or 'Windows'} \u00b7 {ago(item.get('time'))}", x + 46, y + 9,
             w - 100, 13, 9, ui.muted)
    ui.label(item.get("title", ""), x + 46, y + 25, w - 100, 17, 12, ui.text_color, "left", True)
    ui.button(f"notifications.expand:{row_id}", x + w - 34, y + 10, 24, 24, icon="close",
              kind="ghost")
    lines = wrap(item.get("body", ""), w - 28, 11, limit=max(1, int((h - 88) // 16)))
    for index, line in enumerate(lines):
        ui.canvas.text(line, x + 14, y + 50 + index * 16, w - 28, 16, 11, ui.text_color)
    left = x + 14
    for ident, label, icon in (("open", "Open app", "external"), ("reply", "Reply", "send"),
                               ("mute", "Mute app", "mute"), ("dismiss", "Dismiss", "trash")):
        width = 44 + len(label) * 6.0
        ui.button(f"notifications.{ident}:{row_id}", left, y + h - 34, width, 26, label, icon,
                  size=9.5)
        left += width + 6


def _reply(ui, skill, x, y, w) -> None:
    ctx = ui.ctx
    ctx.notch.input_widget(ui.canvas, Box(x, y, w - 62, 32), "input:notif.reply",
                           "Type a reply, press Enter", 11, on_submit=skill._typed_reply)
    ui.button(f"notifications.reply:{skill.reply_to}", x + w - 56, y, 56, 32, "Cancel", size=9.5)
    cursor = x
    for index, reply in enumerate(list(ctx.settings.get("quick_replies", []) or [])[:4]):
        width = min(130.0, 24 + len(str(reply)) * 6.0)
        if cursor + width > x + w:
            break
        ui.button(f"notifications.quick:{index}", cursor, y + 40, width, 26, str(reply),
                  radius=13, size=9.5)
        cursor += width + 6
