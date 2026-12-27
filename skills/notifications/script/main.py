"""Notification centre: what Windows and echo itself have to say, plus quick replies."""
from __future__ import annotations

import html
import subprocess
import sys
import time

try:
    from echo.canvas import fade
    from echo.view import Box
    from echo import apps
    from echo.ui import Confirm
except Exception:  # pragma: no cover - only outside echo
    fade = None
    apps = None
    Box = None
    Confirm = None

FILTERS = (("all", "All"), ("unread", "Unread"), ("muted", "Muted apps"))
PER_PAGE = 3

CHAT_HINT = "Reply"


def _clock(stamp) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return ""


def create(ctx):
    return NotificationSkill()


class NotificationSkill:
    def __init__(self) -> None:
        self.reply_to = ""
        self.flash = ""
        self._ctx = None
        self.filter = "all"
        self.page = 0
        self.expanded = ""           # the id of the message shown in full
        self.confirm = Confirm()

    # -- data ------------------------------------------------------------
    def state(self, ctx) -> dict:
        self._ctx = ctx
        centre = ctx.notifications
        items = centre.data["items"]
        unread = sum(not item.get("read", False) for item in items)
        dnd = bool(centre.data["dnd"])
        windows = bool(ctx.settings.get("windows_notifications", True))
        reader = getattr(ctx.notch, "win_reader", None)
        trouble = str(getattr(reader, "error", "") or "") if reader is not None else ""
        return {
            "status": (f"{unread} unread · {len(items)} total" if not trouble
                       else "Windows notifications are not readable: " + trouble[:60]),
            "dnd_label": "DND on" if dnd else "DND off",
            "windows_label": "Windows on" if windows else "Windows off",
            "empty": [] if items else ["No notifications yet"],
            "items": items[:6],
            "unread": unread,
            "total": len(items),
            "trouble": trouble,
        }

    def shown(self, centre) -> tuple:
        """(items on this page, number of pages) under the current filter."""
        items = centre.data["items"]
        if self.filter == "unread":
            items = [item for item in items if not item.get("read", False)]
        pages = max(1, (len(items) + PER_PAGE - 1) // PER_PAGE)
        self.page = max(0, min(self.page, pages - 1))
        return items[self.page * PER_PAGE:(self.page + 1) * PER_PAGE], pages

    @staticmethod
    def muted_apps(centre) -> list:
        return sorted(app for app, on in centre.data["rules"].items() if not on)

    def height(self, ctx, width: float) -> float:
        return 290 if ctx.notifications.data["items"] else 0

    def wheel(self, ctx, direction: int) -> bool:
        _, pages = self.shown(ctx.notifications)
        if pages <= 1 or self.reply_to or self.expanded:
            return False
        self.page = max(0, min(pages - 1, self.page - direction))
        return True

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        centre = ctx.notifications
        ident = ident.removeprefix("notifications.")
        if ident == "dnd":
            centre.set_dnd(not centre.data["dnd"])
            return True
        if ident == "win":
            value = not bool(ctx.settings.get("windows_notifications", True))
            ctx.settings.set("windows_notifications", value)
            ctx.notch.watch_windows_notifications()
            self.flash = "Reading Windows notifications" if value else "Windows notifications off"
            return True
        if ident != "clear":
            self.confirm.reset()
        if ident == "clear":
            if self.confirm.press("clear"):
                centre.clear()
                self.reply_to = self.expanded = ""
            return True
        if ident.startswith("filter:"):
            self.filter, self.page = ident.split(":", 1)[1], 0
            self.expanded = self.reply_to = ""
            return True
        if ident.startswith("page:"):
            self.page += 1 if ident.endswith(":1") else -1
            return True
        if ident == "readall":
            for item in centre.data["items"]:
                item["read"] = True
            centre.save()
            return True
        if ident.startswith("expand:"):
            item_id = ident.split(":", 1)[1]
            self.expanded = "" if self.expanded == item_id else item_id
            self.reply_to = ""
            if self.expanded:
                centre.mark_read(item_id)
            return True
        if ident.startswith("mute:"):
            item = self._find(centre, ident.split(":", 1)[1])
            if item:
                centre.set_rule(str(item.get("app", "")), False)
                self.flash = f"{item.get('app')} is muted"
                self.expanded = ""
            return True
        if ident.startswith("unmute:"):
            muted = self.muted_apps(centre)
            index = int(ident.split(":", 1)[1])
            if 0 <= index < len(muted):
                centre.set_rule(muted[index], True)
            return True
        if ident == "test":
            item = centre.add("echo", "Test notification from your notch",
                              app="echo", icon="circle", actions=["Open", "Dismiss"])
            if item:
                self._send_windows_toast(item)
            return True
        if ident.startswith("read:"):
            centre.mark_read(ident.split(":", 1)[1])
            return True
        if ident.startswith("dismiss:"):
            centre.dismiss(ident.split(":", 1)[1])
            if self.reply_to == ident.split(":", 1)[1]:
                self.reply_to = ""
            return True
        if ident.startswith("install:"):
            item = self._find(centre, ident.split(":", 1)[1])
            updater = getattr(ctx.notch, "updater", None)
            if updater is not None and updater.install():
                self.flash = "Downloading the update"
            else:
                self.flash = "No update ready"
            if item:
                centre.mark_read(item["id"])
            return True
        if ident.startswith("open:"):
            item = self._find(centre, ident.split(":", 1)[1])
            if item and apps is not None:
                ok = apps.focus(item.get("app", ""))
                self.flash = f"{item.get('app')} is in front" if ok else f"{item.get('app')} is not running"
            return True
        if ident.startswith("reply:"):
            item_id = ident.split(":", 1)[1]
            self.reply_to = "" if self.reply_to == item_id else item_id
            self.flash = ""
            return True
        if ident.startswith("quick:"):
            return self._quick_reply(ctx, int(ident.split(":", 1)[1]))
        return False

    @staticmethod
    def _find(centre, item_id):
        for item in centre.data["items"]:
            if item.get("id") == item_id:
                return item
        return None

    def _typed_reply(self, text: str) -> None:
        item = self._find(self._ctx.notifications, self.reply_to) if self._ctx else None
        if item is None or apps is None:
            return
        if apps.send(item.get("app", ""), text):
            self.flash = "Reply is in the box — press Enter"
            self._ctx.notifications.mark_read(item["id"])
        else:
            self.flash = f"{item.get('app')} is not running"

    def _quick_reply(self, ctx, index: int) -> bool:
        item = self._find(ctx.notifications, self.reply_to)
        replies = list(ctx.settings.get("quick_replies", []) or [])
        if item is None or apps is None or index >= len(replies):
            return False
        text = str(replies[index])
        if apps.send(item.get("app", ""), text):
            self.flash = "Reply is in the box — press Enter"
            ctx.notifications.mark_read(item["id"])
        else:
            self.flash = f"{item.get('app')} is not running"
        return True

    # -- drawing ---------------------------------------------------------
    def draw(self, ctx, canvas, box) -> bool:
        if fade is None:
            return False
        theme = ctx.theme
        text = theme.color("text")
        muted = theme.color("muted")
        accent = theme.color("accent")
        card = theme.color("card")
        x, y, w, h = box.x, box.y, box.w, box.h
        data = self.state(ctx)
        items = data["items"]
        hover = getattr(ctx.notch, "hover", "")

        canvas.text("Notifications", x, y, 140, 18, 13, text, "left", True)
        canvas.text(data["status"], x, y + 17, 150, 14, 9, muted)

        buttons = ((w - 196, 74, data["windows_label"], "notifications.win"),
                   (w - 116, 60, data["dnd_label"], "notifications.dnd"),
                   (w - 50, 46, "Clear", "notifications.clear"))
        for offset, width, label, ident in buttons:
            hot = hover == ident
            canvas.rrect(x + offset, y - 1, width, 24, 7,
                         fade(accent if hot else card, 0.85 if hot else 1.0))
            canvas.text(label, x + offset, y - 1, width, 24, 8.5,
                        fade(theme.color("bg") if hot else text, 1.0), "center", True)
            canvas.hit(ident, x + offset, y - 1, width, 24)

        if not items:
            canvas.text("No notifications yet", x, y + 48, w, 20, 11, muted, "center")
            return True

        row_y = y + 30
        target = self._find(ctx.notifications, self.reply_to) if self.reply_to else None
        shown = items if target is None else [target]
        for item in shown[:3]:
            height = 42
            canvas.rrect(x - 4, row_y - 2, w + 8, height, 8, fade(card, 0.55))
            if not item.get("read", False):
                canvas.circle(x + 4, row_y + 12, 3, accent)
            head = f"{item.get('app', '')} · {_clock(item.get('time'))}"
            canvas.text(head, x + 14, row_y + 2, w - 190, 14, 8.5, muted)
            canvas.text(item.get("title", ""), x + 14, row_y + 14, w - 190, 16, 11, text,
                        "left", True)
            body = item.get("body", "")
            if body:
                canvas.text(body[:64], x + 14, row_y + 28, w - 190, 13, 9, muted)
            if "update" in (item.get("actions") or []):
                # An update notification's first button installs it, so the whole
                # round trip is one press instead of a trip to Settings.
                buttons = ((w - 172, 56, "Update", f"notifications.install:{item['id']}"),
                           (w - 112, 52, "Reply", f"notifications.reply:{item['id']}"),
                           (w - 56, 52, "Dismiss", f"notifications.dismiss:{item['id']}"))
            else:
                buttons = ((w - 168, 52, "Open", f"notifications.open:{item['id']}"),
                           (w - 112, 52, "Reply", f"notifications.reply:{item['id']}"),
                           (w - 56, 52, "Dismiss", f"notifications.dismiss:{item['id']}"))
            for offset, width, label, ident in buttons:
                hot = hover == ident
                canvas.rrect(x + offset, row_y + 8, width, 24, 7,
                             fade(accent if hot else theme.color("card_alt"), 0.9 if hot else 1.0))
                canvas.text(label, x + offset, row_y + 8, width, 24, 8.5,
                            fade(theme.color("bg") if hot else text, 1.0), "center")
                canvas.hit(ident, x + offset, row_y + 8, width, 24)
            row_y += height + 4

        if target is not None and Box is not None:
            field_width = max(160.0, w * 0.52)
            ctx.notch.input_widget(canvas, Box(x, row_y - 2, field_width, 28),
                                   "input:notif.reply", "Type a reply, press Enter", 10.5,
                                   on_submit=self._typed_reply)
            replies = list(ctx.settings.get("quick_replies", []) or [])
            cursor = x + field_width + 8
            for index, reply in enumerate(replies[:3]):
                width = 20 + len(str(reply)) * 6
                if cursor + width > x + w:
                    break
                hot = hover == f"notifications.quick:{index}"
                canvas.rrect(cursor, row_y - 2, width, 28, 14,
                             fade(accent if hot else card, 0.9 if hot else 1.0))
                canvas.text(str(reply), cursor, row_y - 2, width, 28, 9,
                            fade(theme.color("bg") if hot else text, 1.0), "center")
                canvas.hit(f"notifications.quick:{index}", cursor, row_y - 2, width, 28)
                cursor += width + 6

        if self.flash:
            canvas.text(self.flash, x, h + y - 12, w, 14, 9, accent)
        return True

    # -- echo's own toast -------------------------------------------------
    @staticmethod
    def _send_windows_toast(item: dict) -> bool:
        if not sys.platform.startswith("win"):
            return False
        title = html.escape(str(item.get("title") or "echo"))
        body = html.escape(str(item.get("body") or ""))
        xml = ("<toast><visual><binding template='ToastGeneric'>"
               f"<text>{title}</text><text>{body}</text></binding></visual></toast>")
        script = (
            "[Windows.UI.Notifications.ToastNotificationManager,"
            "Windows.UI.Notifications,ContentType=WindowsRuntime] > $null;"
            "$xml=[Windows.Data.Xml.Dom.XmlDocument]::new();"
            "$xml.LoadXml('" + xml.replace("'", "''") + "');"
            "$toast=[Windows.UI.Notifications.ToastNotification]::new($xml);"
            "[Windows.UI.Notifications.ToastNotificationManager]"
            "::CreateToastNotifier('echo').Show($toast)"
        )
        try:
            subprocess.Popen(
                [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                 "-NoProfile", "-NonInteractive", "-Command", script],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return True
        except OSError:
            return False
