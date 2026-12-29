"""Frame builder.

A frame is a flat list of drawing operations the C++ renderer understands, plus
the click regions that go with it. Nothing here touches Windows: the canvas is
pure data, which is what makes it testable off-machine.
"""
from __future__ import annotations

import re
from functools import lru_cache

from . import icons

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


@lru_cache(maxsize=4096)
def _css_cached(color) -> str:
    """Normalise any accepted colour into the '#rrggbbaa' the host parses."""
    r, g, b, a = parse_color(color)
    return "#{:02x}{:02x}{:02x}{:02x}".format(
        int(round(r * 255)), int(round(g * 255)), int(round(b * 255)), int(round(a * 255))
    )


def css(color) -> str:
    """Normalise any accepted colour into the '#rrggbbaa' the host parses."""
    try:
        return _css_cached(color)
    except TypeError:                      # an unhashable list
        return _css_cached(tuple(color))


@lru_cache(maxsize=8192)
def _faded(color, alpha255: int) -> str:
    r, g, b, a = parse_color(color)
    return css((r, g, b, _clamp(a * alpha255 / 255.0)))


def fade(color, alpha: float = 1.0) -> str:
    """Same colour with its alpha multiplied by `alpha`."""
    step = int(round(_clamp(alpha, 0.0, 4.0) * 255))
    try:
        return _faded(color, step)
    except TypeError:
        return _faded(tuple(color), step)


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

    def shape(self, x, y, w, h, top, bottom, fill, ear=0.0, smooth=True, fill_bottom="",
              border="", width=1.0):
        """The notch body or a floating card, with optional gradient and outline."""
        if w > 0 and h > 0:
            self.ops.append(["shape", _n(x), _n(y), _n(w), _n(h), _n(top), _n(bottom), _n(ear),
                             1 if smooth else 0, css(fill),
                             css(fill_bottom) if fill_bottom else "",
                             css(border) if border else "", _n(width)])
        return self

    def path(self, data, x, y, scale, color, width=0.0):
        """Vector data at (x, y); width 0 fills, anything else strokes."""
        if data and scale > 0:
            self.ops.append(["path", data, _n(x), _n(y), round(float(scale), 4), css(color),
                             _n(width)])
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
def icon(canvas: Canvas, name: str, cx: float, cy: float, size: float, color) -> None:
    """Draw one icon from the shared set, centred on (cx, cy)."""
    art = icons.lookup(name)
    if art is None:
        # Unknown skill/plugin icons still render as a deliberate monogram mark.
        r = size * 0.42
        label = str(name or "?").replace("-", "")[:1].upper() or "?"
        canvas.ring(cx, cy, r, color, max(1.2, size * 0.07))
        canvas.text(label, cx - size / 2, cy - size / 2, size, size,
                    max(7.0, size * 0.5), color, "center", True)
        return
    stroked, filled = art
    scale = size / 21.0
    x, y = cx - 12.0 * scale, cy - 12.0 * scale
    # One weight everywhere, but never thinner than a crisp pixel and a bit.
    weight = max(1.8, 1.3 / scale) if scale > 0 else 1.8
    if filled:
        canvas.path(filled, x, y, scale, color)
        if not stroked:
            canvas.path(filled, x, y, scale, color, 1.2)      # soften the points
    if stroked:
        canvas.path(stroked, x, y, scale, color, weight)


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


def rtl(value) -> bool:
    """True when the text reads right to left: Arabic, Hebrew, Persian, Urdu.

    The first letter decides, so a mostly-English line with an Arabic word in
    it still lays out from the left, the way it reads.
    """
    for ch in str(value or ""):
        if "\u0590" <= ch <= "\u08ff" or "\ufb1d" <= ch <= "\ufefc":
            return True
        if ch.isalpha():
            return False
    return False


def fit_text(value, width: float, size: float, bold: bool = False,
             family: str = "Segoe UI") -> str:
    """One line, cut where the host's own font would run out.

    Cuts at a word boundary when there is one, because half a word - and half
    an Arabic word in particular - reads as a mistake rather than a cut.
    """
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    if measure_text(text, size, bold, 1.0, family) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if measure_text(text[:middle] + "\u2026", size, bold, 1.0, family) <= width:
            low = middle
        else:
            high = middle - 1
    if low <= 0:
        return ""
    cut = text[:low]
    if " " in cut.rstrip():
        cut = cut.rstrip().rsplit(" ", 1)[0]
    return cut.rstrip() + "\u2026"


def cut_words(value, width: float, size: float, bold: bool = False,
              family: str = "Segoe UI") -> str:
    """As much of the text as fits at a word boundary, with no ellipsis.

    For drawings that fade their own ends: half a word reads as a mistake, and
    an ellipsis followed by a fade reads as a stutter.
    """
    text = " ".join(str(value or "").split())
    if not text or measure_text(text, size, bold, 1.0, family) <= width:
        return text
    words = text.split(" ")
    kept = ""
    for word in words:
        candidate = f"{kept} {word}" if kept else word
        if kept and measure_text(candidate, size, bold, 1.0, family) > width:
            break
        kept = candidate
    return kept or words[0]
