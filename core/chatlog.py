"""The conversation with echo, kept in memory and on disk so it survives a restart."""
from __future__ import annotations

import json
import time
from core import paths
from pathlib import Path
from typing import Callable


class ChatLog:
    def __init__(self, root, limit: int = 400) -> None:
        self.root = Path(root)
        self.limit = max(20, int(limit))
        self.messages: list[dict] = []
        self._subs: list[Callable[[dict], None]] = []
        self.load()

    @property
    def path(self) -> Path:
        return paths.user("data", self.root) / "chat.json"

    def load(self) -> None:
        self.messages = []
        if not self.path.exists():
            return
        try:
            with self.path.open(encoding="utf-8") as handle:
                stored = json.load(handle)
            if isinstance(stored, list):
                self.messages = [m for m in stored if isinstance(m, dict)][-self.limit:]
        except Exception as error:
            print(f"[chat] {error}")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(self.messages[-self.limit:], handle, ensure_ascii=False, indent=1)

    def subscribe(self, handler: Callable[[dict], None]) -> None:
        self._subs.append(handler)

    def add(self, role: str, text: str, **extra) -> dict:
        """role: user | echo. Extra fields (source, prompt, actions, rated...) ride along."""
        entry = {"role": role, "text": str(text), "ts": time.time()}
        entry.update({k: v for k, v in extra.items() if v is not None})
        self.messages.append(entry)
        del self.messages[: max(0, len(self.messages) - self.limit)]
        self.save()
        for handler in list(self._subs):
            try:
                handler(entry)
            except Exception as error:
                print(f"[chat] listener: {error}")
        return entry

    def update(self, entry: dict, **changes) -> None:
        """Change a message that is already in the log (a rating, a resolved approval)."""
        entry.update(changes)
        for key in [k for k, v in changes.items() if v is None]:
            entry.pop(key, None)
        self.save()
        for handler in list(self._subs):
            try:
                handler(entry)
            except Exception as error:
                print(f"[chat] listener: {error}")

    def clear(self) -> None:
        self.messages = []
        self.save()
