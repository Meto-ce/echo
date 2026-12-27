"""Themes: a JSON file of colour tokens plus the shape the notch takes.

Only ``name`` is really needed. Every other token has a default, and the ones
that depend on the palette (text on the accent, the outline, the card shades)
are worked out from it when a file leaves them out, so a five-line theme still
looks finished. Files in ``data/themes/`` are the user's own: they survive
updates and replace a built-in theme of the same name.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

DEFAULT = {
    "name": "Midnight",
    "bg": "#0B0E14",
    "bg_to": "",              # set for a top-to-bottom gradient body
    "bg_alt": "#11151F",
    "card": "#161B26",
    "card_alt": "#1D2330",
    "line": "#242B3A",
    "text": "#F2F4F8",
    "muted": "#8B93A7",
    "accent": "#4C8DFF",
    "accent_alt": "#8B5CF6",
    "on_accent": "#FFFFFF",   # text and icons on top of the accent
    "danger": "#F87171",
    "success": "#34D399",
    "warning": "#FBBF24",
    "rim": "#FFFFFF1A",       # the hairline round the shape
    # -- shape and light
    "radius": 26,
    "ear": 10,
    "corner": "smooth",       # smooth (continuous curve) | round
    "glow": 0.5,              # 0..1, accent light around the notch
    "shadow": 0.5,            # 0..1
    "order": 50,
}

# Keys a theme file may set. Anything missing falls back to DEFAULT.
TOKENS = tuple(DEFAULT.keys())
COLOURS = tuple(k for k, v in DEFAULT.items()
                if k != "name" and isinstance(v, str) and k != "corner")


def _rgba(value: str):
    digits = value.lstrip("#")
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    if len(digits) == 6:
        digits += "ff"
    return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4, 6))


def _hex(rgba) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(v)))):02X}" for v in rgba)


def blend(a: str, b: str, t: float) -> str:
    return _hex([x + (y - x) * t for x, y in zip(_rgba(a), _rgba(b))])


def luminance(value: str) -> float:
    def channel(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in _rgba(value)[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def on_colour(background: str) -> str:
    """White or near-black, whichever reads better on `background`."""
    light = luminance(background)
    return "#FFFFFF" if 1.05 / (light + 0.05) >= 3.0 else "#0B0B0F"


class Theme:
    def __init__(self, data: dict | None = None, path: Path | None = None) -> None:
        given = {}
        for key, value in (data or {}).items():
            if key not in TOKENS:
                continue
            # A typo in a colour must not paint that part of the notch white.
            if key in COLOURS and not (isinstance(value, str) and _HEX.match(value)):
                continue
            given[key] = value
        self.data = dict(DEFAULT)
        self.data.update(given)
        self.given = frozenset(given)
        self.path = path
        self._derive()

    def _derive(self) -> None:
        d, given = self.data, self.given
        ink = d["text"]
        for key, amount in (("bg_alt", 0.04), ("card", 0.07), ("card_alt", 0.12), ("line", 0.17)):
            if key not in given and "bg" in given:
                d[key] = blend(d["bg"], ink, amount)
        if "on_accent" not in given:
            d["on_accent"] = on_colour(d["accent"])
        if "rim" not in given:
            d["rim"] = ink[:7] + "1C"

    @property
    def name(self) -> str:
        return str(self.data.get("name", "Theme"))

    @property
    def light(self) -> bool:
        return luminance(self.data["bg"]) > 0.4

    @property
    def smooth(self) -> bool:
        return self.data.get("corner") != "round"

    def color(self, token: str, fallback: str = "#ffffff") -> str:
        value = self.data.get(token)
        if isinstance(value, str) and value:
            return value
        return self.data.get(fallback, fallback)

    def number(self, token: str, fallback: float) -> float:
        value = self.data.get(token)
        return float(value) if isinstance(value, (int, float)) else fallback

    def with_accent(self, accent: str) -> "Theme":
        clone = self.copy()
        if _HEX.match(accent or ""):
            clone.data["accent"] = accent
            clone.data["on_accent"] = on_colour(accent)
        return clone

    def copy(self) -> "Theme":
        clone = Theme.__new__(Theme)
        clone.data, clone.given, clone.path = dict(self.data), self.given, self.path
        return clone

    def mixed(self, other: "Theme", t: float) -> "Theme":
        """Part of the way from this theme to `other`, for a soft change-over."""
        clone = other.copy()
        for key in COLOURS:
            a = self.data.get(key) or self.data.get("bg")
            b = other.data.get(key) or other.data.get("bg")
            if key == "bg_to" and not (self.data.get(key) or other.data.get(key)):
                continue
            clone.data[key] = blend(a, b, t)
        for key in ("radius", "ear", "glow", "shadow"):
            a, b = self.number(key, 0), other.number(key, 0)
            clone.data[key] = a + (b - a) * t
        return clone

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Theme {self.name}>"


def load_themes(folder: Path, extra: Path | None = None) -> list:
    """Built-in themes plus the user's own, in their declared order; never empty."""
    found = {}
    for source in (folder, extra):
        if source is None or not Path(source).is_dir():
            continue
        for path in sorted(Path(source).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict):
                    continue
                data.setdefault("name", path.stem.title())
                theme = Theme(data, path)
            except (ValueError, OSError):
                continue
            found[theme.name] = theme
    themes = sorted(found.values(), key=lambda t: (t.number("order", 50), t.name))
    return themes or [Theme()]
