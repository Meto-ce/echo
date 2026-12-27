"""The shared look of every skill.

A skill that draws itself builds a :class:`UI` for the frame and lays out from
the box it was given. Buttons, chips, cards, rings and charts all come from
here, so the skills read as one app and every theme reaches all of them.

Ids passed to these helpers are the skill's own ("toggle", "pick:2"); the notch
adds the "<skill>." prefix itself.
"""
from __future__ import annotations

import math
import time

from .canvas import Canvas, fade, icon as draw_icon, text_width


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


def fit(text, width: float, size: float, bold: bool = False) -> str:
    """One line, cut with an ellipsis when it cannot fit."""
    text = " ".join(str(text or "").split())
    if text_width(text, size, bold) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if text_width(text[:middle] + "\u2026", size, bold) <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "\u2026" if low else ""


def wrap(text, width: float, size: float, limit: int = 0) -> list:
    """Break text into lines; a word longer than a line is split."""
    lines = []
    for paragraph in str(text or "").replace("\r", "").split("\n"):
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}" if line else word
            if text_width(candidate, size) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while text_width(word, size) > width and len(word) > 1:
                cut = max(1, int(len(word) * width / text_width(word, size)))
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    if limit and len(lines) > limit:
        lines = lines[:limit]
        lines[-1] = fit(lines[-1] + "\u2026", width, size)
    return lines


def ago(stamp, now: float | None = None) -> str:
    """'now', '5m', '3h', '2d' - how long since a wall-clock stamp."""
    try:
        seconds = max(0.0, (time.time() if now is None else now) - float(stamp))
    except (TypeError, ValueError):
        return ""
    if seconds < 45:
        return "now"
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def size_text(value) -> str:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024.0
    return ""


class Confirm:
    """Destructive buttons take two presses: the first arms, the second acts."""

    def __init__(self, seconds: float = 3.0) -> None:
        self.seconds = seconds
        self._ident = ""
        self._until = 0.0

    def armed(self, ident: str) -> bool:
        return self._ident == ident and time.monotonic() < self._until

    def press(self, ident: str) -> bool:
        if self.armed(ident):
            self._ident = ""
            return True
        self._ident = ident
        self._until = time.monotonic() + self.seconds
        return False

    def reset(self) -> None:
        self._ident = ""


class Note:
    """A short line saying what just happened, gone after a moment."""

    def __init__(self, seconds: float = 2.6) -> None:
        self.seconds = seconds
        self._text = ""
        self._until = 0.0

    def say(self, text: str) -> None:
        self._text = str(text)
        self._until = time.monotonic() + self.seconds

    @property
    def text(self) -> str:
        return self._text if time.monotonic() < self._until else ""


class UI:
    HEADER = 30.0

    def __init__(self, ctx, canvas: Canvas, skill_id: str) -> None:
        self.ctx = ctx
        self.canvas = canvas
        self.id = skill_id
        theme = ctx.theme
        self.theme = theme
        self.text_color = theme.color("text")
        self.muted = theme.color("muted")
        self.accent = theme.color("accent")
        self.accent_alt = theme.color("accent_alt")
        self.card_color = theme.color("card")
        self.card_alt = theme.color("card_alt")
        self.line = theme.color("line")
        self.on_accent = theme.color("on_accent")
        self.danger = theme.color("danger")
        self.success = theme.color("success")
        self.warning = theme.color("warning")

    # -- state ------------------------------------------------------------
    def hot(self, ident: str) -> bool:
        hover = getattr(self.ctx.notch, "hover", "")
        return bool(hover) and hover in (ident, f"{self.id}.{ident}")

    def hit(self, ident: str, x, y, w, h) -> None:
        if ident:
            self.canvas.hit(ident, x, y, w, h)

    # -- text -------------------------------------------------------------
    def label(self, text, x, y, w, h=16.0, size=11.0, color=None, align="left", bold=False,
              cut=True):
        if w <= 1:
            return
        shown = fit(text, w, size, bold) if cut else str(text)
        self.canvas.text(shown, x, y, w, h, size, color or self.text_color, align, bold)

    def caption(self, text, x, y, w, align="left"):
        self.label(text, x, y, w, 14, 9.5, self.muted, align)

    def icon(self, name, cx, cy, size=16.0, color=None):
        draw_icon(self.canvas, name, cx, cy, size, color or self.text_color)

    # -- surfaces ----------------------------------------------------------
    def card(self, x, y, w, h, ident: str = "", active: bool = False, radius: float = 10.0):
        hot = bool(ident) and self.hot(ident)
        self.canvas.rrect(x, y, w, h, radius,
                          self.card_alt if hot else fade(self.card_color, 0.95))
        if active:
            self.canvas.srect(x + 0.6, y + 0.6, w - 1.2, h - 1.2, radius, fade(self.accent, 0.85), 1.2)
        self.hit(ident, x, y, w, h)

    def button(self, ident, x, y, w, h, label="", icon="", kind="soft", radius=None,
               size=10.5):
        """kind: soft | primary | ghost | danger."""
        hot = self.hot(ident)
        radius = min(9.0, h / 2) if radius is None else radius
        fill, ink = self.card_alt, self.text_color
        if kind == "primary":
            fill, ink = self.accent, self.on_accent
        elif kind == "danger":
            fill, ink = self.danger, "#ffffffff"
        elif kind == "ghost":
            fill, ink = "", self.muted
        if hot:
            if kind == "ghost":
                fill, ink = self.card_alt, self.text_color
            elif kind == "soft":
                fill = fade(self.accent, 0.28)
        if fill:
            self.canvas.rrect(x, y, w, h, radius, fill)
        if hot and kind in ("primary", "danger"):
            self.canvas.rrect(x, y, w, h, radius, "#ffffff22")
        if icon and label:
            need = text_width(label, size, True) + 18
            start = x + max(4.0, (w - need) / 2)
            self.icon(icon, start + 6, y + h / 2, 13, ink)
            self.label(label, start + 17, y, x + w - start - 19, h, size, ink, "left", True)
        elif icon:
            self.icon(icon, x + w / 2, y + h / 2, min(w, h) * 0.56, ink)
        else:
            self.label(label, x + 3, y, w - 6, h, size, ink, "center", True)
        self.hit(ident, x, y, w, h)

    def chips(self, x, y, items, h=22.0, size=9.5, limit=0.0) -> float:
        """A row of pills from (ident, label, active). Returns where it ended."""
        cursor = x
        for ident, label, active in items:
            width = text_width(label, size, True) + 18
            if limit and cursor + width > x + limit:
                break
            self.button(ident, cursor, y, width, h, label,
                        kind="primary" if active else "soft", radius=h / 2, size=size)
            cursor += width + 5
        return cursor

    def header(self, box, icon, title, subtitle="", actions=(), title_width=0.0) -> float:
        """Icon, title, a quiet line under it, buttons on the right.

        ``actions`` are (ident, label, icon, kind) from left to right. Returns
        the y where the content starts.
        """
        x, y, w = box.x, box.y, box.w
        self.canvas.rrect(x, y + 1, 28, 28, 9, fade(self.accent, 0.18))
        self.icon(icon, x + 14, y + 15, 16, self.accent)
        right = x + w
        for ident, label, glyph, kind in reversed(list(actions)):
            width = 28.0 if not label else text_width(label, 9.5, True) + (34 if glyph else 20)
            right -= width
            self.button(ident, right, y + 3, width, 24, label, glyph, kind, size=9.5)
            right -= 5
        room = max(40.0, right - x - 40)
        if title_width:
            room = min(room, title_width)
        if subtitle:
            self.label(title, x + 36, y - 1, room, 17, 12.5, self.text_color, "left", True)
            self.label(subtitle, x + 36, y + 16, room, 14, 9.5, self.muted)
        else:
            self.label(title, x + 36, y + 5, room, 20, 13, self.text_color, "left", True)
        return y + self.HEADER + 8

    def empty(self, x, y, w, h, icon, title, hint=""):
        self.card(x, y, w, h, radius=12)
        middle = y + h / 2
        self.canvas.circle(x + w / 2, middle - 20, 17, fade(self.accent, 0.16))
        self.icon(icon, x + w / 2, middle - 20, 18, self.accent)
        self.label(title, x + 10, middle + 2, w - 20, 18, 12, self.text_color, "center", True)
        if hint:
            self.label(hint, x + 10, middle + 20, w - 20, 16, 9.5, self.muted, "center")

    def pager(self, right, y, page, pages):
        """'2 / 3' with arrows, ending at ``right``. Ids are page:-1 and page:1."""
        if pages <= 1:
            return
        self.button("page:1", right - 22, y, 22, 20, "\u203a", kind="ghost", size=13)
        self.label(f"{page + 1} / {pages}", right - 68, y, 44, 20, 9, self.muted, "center")
        self.button("page:-1", right - 90, y, 22, 20, "\u2039", kind="ghost", size=13)

    # -- readings ----------------------------------------------------------
    def bar(self, x, y, w, h, value, color=None):
        value = clamp(value)
        self.canvas.rrect(x, y, w, h, h / 2, self.line)
        if value > 0:
            self.canvas.rrect(x, y, max(h, w * value), h, h / 2, color or self.accent)

    def arc(self, cx, cy, r, start, sweep, color, width):
        """An arc in turns: 0 is twelve o'clock, 1 is all the way round."""
        sweep = clamp(sweep)
        if sweep <= 0.001:
            return
        parts = max(1, int(math.ceil(sweep * 16)))     # short curves stay truly round
        step = sweep / parts * math.tau
        k = 4.0 / 3.0 * math.tan(step / 4.0) * r
        angle = start * math.tau - math.pi / 2
        data = f"M{cx + r * math.cos(angle):.2f} {cy + r * math.sin(angle):.2f}"
        for _ in range(parts):
            c0, s0 = math.cos(angle), math.sin(angle)
            angle += step
            c1, s1 = math.cos(angle), math.sin(angle)
            data += (f"C{cx + r * c0 - k * s0:.2f} {cy + r * s0 + k * c0:.2f} "
                     f"{cx + r * c1 + k * s1:.2f} {cy + r * s1 - k * c1:.2f} "
                     f"{cx + r * c1:.2f} {cy + r * s1:.2f}")
        self.canvas.path(data, 0, 0, 1.0, color, width)

    def ring(self, cx, cy, r, value, color=None, width=6.0):
        self.canvas.ring(cx, cy, r, self.line, width)
        self.arc(cx, cy, r, 0.0, value, color or self.accent, width)

    def spark(self, x, y, w, h, values, color=None, top=100.0):
        """A small history line, newest on the right."""
        values = list(values)
        if len(values) < 2:
            return
        step = w / (len(values) - 1)
        points = [f"{x + i * step:.1f} {y + h - clamp(v / top) * h:.1f}"
                  for i, v in enumerate(values)]
        self.canvas.path("M" + "L".join(points), 0, 0, 1.0, color or self.accent, 1.6)
