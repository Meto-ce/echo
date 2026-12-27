"""Trusted core renderer for the built-in notification skill."""
from __future__ import annotations

import time

from .canvas import app_icon, fade, icon as draw_icon
from .view import Box


def _clock(stamp) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return ""


def draw_notification_skill(skill, ctx, canvas, box) -> bool:
    """Draw a compact notification inbox with app marks and clear hit regions."""
    theme = ctx.theme
    text = theme.color("text")
    muted = theme.color("muted")
    accent = theme.color("accent")
    card = theme.color("card")
    alt = theme.color("card_alt")
    x, y, w, h = box.x, box.y, box.w, box.h
    data = skill.state(ctx)
    items = data.get("items", [])
    hover = getattr(ctx.notch, "hover", "")

    canvas.text("Notifications", x, y, 180, 20, 14, text, "left", True)
    canvas.text(data.get("status", ""), x, y + 20, 220, 14, 9, muted)

    controls = (
        (w - 250, 44, "Test", "notifications.test", "bell"),
        (w - 202, 76, data.get("windows_label", "Windows"), "notifications.win", "monitor"),
        (w - 122, 60, data.get("dnd_label", "DND"), "notifications.dnd", "moon"),
        (w - 58, 54, "Clear", "notifications.clear", "trash"),
    )
    for offset, width, label, ident, glyph in controls:
        hot = hover == ident
        canvas.rrect(x + offset, y, width, 25, 8, fade(accent if hot else alt, 0.95))
        if width <= 54:
            draw_icon(canvas, glyph, x + offset + width / 2, y + 12.5, 13,
                      fade(theme.color("on_accent") if hot else text))
        else:
            canvas.text(label, x + offset + 3, y, width - 6, 25, 8.2,
                        fade(theme.color("on_accent") if hot else text), "center", True)
        canvas.hit(ident, x + offset, y, width, 25)

    if not items:
        canvas.rrect(x, y + 54, w, 86, 12, fade(card, 0.72))
        app_icon(canvas, "Windows", x + w / 2, y + 82, 28, alpha=0.8)
        canvas.text("You're all caught up", x, y + 104, w, 18, 11, text, "center", True)
        canvas.text("New notifications will appear here", x, y + 122, w, 16,
                    9, muted, "center")
        return True

    row_y = y + 34
    target = skill._find(ctx.notifications, skill.reply_to) if skill.reply_to else None
    shown = [target] if target is not None else items[:5]
    for item in shown:
        row_h = 62 if target is None else 66
        row_id = str(item.get("id", ""))
        canvas.rrect(x, row_y, w, row_h, 10, fade(card, 0.82))
        if not item.get("read", False):
            canvas.circle(x + 10, row_y + 17, 3, accent)
        app_icon(canvas, item.get("app", ""), x + 29, row_y + 23, 28)
        canvas.text(str(item.get("app") or "Windows")[:24], x + 51, row_y + 7,
                    w - 190, 12, 8.2, muted)
        canvas.text(_clock(item.get("time")), x + w - 54, row_y + 7, 43, 12,
                    8, muted, "right")
        title = " ".join(str(item.get("title") or "").split())
        body = " ".join(str(item.get("body") or "").split())
        canvas.text(title[:72], x + 51, row_y + 19, w - 190, 16, 10.3,
                    text, "left", True)
        if body:
            canvas.text(body[:92], x + 51, row_y + 36, w - 190, 14, 8.5, muted)

        action_y = row_y + 18
        if "update" in (item.get("actions") or []):
            action_specs = (
                (w - 164, 48, "Update", f"notifications.install:{row_id}"),
                (w - 111, 48, "Open", f"notifications.open:{row_id}"),
                (w - 58, 48, "×", f"notifications.dismiss:{row_id}"),
            )
        else:
            action_specs = (
                (w - 164, 48, "Open", f"notifications.open:{row_id}"),
                (w - 111, 48, "Reply", f"notifications.reply:{row_id}"),
                (w - 58, 48, "×", f"notifications.dismiss:{row_id}"),
            )
        for offset, width, label, ident in action_specs:
            hot = hover == ident
            canvas.rrect(x + offset, action_y, width, 25, 8,
                         fade(accent if hot else alt, 0.95))
            canvas.text(label, x + offset, action_y, width, 25, 8.2,
                        fade(theme.color("on_accent") if hot else text), "center", True)
            canvas.hit(ident, x + offset, action_y, width, 25)
        row_y += row_h + 6

    if target is not None:
        field_width = max(160.0, w * 0.48)
        ctx.notch.input_widget(canvas, Box(x, row_y, field_width, 29),
                               "input:notif.reply", "Type a reply, press Enter", 10.5,
                               on_submit=skill._typed_reply)
        replies = list(ctx.settings.get("quick_replies", []) or [])
        cursor = x + field_width + 8
        for index, reply in enumerate(replies[:3]):
            width = min(92.0, 18 + len(str(reply)) * 5.4)
            if cursor + width > x + w:
                break
            ident = f"notifications.quick:{index}"
            hot = hover == ident
            canvas.rrect(cursor, row_y, width, 29, 14, fade(accent if hot else alt, 0.95))
            canvas.text(str(reply), cursor + 3, row_y, width - 6, 29, 8.5,
                        fade(theme.color("on_accent") if hot else text), "center")
            canvas.hit(ident, cursor, row_y, width, 29)
            cursor += width + 5

    if skill.flash:
        canvas.text(skill.flash, x, y + h - 20, w, 16, 9, accent, "center")
    return True
