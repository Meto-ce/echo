"""Timer: countdown, stopwatch and Pomodoro in one place.

Time is read from the monotonic clock, so it stays right across stalls and
sleep. Whatever is running is written down with its wall-clock time, so closing
echo does not lose a countdown. The wheel adds or takes a minute.
"""
from __future__ import annotations

import time

from echo.canvas import fade
from echo.ui import UI, clamp

STEP = 60.0
DEFAULT = 5 * 60.0
LIMIT = 99 * 60.0
PRESETS = (1, 3, 5, 10, 15, 25, 45, 60)
MODES = (("countdown", "Timer"), ("stopwatch", "Stopwatch"), ("pomodoro", "Pomodoro"))
PHASES = {"focus": ("Focus", 25 * 60.0), "short": ("Short break", 5 * 60.0),
          "long": ("Long break", 15 * 60.0)}
ROUNDS = 4


def create(ctx):
    return Skill(ctx)


def _format(seconds: float) -> str:
    total = int(max(0.0, seconds) + 0.999)
    if total >= 3600 * 2:
        return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"
    return f"{total // 60:02d}:{total % 60:02d}"


def _precise(seconds: float) -> str:
    whole = max(0.0, seconds)
    return f"{int(whole // 60):02d}:{int(whole % 60):02d}.{int(whole * 10) % 10}"


def _beep() -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (ImportError, RuntimeError):
        pass


def _number(value, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


class Skill:
    def __init__(self, ctx) -> None:
        load = lambda key, fallback: ctx.settings.skill("timer", key, fallback)
        self.mode = load("mode", "countdown")
        if self.mode not in dict(MODES):
            self.mode = "countdown"
        self.length = max(STEP, min(LIMIT, _number(load("length", DEFAULT), DEFAULT)))
        self.left = self.length
        self.deadline = 0.0          # non-zero while the countdown runs
        self.finished = 0.0
        # stopwatch
        self.elapsed = 0.0
        self.since = 0.0             # non-zero while the stopwatch runs
        self.laps = []
        # pomodoro
        self.phase = load("phase", "focus")
        if self.phase not in PHASES:
            self.phase = "focus"
        self.done_today = 0
        self.day = ""
        stored = load("pomodoros", None)
        if isinstance(stored, dict) and stored.get("day") == time.strftime("%Y-%m-%d"):
            self.done_today = int(_number(stored.get("count"), 0))
        self.day = time.strftime("%Y-%m-%d")
        self.p_left = PHASES[self.phase][1]
        self.p_deadline = 0.0
        self._restore(load("running", None))

    # -- surviving a restart ------------------------------------------------
    def _restore(self, saved) -> None:
        if not isinstance(saved, dict):
            return
        now, mono = time.time(), time.monotonic()
        ends = _number(saved.get("ends"), 0)
        if ends and ends > now - 3600:
            self.left = ends - now
            self.deadline = mono + self.left
        ends = _number(saved.get("pomodoro_ends"), 0)
        if ends and ends > now - 3600:
            self.p_left = ends - now
            self.p_deadline = mono + self.p_left
        started = _number(saved.get("stopwatch_from"), 0)
        if started and now - 86400 < started <= now:
            self.since = mono - (now - started)

    def _remember(self, ctx) -> None:
        now, mono = time.time(), time.monotonic()
        running = {}
        if self.deadline:
            running["ends"] = now + (self.deadline - mono)
        if self.p_deadline:
            running["pomodoro_ends"] = now + (self.p_deadline - mono)
        if self.since:
            running["stopwatch_from"] = now - (self.elapsed + mono - self.since)
        ctx.settings.set_skill("timer", "running", running)
        ctx.settings.set_skill("timer", "mode", self.mode)
        ctx.settings.set_skill("timer", "length", self.length)
        ctx.settings.set_skill("timer", "phase", self.phase)

    # -- reading -------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.deadline > 0

    def watch(self) -> float:
        return self.elapsed + (time.monotonic() - self.since if self.since else 0.0)

    def _finish(self, ctx, title: str, body: str) -> None:
        self.finished = 8.0
        ctx.notify(title, body, "clock", "timer")
        if ctx.settings.get("sounds", True):
            _beep()

    def tick(self, ctx, dt: float) -> None:
        if self.finished > 0:
            self.finished = max(0.0, self.finished - dt)
        now = time.monotonic()
        if self.deadline:
            self.left = max(0.0, self.deadline - now)
            if self.left <= 0:
                self.deadline = 0.0
                self._finish(ctx, "Timer finished", f"{_format(self.length)} is up")
                self._remember(ctx)
        if self.p_deadline:
            self.p_left = max(0.0, self.p_deadline - now)
            if self.p_left <= 0:
                self.p_deadline = 0.0
                ended = self.phase
                self._next_phase(ctx, completed=True)
                self._finish(ctx, f"{PHASES[ended][0]} finished",
                             f"Next: {PHASES[self.phase][0]}")
                self._remember(ctx)

    def _next_phase(self, ctx, completed: bool) -> None:
        if self.phase == "focus":
            if completed:
                today = time.strftime("%Y-%m-%d")
                if today != self.day:
                    self.day, self.done_today = today, 0
                self.done_today += 1
                ctx.settings.set_skill("timer", "pomodoros",
                                       {"day": today, "count": self.done_today})
            rest_long = self.done_today and self.done_today % ROUNDS == 0
            self.phase = "long" if rest_long else "short"
        else:
            self.phase = "focus"
        self.p_left = PHASES[self.phase][1]
        self.p_deadline = 0.0

    def pill(self, ctx) -> str:
        if self.finished > 0:
            return "Time is up"
        if self.deadline:
            return _format(self.left)
        if self.p_deadline:
            return _format(self.p_left)
        if self.since:
            return _format(int(self.watch()))
        return ""

    def state(self, ctx) -> dict:
        if self.mode == "stopwatch":
            display, caption = _precise(self.watch()), "Running" if self.since else "Stopwatch"
            progress = (self.watch() % 60) / 60.0
            going = bool(self.since)
        elif self.mode == "pomodoro":
            title, total = PHASES[self.phase]
            display, caption = _format(self.p_left), title
            progress = self.p_left / total
            going = bool(self.p_deadline)
        else:
            display = _format(self.left)
            if self.finished > 0:
                caption = "Time is up"
            elif self.running:
                caption = "Running"
            elif self.left < self.length:
                caption = "Paused"
            else:
                caption = "Ready"
            progress = self.left / self.length if self.length else 0.0
            going = self.running
        return {"mode": self.mode, "display": display, "caption": caption,
                "progress": clamp(progress), "going": going,
                "toggle_icon": "pause" if going else "play"}

    # -- drawing ---------------------------------------------------------------
    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "timer")
        data = self.state(ctx)
        x, y, w, h = box.x, box.y, box.w, box.h

        ui.chips(x, y, [(f"mode:{key}", label, key == self.mode) for key, label in MODES])
        if self.mode == "pomodoro":
            ui.label(f"{self.done_today} done today", x + w - 120, y + 3, 120, 16, 9.5,
                     ui.muted, "right")
        top = y + 32
        size = max(100.0, min(150.0, h - 38.0, w * 0.36))
        cx, cy = x + size / 2 + 4, top + (h - 32) / 2
        radius = size / 2 - 6
        colour = ui.success if self.mode == "pomodoro" and self.phase != "focus" else ui.accent
        if self.finished > 0:
            colour = ui.warning
            canvas.circle(cx, cy, radius, fade(colour, 0.10 + 0.08 * (int(ctx.now * 3) % 2)))
        ui.ring(cx, cy, radius, data["progress"], colour, 7)
        big = size * (0.17 if len(data["display"]) > 5 else 0.22)
        canvas.text(data["display"], cx - radius, cy - big * 0.9, radius * 2, big * 1.45, big,
                    ui.text_color, "center", True)
        ui.label(data["caption"], cx - radius + 8, cy + big * 0.62, radius * 2 - 16, 15, 9.5,
                 ui.muted, "center")

        left = x + size + 28
        room = x + w - left
        if self.mode == "countdown":
            ui.caption("Presets (minutes)", left, top + 2, room)
            each = (room - 3 * 6) / 4
            for index, minutes in enumerate(PRESETS):
                col, row = index % 4, index // 4
                ui.button(f"preset:{minutes}", left + col * (each + 6), top + 20 + row * 30,
                          each, 24, str(minutes),
                          kind="primary" if abs(self.length - minutes * 60) < 1 else "soft")
        elif self.mode == "stopwatch":
            if not self.laps:
                ui.caption("Press the flag to record a lap", left, top + 34, room, "center")
            for row, (number, lap, total) in enumerate(self.laps[-4:][::-1]):
                at = top + 4 + row * 20
                ui.label(f"Lap {number}", left, at, 60, 18, 10.5, ui.muted)
                ui.label(_precise(lap), left + 62, at, 80, 18, 11, ui.text_color, "left", True)
                ui.label(_precise(total), x + w - 80, at, 80, 18, 10, ui.muted, "right")
        else:
            ui.caption("Focus 25 · break 5 · long break 15 after four", left, top + 8, room)
            filled = self.done_today % ROUNDS
            if self.phase == "long" and self.done_today and not filled:
                filled = ROUNDS
            for index in range(ROUNDS):
                cx_dot = left + 10 + index * 26
                if index < filled:
                    canvas.circle(cx_dot, top + 44, 7, ui.accent)
                else:
                    canvas.ring(cx_dot, top + 44, 6, ui.line, 2)

        row_y = top + h - 32 - 42
        mid = left + room / 2
        ui.button("toggle", mid - 22, row_y - 2, 44, 44, icon=data["toggle_icon"],
                  kind="primary", radius=22)
        if self.mode == "countdown":
            ui.button("minus", mid - 66, row_y + 4, 32, 32, icon="minus", radius=16)
            ui.button("plus", mid + 34, row_y + 4, 32, 32, icon="plus", radius=16)
            ui.button("reset", mid + 74, row_y + 4, 32, 32, icon="reset", radius=16)
        elif self.mode == "stopwatch":
            ui.button("lap", mid - 66, row_y + 4, 32, 32, icon="flag", radius=16)
            ui.button("reset", mid + 34, row_y + 4, 32, 32, icon="reset", radius=16)
        else:
            ui.button("reset", mid - 66, row_y + 4, 32, 32, icon="reset", radius=16)
            ui.button("skip", mid + 34, row_y + 4, 32, 32, icon="skip", radius=16)
        return True

    # -- input ------------------------------------------------------------------
    def wheel(self, ctx, direction: int) -> bool:
        if self.mode != "countdown":
            return False
        return self.action(ctx, "plus" if direction > 0 else "minus", 0, 0)

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        now = time.monotonic()
        verb, _, argument = ident.partition(":")
        if self.deadline:
            self.left = max(0.0, self.deadline - now)
        if self.p_deadline:
            self.p_left = max(0.0, self.p_deadline - now)
        if verb == "mode" and argument in dict(MODES):
            self.mode = argument
        elif verb == "toggle":
            self._toggle(now)
        elif verb == "preset" and argument.isdigit():
            self.length = self.left = max(STEP, min(LIMIT, int(argument) * 60.0))
            self.deadline = now + self.left
            self.finished = 0.0
        elif verb in ("plus", "minus"):
            step = STEP if verb == "plus" else -STEP
            self.length = max(STEP, min(LIMIT, self.length + step))
            self.left = max(1.0, min(LIMIT, self.left + step))
            if self.deadline:
                self.deadline = now + self.left
        elif verb == "reset":
            self.finished = 0.0
            if self.mode == "stopwatch":
                self.elapsed, self.since, self.laps = 0.0, 0.0, []
            elif self.mode == "pomodoro":
                self.phase = "focus"
                self.p_left, self.p_deadline = PHASES["focus"][1], 0.0
            else:
                self.left, self.deadline = self.length, 0.0
        elif verb == "lap":
            total = self.watch()
            if total > 0:
                previous = self.laps[-1][2] if self.laps else 0.0
                self.laps = (self.laps + [(len(self.laps) + 1, total - previous, total)])[-50:]
        elif verb == "skip":
            self.finished = 0.0
            self._next_phase(ctx, completed=False)
        else:
            return False
        self._remember(ctx)
        return True

    def _toggle(self, now: float) -> None:
        self.finished = 0.0
        if self.mode == "stopwatch":
            if self.since:
                self.elapsed += now - self.since
                self.since = 0.0
            else:
                self.since = now
        elif self.mode == "pomodoro":
            if self.p_deadline:
                self.p_deadline = 0.0
            else:
                self.p_deadline = now + (self.p_left or PHASES[self.phase][1])
        elif self.deadline:
            self.deadline = 0.0
        else:
            if self.left <= 0:
                self.left = self.length
            self.deadline = now + self.left
