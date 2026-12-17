"""
Notifications: one place that remembers them, whoever sent them.

Senders (echo itself, skills, the Windows listener, `/notify`) call `post`.
The notch listens on the bus for the live "something just arrived" event and
the Notifications tab reads the stored history.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from core.bus import NOTIFY, Bus

LIMIT = 100
BURST_WINDOW = 3.0          # identical repeats inside this many seconds are one notification


def _hour(value) -> int | None:
    """23, "23", "23:30" -> 23; anything else -> None."""
    try:
        hour = int(str(value).strip().split(":")[0])
    except (TypeError, ValueError):
        return None
    return hour if 0 <= hour <= 23 else None


class NotificationCenter:
    def __init__(self, bus: Bus, path: Path) -> None:
        self.bus = bus
        self.path = Path(path)
        self._lock = threading.Lock()
        self.items: list[dict] = self._load()
        self._next = max([i.get("id", 0) for i in self.items] + [0]) + 1
        self.rules: dict = {}                  # see configure()
        self._clock = time.time

    def configure(self, settings: dict) -> None:
        """Read the person's notification rules from settings["notifications"].

            muted_apps   names whose notifications are kept in the list but never shown in the notch
            dnd          do not disturb: keep everything, show nothing, no pop-ups
            dnd_from/to  hours (0-23) when do-not-disturb switches itself on, e.g. 23 and 7
            show_body    False hides the message text (privacy on a shared screen)
        """
        cfg = (settings or {}).get("notifications", {}) or {}
        self.rules = {
            "muted": {str(a).strip().lower() for a in (cfg.get("muted_apps") or []) if str(a).strip()},
            "dnd": bool(cfg.get("dnd", False)),
            "from": _hour(cfg.get("dnd_from")), "to": _hour(cfg.get("dnd_to")),
            "schedule": bool(cfg.get("dnd_schedule", isinstance(cfg.get("dnd_from"), int))),
            "show_body": bool(cfg.get("show_body", True)),
        }

    def quiet_now(self) -> bool:
        rules = self.rules or {}
        if rules.get("dnd"):
            return True
        start, end = rules.get("from"), rules.get("to")
        if rules.get("schedule") and isinstance(start, int) and isinstance(end, int) and start != end:
            hour = time.localtime(self._clock()).tm_hour
            return hour >= start or hour < end if start > end else start <= hour < end
        return False

    def _silenced(self, app: str) -> bool:
        return app.strip().lower() in (self.rules or {}).get("muted", set()) or self.quiet_now()

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [i for i in data if isinstance(i, dict)][-LIMIT:]
        except Exception:
            return []

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def post(self, app: str, title: str, body: str = "", level: str = "info", silent: bool = False) -> dict:
        """Store a notification and announce it. Identical repeats within 3 s are dropped."""
        app, title, body = (app or "echo").strip(), (title or "").strip(), (body or "").strip()
        if not (title or body):
            return {}
        if level == "info" and self._silenced(app):
            silent = True                                  # kept and counted as unread, just not announced
        if not (self.rules or {}).get("show_body", True):
            body = ""
        with self._lock:
            now = self._clock()
            for old in reversed(self.items[-5:]):
                if old["app"] == app and old["title"] == title and old["body"] == body and now - old["time"] < BURST_WINDOW:
                    return old
            item = {"id": self._next, "app": app, "title": title, "body": body,
                    "level": level, "time": now, "read": False}
            self._next += 1
            self.items.append(item)
            del self.items[:-LIMIT]
            self._save()
        if not silent:
            self.bus.emit(NOTIFY, **item)
        return item

    def unread(self) -> int:
        return sum(1 for i in self.items if not i.get("read"))

    def mark_read(self, item_id: int | None = None) -> None:
        with self._lock:
            for item in self.items:
                if item_id is None or item.get("id") == item_id:
                    item["read"] = True
            self._save()

    def apps(self) -> list[tuple[str, int]]:
        """(app, unread count), busiest first: what the panel's filter chips show."""
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item["app"]] = counts.get(item["app"], 0) + (0 if item.get("read") else 1)
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))

    def mute_app(self, app: str, muted: bool = True) -> None:
        rules = self.rules.setdefault("muted", set())
        (rules.add if muted else rules.discard)(app.strip().lower())

    def dismiss(self, item_id: int) -> None:
        with self._lock:
            self.items = [i for i in self.items if i.get("id") != item_id]
            self._save()

    def clear(self) -> None:
        with self._lock:
            self.items = []
            self._save()

    def recent(self, count: int = 50) -> list[dict]:
        return list(reversed(self.items[-count:]))
