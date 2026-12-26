"""Timer skill: a countdown you can start, adjust and reset.

It runs against the monotonic clock, so it stays accurate across stalls and
sleep, shows itself in the closed notch and tells you when it is done.
"""
from __future__ import annotations

import time

STEP = 60.0
DEFAULT = 5 * 60.0
LIMIT = 99 * 60.0


def create(ctx):
    return Skill(ctx)


def _format(seconds: float) -> str:
    total = int(max(0.0, seconds) + 0.999)
    return f"{total // 60:02d}:{total % 60:02d}"


def _beep() -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (ImportError, RuntimeError):
        pass


class Skill:
    def __init__(self, ctx) -> None:
        try:
            self.length = float(ctx.settings.skill("timer", "length", DEFAULT) or DEFAULT)
        except (TypeError, ValueError):
            self.length = DEFAULT
        self.length = max(STEP, min(LIMIT, self.length))
        self.left = self.length
        self.deadline = 0.0          # non-zero while running
        self.finished = 0.0

    @property
    def running(self) -> bool:
        return self.deadline > 0

    def _save(self, ctx) -> None:
        ctx.settings.set_skill("timer", "length", self.length)

    def tick(self, ctx, dt: float) -> None:
        if self.finished > 0:
            self.finished = max(0.0, self.finished - dt)
        if not self.running:
            return
        self.left = max(0.0, self.deadline - time.monotonic())
        if self.left <= 0:
            self.deadline = 0.0
            self.finished = 8.0
            ctx.notify("Timer finished", f"{_format(self.length)} is up", "clock", "timer")
            if ctx.settings.get("sounds", True):
                _beep()

    def pill(self, ctx) -> str:
        if self.finished > 0:
            return "Time is up"
        return _format(self.left) if self.running else ""

    def state(self, ctx) -> dict:
        if self.finished > 0:
            caption = "Time is up"
        elif self.running:
            caption = "Running"
        elif self.left < self.length:
            caption = "Paused"
        else:
            caption = "Ready"
        return {
            "display": _format(self.left),
            "caption": caption,
            "progress": (self.left / self.length) if self.length else 0.0,
            "toggle_icon": "pause" if self.running else "play",
            "clock_color": "accent" if self.finished > 0 else "text",
        }

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        now = time.monotonic()
        if self.running:
            self.left = max(0.0, self.deadline - now)
        if ident == "toggle":
            if self.running:
                self.deadline = 0.0
            else:
                if self.left <= 0:
                    self.left = self.length
                self.deadline = now + self.left
            self.finished = 0.0
        elif ident in ("plus", "minus"):
            step = STEP if ident == "plus" else -STEP
            self.length = max(STEP, min(LIMIT, self.length + step))
            self.left = max(1.0, min(LIMIT, self.left + step))
            self._save(ctx)
            if self.running:
                self.deadline = now + self.left
        elif ident == "reset":
            self.left = self.length
            self.deadline = 0.0
            self.finished = 0.0
        else:
            return False
        return True
