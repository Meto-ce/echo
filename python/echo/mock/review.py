"""What mock was not sure about: kept in front of him instead of guessed.

One item at a time, on purpose. A queue of guesses he has to work through is a
chore; a single question in the thread - "قصدك كذا؟" - is a sentence he can
answer with «صح» or «غلط», and either answer teaches the engine something it
keeps.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

YES = frozenset({"صح", "ايوه", "أيوه", "ايوة", "مظبوط", "بالظبط", "اه", "أه", "تمام",
                 "اكيد", "أكيد", "yes", "yep", "yeah", "correct", "sure"})
NO = frozenset({"غلط", "لأ", "لا", "مش", "مشقصدي", "no", "nope", "wrong", "بلاش"})
EXPIRE = 300.0            # a question he walked away from is not a question any more
KEEP = 20

WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def _key(text: str) -> str:
    return " ".join(WORD.findall(str(text or "").lower()))[:200]


def _answer(text: str) -> str:
    """«صح», «غلط», or "" when this sentence is not an answer to the question."""
    said = _key(text).split()
    if not said or len(said) > 3:
        return ""
    for word in said:
        if word in YES:
            return "yes"
        if word in NO:
            return "no"
    return ""


class Review:
    """The one question mock is waiting on, and the ones it asked before."""

    def __init__(self, folder) -> None:
        self.folder = Path(folder)
        self.items: list[dict] = []
        self.load()

    @property
    def path(self) -> Path:
        return self.folder / "review.json"

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        self.items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def save(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.items[-KEEP:], ensure_ascii=False, indent=1),
                                 encoding="utf-8")
        except OSError:
            pass

    # -- asking ------------------------------------------------------------
    def add(self, said: str, guess: dict) -> dict:
        """Keep one question; a newer question replaces an older unasked one."""
        item = {"id": f"r{int(time.time() * 1000)}", "at": time.time(),
                "said": str(said)[:200], "cap": str(guess.get("cap") or ""),
                "label": str(guess.get("label") or ""), "score": float(guess.get("score") or 0.0),
                "params": dict(guess.get("params") or {}), "state": "asked"}
        self.items = [old for old in self.items if old.get("state") != "asked"] + [item]
        self.save()
        return item

    def pending(self) -> dict | None:
        """The question still waiting for an answer, if it has not gone stale."""
        for item in reversed(self.items):
            if item.get("state") != "asked":
                continue
            if time.time() - float(item.get("at") or 0) > EXPIRE:
                return None
            return item
        return None

    def count(self) -> int:
        return len([item for item in self.items if item.get("state") == "asked"])

    def all(self) -> list:
        return list(reversed(self.items[-KEEP:]))

    # -- answering ---------------------------------------------------------
    def answer(self, text: str) -> tuple[str, dict | None]:
        """("yes" | "no" | "", the question it answers)."""
        item = self.pending()
        if item is None:
            return "", None
        said = _answer(text)
        if not said:
            return "", item
        self.close(item, "taken" if said == "yes" else "dropped")
        return said, item

    def close(self, item: dict, state: str) -> None:
        for row in self.items:
            if row.get("id") == item.get("id"):
                row["state"] = state
                row["closed"] = time.time()
        self.save()
