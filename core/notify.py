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


class NotificationCenter:
    def __init__(self, bus: Bus, path: Path) -> None:
        self.bus = bus
        self.path = Path(path)
        self._lock = threading.Lock()
        self.items: list[dict] = self._load()
        self._next = max([i.get("id", 0) for i in self.items] + [0]) + 1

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
        with self._lock:
            now = time.time()
            for old in reversed(self.items[-5:]):
                if old["app"] == app and old["title"] == title and old["body"] == body and now - old["time"] < 3:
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

    def mark_read(self) -> None:
        with self._lock:
            for item in self.items:
                item["read"] = True
            self._save()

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
