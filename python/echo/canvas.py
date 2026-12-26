"""Frame builder.

A frame is a flat list of drawing operations the C++ renderer understands, plus
the click regions that go with it. Nothing here touches Windows: the canvas is
pure data, which is what makes it testable off-machine.
"""
from __future__ import annotations

import math
import re

_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


def parse_color(value):
    """Accept '#rgb', '#rrggbb', '#rrggbbaa', an (r,g,b[,a]) tuple or a name token."""
    if isinstance(value, (tuple, list)):
        parts = list(value) + [255] * (4 - len(value))
        return tuple(_clamp(float(p) / 255.0 if p > 1 else float(p)) for p in parts[:4])
    if not isinstance(value, str) or not _HEX.match(value):
        return (1.0, 1.0, 1.0, 1.0)
    digits = value[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits) + "ff"
    elif len(digits) == 6:
        digits += "ff"
    r, g, b, a = (int(digits[i:i + 2], 16) / 255.0 for i in (0, 2, 4, 6))
    return (r, g, b, a)


def css(color) -> str:
    """Normalise any accepted colour into the '#rrggbbaa' the host parses."""
    r, g, b, a = parse_color(color)
    return "#{:02x}{:02x}{:02x}{:02x}".format(
        int(round(r * 255)), int(round(g * 255)), int(round(b * 255)), int(round(a * 255))
    )


def fade(color, alpha: float = 1.0) -> str:
    """Same colour with its alpha multiplied by `alpha`."""
    r, g, b, a = parse_color(color)
    return css((r, g, b, _clamp(a * alpha)))


def mix(a, b, t: float) -> str:
    """Linear blend between two colours; t=0 gives a, t=1 gives b."""
    t = _clamp(t)
    ar, ag, ab, aa = parse_color(a)
    br, bg, bb, ba = parse_color(b)
    return css((ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t, aa + (ba - aa) * t))


def _n(value) -> float:
    """Round to 2dp: smaller frames, and no float noise on the wire."""
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


class Canvas:
    """Collects one frame."""

    def __init__(self) -> None:
        self.ops = []
        self.hits = []
        self._clip_depth = 0

    # -- primitives ------------------------------------------------------
    def rect(self, x, y, w, h, color):
        if w > 0 and h > 0:
            self.ops.append(["rect", _n(x), _n(y), _n(w), _n(h), css(color)])
        return self

    def rrect(self, x, y, w, h, radius, color):
        if w > 0 and h > 0:
            self.ops.append(["rrect", _n(x), _n(y), _n(w), _n(h), _n(radius), css(color)])
        return self

    def srect(self, x, y, w, h, radius, color, width=1.0):
        if w > 0 and h > 0:
            self.ops.append(["srect", _n(x), _n(y), _n(w), _n(h), _n(radius), css(color), _n(width)])
        return self

    def circle(self, cx, cy, r, color):
        if r > 0:
            self.ops.append(["circle", _n(cx), _n(cy), _n(r), css(color)])
        return self

    def ring(self, cx, cy, r, color, width=1.0):
        if r > 0:
            self.ops.append(["ring", _n(cx), _n(cy), _n(r), css(color), _n(width)])
        return self

    def line(self, x1, y1, x2, y2, color, width=1.0):
        self.ops.append(["line", _n(x1), _n(y1), _n(x2), _n(y2), css(color), _n(width)])
        return self

    def grad(self, x, y, w, h, radius, start, end, angle=90):
        if w > 0 and h > 0:
            self.ops.append(
                ["grad", _n(x), _n(y), _n(w), _n(h), _n(radius), css(start), css(end), _n(angle)]
            )
        return self

    def tri(self, x1, y1, x2, y2, x3, y3, color):
        self.ops.append(["tri", _n(x1), _n(y1), _n(x2), _n(y2), _n(x3), _n(y3), css(color)])
        return self

    def notch(self, x, y, w, h, radius, ear, color):
        self.ops.append(["notch", _n(x), _n(y), _n(w), _n(h), _n(radius), _n(ear), css(color)])
        return self

    def shadow(self, x, y, w, h, radius, color, blur=12):
        self.ops.append(["shadow", _n(x), _n(y), _n(w), _n(h), _n(radius), css(color), _n(blur)])
        return self

    def field(self, x, y, w, h, radius, size, value, caret, bg, border, text_color,
              muted_color, placeholder=""):
        """A text field the host draws: it owns the caret, so it lands on a glyph."""
        text = str(value or "")
        index = -1
        if caret is not None and caret >= 0:
            index = len(text[:caret].encode("utf-16-le")) // 2
        self.ops.append(["field", _n(x), _n(y), _n(w), _n(h), _n(radius), _n(size), text,
                         int(index), css(bg), css(border), css(text_color), css(muted_color),
                         str(placeholder or "")])
        return self

    def text(self, value, x, y, w, h, size, color, align="left", bold=False, wrap=False):
        if value is None:
            return self
        self.ops.append(
            ["text", str(value), _n(x), _n(y), _n(w), _n(h), _n(size), css(color), align,
             bool(bold), bool(wrap)]
        )
        return self

    def image(self, path, x, y, w, h, radius=0.0, alpha=1.0):
        if path and w > 0 and h > 0 and alpha > 0.01:
            self.ops.append(["image", str(path), _n(x), _n(y), _n(w), _n(h), _n(radius),
                             _n(_clamp(alpha))])
        return self

    def clip(self, x, y, w, h):
        self.ops.append(["clip", _n(x), _n(y), _n(w), _n(h)])
        self._clip_depth += 1
        return self

    def unclip(self):
        if self._clip_depth:
            self.ops.append(["clipoff"])
            self._clip_depth -= 1
        return self

    # -- interaction -----------------------------------------------------
    def hit(self, ident, x, y, w, h):
        if ident and w > 0 and h > 0:
            self.hits.append([str(ident), _n(x), _n(y), _n(w), _n(h)])
        return self

    # -- output ----------------------------------------------------------
    def frame(self, shape=None, size=None, shapes=None) -> dict:
        payload = {"t": "scene", "ops": self.ops, "hits": self.hits}
        if shape:
            payload["shape"] = [_n(v) for v in shape]
        if shapes:
            # Every region of the window that takes the mouse. The window is one
            # transparent surface, so a detached panel and a satellite circle are
            # separate islands inside it rather than separate windows.
            payload["shapes"] = [[_n(v) for v in rect] for rect in shapes]
        if size:
            payload["w"], payload["h"] = int(size[0]), int(size[1])
        return payload

    def __len__(self) -> int:
        return len(self.ops)


# -- icons ---------------------------------------------------------------
# Small vector icons built from primitives, so a skill needs no image assets.

def icon(canvas: Canvas, name: str, cx: float, cy: float, size: float, color) -> None:
    """Consistent, crisp vector icon set used by every Echo surface."""
    aliases = {
        "settings": "gear", "notification": "bell", "notifications": "bell",
        "volume-up": "volume", "volume-down": "volume", "wifi": "network",
        "internet": "globe", "storage": "disk", "drive": "disk",
        "processor": "cpu", "ram": "memory", "power-button": "power",
        "delete": "trash", "bin": "trash", "message": "chat", "messages": "chat",
        "mail": "email", "e-mail": "email", "search": "magnifier",
        "refresh": "reset", "sync": "reset", "arrow-left": "chevron-left",
        "arrow-right": "chevron-right", "minimize": "minus",
        "maximize": "plus", "warning": "alert", "info-circle": "info",
        "app": "grid", "applications": "grid", "system": "chip",
        "screen": "monitor", "display": "monitor", "computer": "laptop",
        "contacts": "users", "person": "user", "call": "phone",
    }
    name = aliases.get(str(name or "").lower(), str(name or "").lower())
    s = size / 2.0
    if name == "play":
        canvas.tri(cx - s * 0.55, cy - s, cx + s * 0.85, cy, cx - s * 0.55, cy + s, color)
    elif name == "pause":
        canvas.rrect(cx - s * 0.62, cy - s * 0.9, s * 0.45, s * 1.8, 1.5, color)
        canvas.rrect(cx + s * 0.18, cy - s * 0.9, s * 0.45, s * 1.8, 1.5, color)
    elif name == "next":
        canvas.tri(cx - s * 0.95, cy - s, cx + s * 0.1, cy, cx - s * 0.95, cy + s, color)
        canvas.tri(cx - s * 0.05, cy - s, cx + s * 1.0, cy, cx - s * 0.05, cy + s, color)
    elif name == "prev":
        canvas.tri(cx + s * 0.95, cy - s, cx - s * 0.1, cy, cx + s * 0.95, cy + s, color)
        canvas.tri(cx + s * 0.05, cy - s, cx - s * 1.0, cy, cx + s * 0.05, cy + s, color)
    elif name == "gear":
        canvas.ring(cx, cy, s * 0.52, color, max(1.5, s * 0.17))
        for step in range(6):
            angle = step * math.pi / 3 + math.pi / 6
            canvas.circle(cx + math.cos(angle) * s * 0.82, cy + math.sin(angle) * s * 0.82,
                          max(1.2, s * 0.17), color)
    elif name == "clock":
        canvas.ring(cx, cy, s * 0.78, color, max(1.4, s * 0.13))
        canvas.line(cx, cy, cx, cy - s * 0.44, color, max(1.4, s * 0.13))
        canvas.line(cx, cy, cx + s * 0.36, cy + s * 0.2, color, max(1.4, s * 0.13))
    elif name == "note":
        canvas.srect(cx - s * 0.62, cy - s * 0.82, s * 1.24, s * 1.64, s * 0.22, color,
                     max(1.3, s * 0.13))
        for index, offset in enumerate((-0.34, 0.0, 0.34)):
            width = s * (1.0 if index < 2 else 0.55)
            canvas.line(cx - s * 0.36, cy + s * offset, cx - s * 0.36 + width, cy + s * offset,
                        color, max(1.2, s * 0.11))
    elif name == "search":
        stroke = max(1.4, s * 0.15)
        canvas.ring(cx - s * 0.16, cy - s * 0.16, s * 0.62, color, stroke)
        canvas.line(cx + s * 0.32, cy + s * 0.32, cx + s * 0.92, cy + s * 0.92, color,
                    max(1.6, stroke * 1.2))
    elif name == "bell":
        stroke = max(1.4, s * 0.15)
        canvas.rrect(cx - s * 0.5, cy - s * 0.66, s, s * 1.12, s * 0.5, color)
        canvas.rrect(cx - s * 0.8, cy + s * 0.22, s * 1.6, max(stroke, s * 0.28), s * 0.14, color)
        canvas.circle(cx, cy + s * 0.74, s * 0.2, color)
        canvas.circle(cx, cy - s * 0.72, s * 0.14, color)
    elif name == "media":
        for index, height in enumerate((0.5, 0.95, 0.7, 1.0)):
            x = cx - s * 0.95 + index * s * 0.55
            canvas.rrect(x, cy - s * height, s * 0.34, s * height * 2, s * 0.17, color)
    elif name == "chip":
        canvas.srect(cx - s * 0.58, cy - s * 0.58, s * 1.16, s * 1.16, s * 0.18, color,
                     max(1.3, s * 0.12))
        canvas.rect(cx - s * 0.2, cy - s * 0.2, s * 0.4, s * 0.4, color)
        for offset in (-0.36, 0.0, 0.36):
            canvas.line(cx - s * 0.86, cy + s * offset, cx - s * 0.58, cy + s * offset, color,
                        max(1.1, s * 0.1))
            canvas.line(cx + s * 0.58, cy + s * offset, cx + s * 0.86, cy + s * offset, color,
                        max(1.1, s * 0.1))
    elif name == "volume":
        canvas.rrect(cx - s * 0.85, cy - s * 0.3, s * 0.36, s * 0.6, 1.5, color)
        canvas.tri(cx - s * 0.52, cy - s * 0.62, cx + s * 0.1, cy, cx - s * 0.52, cy + s * 0.62,
                   color)
        canvas.ring(cx + s * 0.34, cy, s * 0.42, color, max(1.0, s * 0.16))
    elif name == "mute":
        canvas.rrect(cx - s * 0.85, cy - s * 0.3, s * 0.36, s * 0.6, 1.5, color)
        canvas.tri(cx - s * 0.52, cy - s * 0.62, cx + s * 0.1, cy, cx - s * 0.52, cy + s * 0.62,
                   color)
        canvas.line(cx + s * 0.3, cy - s * 0.35, cx + s * 0.85, cy + s * 0.35, color, 1.6)
        canvas.line(cx + s * 0.85, cy - s * 0.35, cx + s * 0.3, cy + s * 0.35, color, 1.6)
    elif name == "sun":
        canvas.ring(cx, cy, s * 0.38, color, max(1.2, s * 0.18))
        for step in range(8):
            angle = step * math.pi / 4
            canvas.line(cx + math.cos(angle) * s * 0.58, cy + math.sin(angle) * s * 0.58,
                        cx + math.cos(angle) * s * 0.92, cy + math.sin(angle) * s * 0.92,
                        color, max(1.0, s * 0.14))
    elif name == "close":
        canvas.line(cx - s * 0.55, cy - s * 0.55, cx + s * 0.55, cy + s * 0.55, color, 1.8)
        canvas.line(cx + s * 0.55, cy - s * 0.55, cx - s * 0.55, cy + s * 0.55, color, 1.8)
    elif name == "minus":
        canvas.line(cx - s * 0.65, cy, cx + s * 0.65, cy, color, 1.8)
    elif name == "plus":
        canvas.line(cx - s * 0.7, cy, cx + s * 0.7, cy, color, 1.8)
        canvas.line(cx, cy - s * 0.7, cx, cy + s * 0.7, color, 1.8)
    elif name == "reset":
        canvas.ring(cx, cy, s * 0.68, color, max(1.4, s * 0.15))
        canvas.circle(cx, cy, s * 0.15, color)
    elif name == "chat":
        canvas.rrect(cx - s * 0.95, cy - s * 0.8, s * 1.9, s * 1.35, s * 0.38, color)
        canvas.tri(cx - s * 0.4, cy + s * 0.5, cx - s * 0.05, cy + s * 0.5,
                   cx - s * 0.42, cy + s * 0.95, color)
        for offset in (-0.42, 0.0, 0.42):
            canvas.circle(cx + s * offset, cy - s * 0.12, max(1.0, s * 0.11),
                          "#00000000")
    elif name == "mic":
        canvas.rrect(cx - s * 0.3, cy - s * 1.0, s * 0.6, s * 1.05, s * 0.3, color)
        canvas.ring(cx, cy - s * 0.05, s * 0.62, color, max(1.2, s * 0.16))
        canvas.rect(cx - max(0.8, s * 0.09), cy + s * 0.55, max(1.6, s * 0.18), s * 0.45, color)
    elif name == "folder":
        canvas.rrect(cx - s, cy - s * 0.75, s * 1.1, s * 0.42, s * 0.16, color)
        canvas.rrect(cx - s, cy - s * 0.5, s * 2.0, s * 1.25, s * 0.26, color)
    elif name == "file":
        canvas.rrect(cx - s * 0.62, cy - s * 0.95, s * 1.24, s * 1.9, s * 0.2, color)
        canvas.line(cx - s * 0.32, cy - s * 0.25, cx + s * 0.32, cy - s * 0.25, color, 1.4)
        canvas.line(cx - s * 0.32, cy + s * 0.08, cx + s * 0.32, cy + s * 0.08, color, 1.4)
    elif name == "network":
        canvas.ring(cx, cy + s * 0.55, s * 0.16, color, max(1.2, s * 0.12))
        canvas.line(cx - s * 0.76, cy - s * 0.05, cx, cy - s * 0.72, color, max(1.3, s * 0.12))
        canvas.line(cx + s * 0.76, cy - s * 0.05, cx, cy - s * 0.72, color, max(1.3, s * 0.12))
        canvas.line(cx - s * 0.55, cy + s * 0.12, cx + s * 0.55, cy + s * 0.12, color, max(1.3, s * 0.12))
    elif name == "bluetooth":
        canvas.line(cx, cy - s, cx, cy + s, color, max(1.5, s * 0.14))
        canvas.line(cx, cy - s, cx + s * 0.72, cy - s * 0.35, color, max(1.5, s * 0.14))
        canvas.line(cx + s * 0.72, cy - s * 0.35, cx - s * 0.72, cy + s * 0.35, color, max(1.5, s * 0.14))
        canvas.line(cx - s * 0.72, cy - s * 0.35, cx + s * 0.72, cy + s * 0.35, color, max(1.5, s * 0.14))
        canvas.line(cx + s * 0.72, cy + s * 0.35, cx, cy + s, color, max(1.5, s * 0.14))
    elif name == "battery":
        canvas.srect(cx - s * 0.82, cy - s * 0.56, s * 1.55, s * 1.12, s * 0.18, color, max(1.4, s * 0.12))
        canvas.rrect(cx + s * 0.76, cy - s * 0.22, s * 0.18, s * 0.44, s * 0.06, color)
        canvas.rrect(cx - s * 0.62, cy - s * 0.36, s * 0.92, s * 0.72, s * 0.1, color)
    elif name == "cpu":
        canvas.srect(cx - s * 0.55, cy - s * 0.55, s * 1.1, s * 1.1, s * 0.16, color, max(1.3, s * 0.13))
        canvas.rrect(cx - s * 0.24, cy - s * 0.24, s * 0.48, s * 0.48, s * 0.08, color)
        for o in (-0.35, 0.0, 0.35):
            canvas.line(cx - s * 0.88, cy + s * o, cx - s * 0.56, cy + s * o, color, 1.3)
            canvas.line(cx + s * 0.56, cy + s * o, cx + s * 0.88, cy + s * o, color, 1.3)
            canvas.line(cx + s * o, cy - s * 0.88, cx + s * o, cy - s * 0.56, color, 1.3)
            canvas.line(cx + s * o, cy + s * 0.56, cx + s * o, cy + s * 0.88, color, 1.3)
    elif name == "memory":
        canvas.rrect(cx - s * 0.82, cy - s * 0.38, s * 1.64, s * 0.76, s * 0.14, color)
        for o in (-0.48, -0.16, 0.16, 0.48):
            canvas.line(cx + s * o, cy + s * 0.4, cx + s * o, cy + s * 0.72, color, 1.4)
    elif name == "disk":
        canvas.rrect(cx - s * 0.78, cy - s * 0.82, s * 1.56, s * 1.64, s * 0.18, color)
        canvas.line(cx - s * 0.5, cy + s * 0.22, cx + s * 0.5, cy + s * 0.22, "#00000000", 1)
        canvas.circle(cx + s * 0.42, cy + s * 0.52, s * 0.1, "#00000000")
    elif name == "shield":
        canvas.line(cx, cy - s * 0.94, cx + s * 0.76, cy - s * 0.58, color, 1.8)
        canvas.line(cx + s * 0.76, cy - s * 0.58, cx + s * 0.62, cy + s * 0.34, color, 1.8)
        canvas.line(cx + s * 0.62, cy + s * 0.34, cx, cy + s * 0.94, color, 1.8)
        canvas.line(cx, cy + s * 0.94, cx - s * 0.62, cy + s * 0.34, color, 1.8)
        canvas.line(cx - s * 0.62, cy + s * 0.34, cx - s * 0.76, cy - s * 0.58, color, 1.8)
        canvas.line(cx - s * 0.76, cy - s * 0.58, cx, cy - s * 0.94, color, 1.8)
    elif name == "moon":
        canvas.circle(cx + s * 0.12, cy, s * 0.82, color)
        canvas.circle(cx + s * 0.48, cy - s * 0.24, s * 0.72, "#00000000")
    elif name in ("eye", "eye-off"):
        canvas.ring(cx, cy, s * 0.7, color, max(1.3, s * 0.14))
        canvas.circle(cx, cy, s * 0.25, color)
        if name == "eye-off":
            canvas.line(cx - s * 0.9, cy + s * 0.85, cx + s * 0.9, cy - s * 0.85, color, 1.8)
    elif name in ("lock", "unlock"):
        canvas.rrect(cx - s * 0.68, cy - s * 0.05, s * 1.36, s * 0.92, s * 0.16, color)
        if name == "lock":
            canvas.ring(cx, cy - s * 0.1, s * 0.42, color, max(1.3, s * 0.14))
            canvas.rect(cx - s * 0.42, cy - s * 0.1, s * 0.84, s * 0.42, color)
        else:
            canvas.line(cx - s * 0.58, cy - s * 0.08, cx - s * 0.58, cy - s * 0.62, color, 1.6)
            canvas.line(cx - s * 0.58, cy - s * 0.62, cx + s * 0.12, cy - s * 0.82, color, 1.6)
    elif name in ("power", "power-off"):
        canvas.ring(cx, cy, s * 0.68, color, max(1.5, s * 0.16))
        canvas.rect(cx - s * 0.11, cy - s, s * 0.22, s * 0.95, color)
        if name == "power-off":
            canvas.line(cx - s * 0.9, cy + s * 0.9, cx + s * 0.9, cy - s * 0.9, color, 1.8)
    elif name == "trash":
        canvas.srect(cx - s * 0.62, cy - s * 0.55, s * 1.24, s * 1.42, s * 0.14, color, 1.6)
        canvas.line(cx - s * 0.82, cy - s * 0.72, cx + s * 0.82, cy - s * 0.72, color, 1.6)
        canvas.line(cx - s * 0.3, cy - s * 0.95, cx + s * 0.3, cy - s * 0.95, color, 1.6)
        for o in (-0.22, 0.22):
            canvas.line(cx + s * o, cy - s * 0.28, cx + s * o, cy + s * 0.62, color, 1.2)
    elif name == "send":
        canvas.tri(cx - s, cy - s * 0.72, cx + s, cy, cx - s, cy + s * 0.72, color)
        canvas.line(cx - s * 0.45, cy, cx + s * 0.72, cy, "#00000000", 1.2)
    elif name in ("email", "mail"):
        canvas.srect(cx - s * 0.92, cy - s * 0.62, s * 1.84, s * 1.24, s * 0.16, color, 1.6)
        canvas.line(cx - s * 0.82, cy - s * 0.48, cx, cy + s * 0.12, color, 1.6)
        canvas.line(cx, cy + s * 0.12, cx + s * 0.82, cy - s * 0.48, color, 1.6)
    elif name == "camera":
        canvas.rrect(cx - s * 0.9, cy - s * 0.58, s * 1.8, s * 1.18, s * 0.2, color)
        canvas.ring(cx, cy, s * 0.36, "#00000000", max(1.5, s * 0.14))
        canvas.rrect(cx - s * 0.42, cy - s * 0.78, s * 0.7, s * 0.24, s * 0.08, color)
    elif name == "image":
        canvas.srect(cx - s * 0.9, cy - s * 0.68, s * 1.8, s * 1.36, s * 0.16, color, 1.6)
        canvas.circle(cx + s * 0.42, cy - s * 0.3, s * 0.14, color)
        canvas.tri(cx - s * 0.72, cy + s * 0.52, cx - s * 0.12, cy - s * 0.12, cx + s * 0.08, cy + s * 0.52, color)
        canvas.tri(cx - s * 0.12, cy + s * 0.52, cx + s * 0.42, cy - s * 0.05, cx + s * 0.76, cy + s * 0.52, color)
    elif name == "video":
        canvas.rrect(cx - s * 0.9, cy - s * 0.58, s * 1.25, s * 1.16, s * 0.16, color)
        canvas.tri(cx + s * 0.38, cy - s * 0.42, cx + s, cy, cx + s * 0.38, cy + s * 0.42, color)
    elif name == "calendar":
        canvas.srect(cx - s * 0.82, cy - s * 0.72, s * 1.64, s * 1.52, s * 0.16, color, 1.5)
        canvas.line(cx - s * 0.82, cy - s * 0.22, cx + s * 0.82, cy - s * 0.22, color, 1.5)
        for o in (-0.38, 0.0, 0.38):
            canvas.circle(cx + s * o, cy + s * 0.18, s * 0.08, color)
    elif name == "check":
        canvas.line(cx - s * 0.72, cy + s * 0.02, cx - s * 0.18, cy + s * 0.58, color, 2.0)
        canvas.line(cx - s * 0.18, cy + s * 0.58, cx + s * 0.82, cy - s * 0.62, color, 2.0)
    elif name in ("alert", "info"):
        canvas.ring(cx, cy, s * 0.78, color, max(1.4, s * 0.14))
        canvas.line(cx, cy - s * 0.38, cx, cy + s * 0.18, color, 1.8)
        canvas.circle(cx, cy + s * 0.48, max(1.0, s * 0.09), color)
    elif name == "magnifier":
        canvas.ring(cx - s * 0.12, cy - s * 0.12, s * 0.56, color, max(1.5, s * 0.14))
        canvas.line(cx + s * 0.3, cy + s * 0.3, cx + s * 0.9, cy + s * 0.9, color, 1.8)
    elif name in ("chevron-left", "chevron-right"):
        sign = -1 if name == "chevron-left" else 1
        canvas.line(cx + sign * s * 0.35, cy - s * 0.72, cx - sign * s * 0.35, cy, color, 1.8)
        canvas.line(cx - sign * s * 0.35, cy, cx + sign * s * 0.35, cy + s * 0.72, color, 1.8)
    elif name == "globe":
        canvas.ring(cx, cy, s * 0.82, color, 1.5)
        canvas.line(cx - s * 0.82, cy, cx + s * 0.82, cy, color, 1.2)
        canvas.ring(cx, cy, s * 0.4, color, 1.1)
    elif name == "download":
        canvas.line(cx, cy - s * 0.9, cx, cy + s * 0.34, color, 1.9)
        canvas.line(cx - s * 0.48, cy - s * 0.08, cx, cy + s * 0.42, color, 1.9)
        canvas.line(cx + s * 0.48, cy - s * 0.08, cx, cy + s * 0.42, color, 1.9)
        canvas.line(cx - s * 0.78, cy + s * 0.72, cx + s * 0.78, cy + s * 0.72, color, 1.8)
    elif name == "upload":
        canvas.line(cx, cy + s * 0.9, cx, cy - s * 0.34, color, 1.9)
        canvas.line(cx - s * 0.48, cy + s * 0.08, cx, cy - s * 0.42, color, 1.9)
        canvas.line(cx + s * 0.48, cy + s * 0.08, cx, cy - s * 0.42, color, 1.9)
        canvas.line(cx - s * 0.78, cy - s * 0.72, cx + s * 0.78, cy - s * 0.72, color, 1.8)
    elif name == "grid":
        for ox in (-0.42, 0.42):
            for oy in (-0.42, 0.42):
                canvas.rrect(cx + s * ox - s * 0.28, cy + s * oy - s * 0.28, s * 0.56, s * 0.56, s * 0.12, color)
    elif name == "terminal" or name == "code":
        canvas.srect(cx - s * 0.9, cy - s * 0.68, s * 1.8, s * 1.36, s * 0.16, color, 1.5)
        canvas.line(cx - s * 0.58, cy - s * 0.18, cx - s * 0.22, cy + s * 0.12, color, 1.6)
        canvas.line(cx - s * 0.22, cy + s * 0.12, cx - s * 0.58, cy + s * 0.42, color, 1.6)
        canvas.line(cx + s * 0.02, cy + s * 0.42, cx + s * 0.52, cy + s * 0.42, color, 1.6)
    elif name == "monitor":
        canvas.srect(cx - s * 0.9, cy - s * 0.68, s * 1.8, s * 1.22, s * 0.14, color, 1.6)
        canvas.line(cx, cy + s * 0.56, cx, cy + s * 0.88, color, 1.6)
        canvas.line(cx - s * 0.42, cy + s * 0.9, cx + s * 0.42, cy + s * 0.9, color, 1.6)
    elif name == "laptop":
        canvas.srect(cx - s * 0.72, cy - s * 0.78, s * 1.44, s * 1.1, s * 0.12, color, 1.5)
        canvas.line(cx - s, cy + s * 0.52, cx + s, cy + s * 0.52, color, 1.8)
    elif name == "users":
        canvas.circle(cx - s * 0.28, cy - s * 0.35, s * 0.28, color)
        canvas.circle(cx + s * 0.42, cy - s * 0.2, s * 0.22, color)
        canvas.ring(cx - s * 0.28, cy + s * 0.42, s * 0.5, color, max(1.5, s * 0.16))
        canvas.ring(cx + s * 0.46, cy + s * 0.48, s * 0.34, color, max(1.4, s * 0.14))
    elif name == "user":
        canvas.circle(cx, cy - s * 0.38, s * 0.34, color)
        canvas.ring(cx, cy + s * 0.48, s * 0.58, color, max(1.5, s * 0.16))
    elif name == "phone":
        canvas.line(cx - s * 0.62, cy - s * 0.86, cx - s * 0.32, cy - s * 0.52, color, 2.4)
        canvas.line(cx - s * 0.32, cy - s * 0.52, cx - s * 0.08, cy - s * 0.16, color, 2.4)
        canvas.line(cx - s * 0.08, cy - s * 0.16, cx + s * 0.22, cy + s * 0.18, color, 2.4)
        canvas.line(cx + s * 0.22, cy + s * 0.18, cx + s * 0.58, cy + s * 0.5, color, 2.4)
        canvas.line(cx + s * 0.58, cy + s * 0.5, cx + s * 0.82, cy + s * 0.24, color, 2.4)
    elif name == "gamepad":
        canvas.rrect(cx - s * 0.92, cy - s * 0.38, s * 1.84, s * 1.0, s * 0.4, color)
        canvas.line(cx - s * 0.52, cy + s * 0.1, cx - s * 0.12, cy + s * 0.1, "#00000000", 1.4)
        canvas.line(cx - s * 0.32, cy - s * 0.1, cx - s * 0.32, cy + s * 0.3, "#00000000", 1.4)
        canvas.circle(cx + s * 0.42, cy + s * 0.04, s * 0.1, "#00000000")
        canvas.circle(cx + s * 0.68, cy + s * 0.24, s * 0.1, "#00000000")
    elif name == "keyboard":
        canvas.srect(cx - s * 0.95, cy - s * 0.48, s * 1.9, s * 0.96, s * 0.12, color, 1.5)
        for ox in (-0.55, -0.18, 0.18, 0.55):
            for oy in (-0.2, 0.2):
                canvas.circle(cx + s * ox, cy + s * oy, s * 0.055, color)
    elif name == "mouse":
        canvas.srect(cx - s * 0.52, cy - s * 0.92, s * 1.04, s * 1.84, s * 0.48, color, 1.5)
        canvas.line(cx, cy - s * 0.9, cx, cy - s * 0.18, color, 1.3)
    elif name == "star":
        pts = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            radius = s * (0.9 if i % 2 == 0 else 0.4)
            pts.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
        for i in range(10):
            a, b = pts[i], pts[(i + 1) % 10]
            canvas.line(a[0], a[1], b[0], b[1], color, 1.6)
    elif name == "heart":
        canvas.circle(cx - s * 0.28, cy - s * 0.18, s * 0.4, color)
        canvas.circle(cx + s * 0.28, cy - s * 0.18, s * 0.4, color)
        canvas.tri(cx - s * 0.66, cy - s * 0.02, cx + s * 0.66, cy - s * 0.02, cx, cy + s * 0.9, color)
    elif name == "circle":
        canvas.circle(cx, cy, s * 0.6, color)
    else:
        # Unknown skill/plugin icons still render as a deliberate monogram mark.
        label = str(name or "?").replace("-", "")[:1].upper() or "?"
        canvas.ring(cx, cy, s * 0.72, color, max(1.3, s * 0.12))
        canvas.text(label, cx - s * 0.6, cy - s * 0.6, s * 1.2, s * 1.2,
                    max(7.0, size * 0.52), color, "center", True)


def app_icon(canvas: Canvas, app: str, cx: float, cy: float, size: float,
             alpha: float = 1.0) -> None:
    """Compact, consistent app marks for notification surfaces.

    These are deliberately clean monograms rather than copied third-party
    artwork. Unknown applications receive a neutral system mark.
    """
    key = "".join(ch for ch in str(app or "").lower() if ch.isalnum())
    brands = (
        (("whatsapp", "whatsappdesktop"), "#25D366", "chat"),
        (("telegram", "telegramdesktop"), "#229ED9", "send"),
        (("discord",), "#5865F2", "gamepad"),
        (("slack",), "#611F69", "grid"),
        (("microsoftteams", "teams"), "#6264A7", "users"),
        (("outlook",), "#0875C9", "email"),
        (("gmail",), "#EA4335", "email"),
        (("chrome", "googlechrome"), "#4285F4", "globe"),
        (("edge", "microsoftedge"), "#0B9A9A", "globe"),
        (("spotify",), "#1DB954", "media"),
        (("instagram",), "#C13584", "camera"),
        (("messenger",), "#168AFF", "chat"),
        (("signal",), "#3A76F0", "shield"),
        (("viber",), "#7360F2", "phone"),
        (("github",), "#24292F", "code"),
        (("echo",), "#7C6CF2", "chip"),
    )
    colour, glyph = "#64748B", "bell"
    for aliases, candidate, symbol in brands:
        if any(alias in key for alias in aliases):
            colour, glyph = candidate, symbol
            break
    r = max(7.0, size * 0.48)
    canvas.circle(cx, cy, r, fade(colour, alpha))
    icon(canvas, glyph, cx, cy, size * 0.72, fade("#FFFFFF", alpha))



_measurer = None


class _GdiMeasurer:
    """Real text advances from the font Windows actually draws with.

    The estimate above is fine for laying out a label, but a caret has to land
    exactly where the last glyph ends, and guessing there drifts a little with
    every character typed.
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        self.gdi32 = ctypes.WinDLL("gdi32")
        self.gdi32.CreateCompatibleDC.restype = wintypes.HDC
        self.gdi32.CreateFontW.restype = wintypes.HFONT
        self.gdi32.SelectObject.restype = wintypes.HGDIOBJ
        self.dc = self.gdi32.CreateCompatibleDC(None)
        if not self.dc:
            raise OSError("no device context")
        self.fonts = {}

    def _font(self, pixels: int, bold: bool, family: str):
        key = (pixels, bold, family)
        font = self.fonts.get(key)
        if font is None:
            font = self.gdi32.CreateFontW(
                -pixels, 0, 0, 0, 600 if bold else 400, 0, 0, 0, 1, 0, 0, 5, 0, family)
            if not font:
                raise OSError("no font")
            self.fonts[key] = font
        return font

    def width(self, text: str, size: float, bold: bool, scale: float,
              family: str) -> float:
        pixels = max(1, int(round(size * max(1.0, scale))))
        font = self._font(pixels, bold, family)
        previous = self.gdi32.SelectObject(self.dc, font)
        extent = self.wintypes.SIZE()
        ok = self.gdi32.GetTextExtentPoint32W(self.dc, text, len(text),
                                              self.ctypes.byref(extent))
        self.gdi32.SelectObject(self.dc, previous)
        if not ok:
            raise OSError("no extent")
        return float(extent.cx) / max(1.0, scale)


def measure_text(value: str, size: float, bold: bool = False, scale: float = 1.0,
                 family: str = "Segoe UI") -> float:
    """How wide the host will draw this string, in the same units as `size`."""
    text = str(value)
    if not text:
        return 0.0
    global _measurer
    if _measurer is None:
        try:
            _measurer = _GdiMeasurer()
        except Exception:                      # not Windows, or no GDI
            _measurer = False
    if _measurer:
        try:
            return _measurer.width(text, size, bold, scale, family or "Segoe UI")
        except Exception:
            pass
    return text_width(text, size, bold)


def text_width(value: str, size: float, bold: bool = False) -> float:
    """A generous estimate of rendered width: Python has no font metrics."""
    total = 0.0
    for ch in str(value):
        if ch in "ilI.,:;'|!()[] ":
            total += 0.32
        elif ch in "MW@%":
            total += 0.90
        elif ord(ch) >= 0x2E80:          # CJK, emoji and friends are square
            total += 1.05
        elif ch.isupper():
            total += 0.68
        else:
            total += 0.55
    return total * size * (1.06 if bold else 1.0)
