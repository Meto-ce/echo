"""
Themes are JSON files in themes/. Data, not code.

Drop a file in themes/ and it shows up in the settings list within a second (the
folder is watched). Every colour the notch uses comes from here, so a theme can
restyle the whole app without touching Python.

    {
      "name": "Aurora",
      "mode": "dark",                 dark | light (decides shadows and contrast)
      "extends": "midnight",          optional: start from another theme and override
      "surface": "#05070B",           the notch itself
      "panel": "#0B1018",             bubbles and cards
      "text": "#E8F0FF",  "muted": "#8296B2",  "border": "#1B2736",
      "accent": "#6EB4FF", "accent2": "#B28CFF",     accent2 pairs with accent in gradients
      "gradient": ["#6EB4FF", "#B28CFF"],            optional, defaults to accent -> accent2
      "glow": 0.6,                    0..1, how much the eyes and the active tab glow
      "radius": 26,
      "font": "Segoe UI",             one family, or a list in order of preference
      "states": {"IDLE": "#..", "ATTENTION": "..", "LISTENING": "..", "THINKING": "..",
                 "SPEAKING": "..", "ALERT": ".."}
    }

Anything missing falls back to a safe value, and a colour that does not parse is
replaced instead of crashing: the settings page lists what was wrong.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from PySide6.QtGui import QColor, QFont
from core import paths

FALLBACK: dict[str, Any] = {
    "name": "Midnight",
    "mode": "dark",
    "surface": "#05070B",
    "surface_alpha": 246,
    "panel": "#0B1018",
    "panel_alpha": 240,
    "text": "#E8F0FF",
    "muted": "#8296B2",
    "accent": "#6EB4FF",
    "accent2": "#B28CFF",
    "border": "#1B2736",
    "radius": 26,
    "glow": 0.6,
    "font": "Segoe UI",
    "mono": "Consolas",
    "states": {
        "IDLE": "#6EB4FF",
        "ATTENTION": "#96E1FF",
        "LISTENING": "#78FFB4",
        "THINKING": "#C8A0FF",
        "SPEAKING": "#FFD282",
        "ALERT": "#FF6E6E",
    },
    "good": "#5BD68A",
    "warn": "#FFC857",
    "bad": "#FF6B6B",
}

COLOR_KEYS = ("surface", "panel", "text", "muted", "accent", "accent2", "border", "good", "warn", "bad")

# Always appended, so Arabic and Latin both render even when the theme's own font lacks glyphs.
FONT_TAIL = ("Segoe UI Variable Text", "Segoe UI", "Tahoma", "Noto Sans Arabic", "Noto Sans",
             "DejaVu Sans", "Arial")

_HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def parse_color(value: Any) -> str | None:
    """'#6EB4FF' -> '#6EB4FF'; anything that is not a colour -> None."""
    if not isinstance(value, str):
        return None
    match = _HEX.match(value.strip())
    if not match:
        return None
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return "#" + digits.upper()


def rgba(hex_color: str, alpha: int) -> str:
    """'#6EB4FF' + 200 -> 'rgba(110,180,255,200)' for Qt stylesheets."""
    value = (parse_color(hex_color) or "#FFFFFF").lstrip("#")[:6]
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return f"rgba({r},{g},{b},{max(0, min(255, int(alpha)))})"


def qcolor(hex_color: str, alpha: int | None = None) -> QColor:
    colour = QColor(parse_color(hex_color) or "#FFFFFF")
    if alpha is not None:
        colour.setAlpha(max(0, min(255, int(alpha))))
    return colour


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def luminance(colour: QColor) -> float:
    def channel(v: int) -> float:
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(colour.red()) + 0.7152 * channel(colour.green()) + 0.0722 * channel(colour.blue())


class Theme:
    """One theme: plain values with safe defaults for anything missing."""

    def __init__(self, data: dict[str, Any], theme_id: str = "midnight") -> None:
        self.id = theme_id
        self.problems: list[str] = []
        merged = json.loads(json.dumps(FALLBACK))
        for key, value in (data or {}).items():
            if value is None:
                continue
            if key == "states" and isinstance(value, dict):
                merged["states"].update(value)
            else:
                merged[key] = value
        self.data = merged

        for key in COLOR_KEYS:
            fixed = parse_color(merged.get(key))
            if fixed is None:
                self.problems.append(f"{key}: «{merged.get(key)}» مش لون صالح")
                fixed = parse_color(FALLBACK[key]) or "#FFFFFF"
            merged[key] = fixed
        states = {}
        for name, fallback in FALLBACK["states"].items():
            fixed = parse_color(merged["states"].get(name))
            if fixed is None:
                if name in merged["states"]:
                    self.problems.append(f"states.{name}: لون غير صالح")
                fixed = parse_color(fallback) or merged["accent"]
            states[name] = fixed
        merged["states"] = states

        self.name = str(merged.get("name") or theme_id.title())
        self.mode = "light" if str(merged.get("mode", "dark")).lower() == "light" else "dark"
        self.surface = merged["surface"]
        self.surface_alpha = self._int(merged.get("surface_alpha"), 246, 60, 255)
        self.panel = merged["panel"]
        self.panel_alpha = self._int(merged.get("panel_alpha"), 240, 60, 255)
        self.text = merged["text"]
        self.muted = merged["muted"]
        self.accent = merged["accent"]
        self.accent2 = merged["accent2"]
        self.border = merged["border"]
        self.good, self.warn, self.bad = merged["good"], merged["warn"], merged["bad"]
        self.radius = self._int(merged.get("radius"), 26, 4, 60)
        self.glow = max(0.0, min(1.0, float(merged.get("glow", 0.6) or 0.0)))
        self.states = states

        stops = merged.get("gradient")
        parsed = [parse_color(c) for c in stops] if isinstance(stops, list) else []
        parsed = [c for c in parsed if c]
        self.gradient = parsed[:3] if len(parsed) >= 2 else [self.accent, self.accent2]

        families = merged.get("font") or FALLBACK["font"]
        self.families = [str(f) for f in (families if isinstance(families, list) else [families])]
        self.font = self.families[0]
        self.mono = str(merged.get("mono") or "Consolas")
        self.dark = self.mode == "dark"
        self.on_accent = "#0A0C10" if luminance(QColor(self.accent)) > 0.38 else "#FFFFFF"

    @staticmethod
    def _int(value: Any, default: int, low: int, high: int) -> int:
        try:
            return max(low, min(high, int(value)))
        except (TypeError, ValueError):
            return default

    # -- colours ---------------------------------------------------------------
    def state(self, name: str) -> str:
        return str(self.states.get(name, self.accent))

    def q(self, key: str, alpha: int | None = None) -> QColor:
        """Any colour of the theme as a QColor: theme.q('accent', 80)."""
        return qcolor(getattr(self, key, None) or self.data.get(key) or "#FFFFFF", alpha)

    def tint(self, alpha: int) -> QColor:
        """The text colour at low opacity: a neutral overlay that works on dark and light."""
        return qcolor(self.text, alpha)

    def color(self, key: str, default: str = "#FFFFFF") -> str:
        return str(self.data.get(key, default))

    # -- fonts -----------------------------------------------------------------
    def qfont(self, size: float = 9.5, weight: int | None = None, mono: bool = False) -> QFont:
        font = QFont()
        families = [self.mono] if mono else list(self.families)
        font.setFamilies(families + [f for f in FONT_TAIL if f not in families])
        font.setPointSizeF(float(size))
        font.setStyleStrategy(QFont.PreferAntialias)
        if weight is not None:
            font.setWeight(QFont.Weight(weight))
        return font

    # -- stylesheet ------------------------------------------------------------
    def qss(self) -> str:
        """Base stylesheet for the widgets that live inside the notch and the bubbles."""
        fam = ", ".join(f'"{f}"' for f in self.families + list(FONT_TAIL))
        return f"""
        QWidget {{ color: {self.text}; font-family: {fam}; }}
        QLabel {{ background: transparent; }}
        QToolTip {{
            background: {self.panel}; color: {self.text}; border: 1px solid {self.border};
            padding: 4px 8px; border-radius: 6px;
        }}
        QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: {rgba(self.muted, 80)}; border-radius: 3px; min-height: 28px; }}
        QScrollBar::handle:vertical:hover {{ background: {rgba(self.muted, 140)}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        QLineEdit, QPlainTextEdit {{
            background: {rgba(self.text, 14)}; border: 1px solid {rgba(self.text, 22)};
            border-radius: 10px; padding: 7px 11px; color: {self.text};
            selection-background-color: {rgba(self.accent, 130)};
        }}
        QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {rgba(self.accent, 200)}; }}
        QComboBox {{
            background: {rgba(self.text, 14)}; border: 1px solid {rgba(self.text, 22)};
            border-radius: 9px; padding: 6px 10px; color: {self.text};
        }}
        QComboBox:hover {{ border: 1px solid {rgba(self.accent, 150)}; }}
        QComboBox::drop-down {{ border: none; width: 22px; }}
        QComboBox QAbstractItemView {{
            background: {self.panel}; color: {self.text}; outline: none;
            selection-background-color: {rgba(self.accent, 90)}; border: 1px solid {self.border};
        }}
        QSpinBox, QDoubleSpinBox {{
            background: {rgba(self.text, 14)}; border: 1px solid {rgba(self.text, 22)};
            border-radius: 9px; padding: 5px 8px; color: {self.text};
        }}
        QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {rgba(self.accent, 200)}; }}
        QSlider::groove:horizontal {{ height: 4px; background: {rgba(self.text, 30)}; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: {self.accent}; border-radius: 2px; }}
        QSlider::handle:horizontal {{
            background: {self.text}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
        }}
        QPushButton {{
            background: {rgba(self.text, 14)}; border: 1px solid {rgba(self.text, 20)};
            border-radius: 10px; padding: 7px 16px; color: {self.text};
        }}
        QPushButton:hover {{ background: {rgba(self.accent, 55)}; border-color: {rgba(self.accent, 120)}; }}
        QPushButton:pressed {{ background: {rgba(self.accent, 90)}; }}
        QPushButton:disabled {{ color: {rgba(self.muted, 140)}; background: {rgba(self.text, 8)}; }}
        QPushButton#primary {{
            background: {self.accent}; color: {self.on_accent}; border: none; font-weight: 600;
        }}
        QPushButton#primary:hover {{ background: {self.accent2}; }}
        QMenu {{
            background: {self.panel}; color: {self.text}; border: 1px solid {self.border};
            border-radius: 10px; padding: 6px;
        }}
        QMenu::item {{ padding: 7px 22px 7px 14px; border-radius: 6px; }}
        QMenu::item:selected {{ background: {rgba(self.accent, 70)}; }}
        QMenu::separator {{ height: 1px; background: {self.border}; margin: 5px 8px; }}
        """


class Themes:
    """Every theme file found on disk, keyed by file stem. Watches the folder."""

    def __init__(self, root) -> None:
        self.dir = paths.content("themes", root)
        self.items: dict[str, Theme] = {}
        self._raw: dict[str, dict] = {}
        self._watcher = None

    # -- loading ---------------------------------------------------------------
    def load(self) -> dict[str, Theme]:
        self._raw = {}
        self.items = {}
        if self.dir.is_dir():
            for path in sorted(self.dir.glob("*.json")):
                try:
                    with path.open(encoding="utf-8") as handle:
                        data = json.load(handle)
                    if not isinstance(data, dict):
                        raise ValueError("الملف لازم يبقى object")
                    self._raw[path.stem] = data
                except Exception as error:
                    print(f"[theme] skip {path.name}: {error}")
        for theme_id in self._raw:
            self.items[theme_id] = Theme(self._resolve(theme_id), theme_id)
        if not self.items:
            self.items["midnight"] = Theme({}, "midnight")
        return self.items

    def _resolve(self, theme_id: str, seen: tuple[str, ...] = ()) -> dict[str, Any]:
        """A theme with its `extends` chain applied (cycles are cut)."""
        data = dict(self._raw.get(theme_id, {}))
        parent = data.get("extends")
        if parent and parent in self._raw and parent not in seen and parent != theme_id:
            base = self._resolve(parent, seen + (theme_id,))
            states = dict(base.get("states") or {})
            states.update(data.get("states") or {})
            base.update({k: v for k, v in data.items() if k != "states"})
            base["states"] = states
            return base
        return data

    def reload(self) -> bool:
        before = {k: json.dumps(v, sort_keys=True) for k, v in self._raw.items()}
        self.load()
        after = {k: json.dumps(v, sort_keys=True) for k, v in self._raw.items()}
        return before != after

    def watch(self, callback) -> None:
        """Call `callback()` shortly after any file in themes/ changes."""
        try:
            from PySide6.QtCore import QFileSystemWatcher, QTimer
        except Exception:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return                              # nothing to watch if it cannot be made
        self._watcher = QFileSystemWatcher([str(self.dir)])
        for path in self.dir.glob("*.json"):
            self._watcher.addPath(str(path))
        timer = QTimer(self._watcher)
        timer.setSingleShot(True)
        timer.setInterval(350)

        def fire() -> None:
            for path in self.dir.glob("*.json"):
                if str(path) not in self._watcher.files():
                    self._watcher.addPath(str(path))
            if self.reload():
                callback()

        timer.timeout.connect(fire)
        self._watcher.directoryChanged.connect(lambda _p: timer.start())
        self._watcher.fileChanged.connect(lambda _p: timer.start())

    # -- access ----------------------------------------------------------------
    def ids(self) -> list[str]:
        if not self.items:
            self.load()
        return list(self.items)

    def get(self, name: str | None) -> Theme:
        if not self.items:
            self.load()
        if name and name in self.items:
            return self.items[name]
        if name:
            for theme in self.items.values():              # allow matching by display name
                if theme.name.lower() == str(name).lower():
                    return theme
        return self.items.get("midnight") or next(iter(self.items.values()))

    def label(self, theme_id: str) -> str:
        theme = self.items.get(theme_id)
        return theme.name if theme else theme_id

    def problems(self) -> dict[str, list[str]]:
        return {tid: theme.problems for tid, theme in self.items.items() if theme.problems}

    # -- importing -------------------------------------------------------------
    def import_file(self, source) -> tuple[bool, str]:
        """Copy a theme JSON into themes/ after checking it really is one."""
        source = Path(source)
        try:
            with source.open(encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception as error:
            return False, f"مش قادر أقرا الملف: {error}"
        if not isinstance(data, dict) or not any(k in data for k in ("surface", "accent", "text", "extends")):
            return False, "الملف ده مش شكل ثيم (مفيهوش ألوان)."
        stem = re.sub(r"[^\w\-]+", "_", source.stem, flags=re.UNICODE).strip("_") or "theme"
        target = self.dir / f"{stem}.json"
        n = 2
        while target.exists():
            target = self.dir / f"{stem}_{n}.json"
            n += 1
        self.dir.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        self.load()
        return True, target.stem
