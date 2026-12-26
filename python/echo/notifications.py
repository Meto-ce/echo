"""Persistent notification centre state and per-app rules."""
from __future__ import annotations

import json
import time
from pathlib import Path


class NotificationCentre:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "notifications.json"
        self.data = {
            "dnd": False,
            "rules": {},
            "items": [],
        }
        self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(stored, dict):
            return
        if isinstance(stored.get("dnd"), bool):
            self.data["dnd"] = stored["dnd"]
        if isinstance(stored.get("rules"), dict):
            self.data["rules"] = stored["rules"]
        if isinstance(stored.get("items"), list):
            self.data["items"] = [
                item for item in stored["items"]
                if isinstance(item, dict) and isinstance(item.get("id"), str)
                # 1.7 stored an empty entry on every tab switch; drop that noise.
                and not (item.get("title") == "echo" and not item.get("body"))
            ][:100]

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            pass          # a locked file must never take the notch down

    def set_dnd(self, enabled: bool) -> bool:
        self.data["dnd"] = bool(enabled)
        self.save()
        return self.data["dnd"]

    def set_rule(self, app: str, enabled: bool) -> None:
        app = app.strip()
        if app:
            self.data["rules"][app] = bool(enabled)
            self.save()

    def allowed(self, app: str) -> bool:
        if self.data["dnd"]:
            return False
        if app in self.data["rules"]:
            return bool(self.data["rules"][app])
        return True

    def add(self, title: str, body: str = "", app: str = "echo",
            icon: str = "circle", actions=None, ignore_dnd: bool = False,
            timestamp=None) -> dict | None:
        # DND suppresses visual interruptions, not the notification history.
        # Per-app rules still apply while DND is enabled.
        app_allowed = bool(self.data["rules"].get(app, True))
        if not app_allowed or (self.data["dnd"] and not ignore_dnd):
            return None
        item = {
            "id": str(time.time_ns()),
            "title": str(title or app),
            "body": str(body),
            "app": str(app),
            "icon": str(icon),
            "actions": list(actions or []),
            "read": False,
            "time": int(timestamp) if isinstance(timestamp, (int, float)) and timestamp > 0
                    else int(time.time()),
        }
        self.data["items"].insert(0, item)
        self.data["items"] = self.data["items"][:100]
        self.save()
        return item

    def mark_read(self, item_id: str) -> None:
        for item in self.data["items"]:
            if item.get("id") == item_id:
                item["read"] = True
                break
        self.save()

    def dismiss(self, item_id: str) -> None:
        self.data["items"] = [
            item for item in self.data["items"] if item.get("id") != item_id
        ]
        self.save()

    def clear(self) -> None:
        self.data["items"] = []
        self.save()
