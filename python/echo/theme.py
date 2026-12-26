"""Themes: a theme is a JSON file of colour tokens plus a few shape defaults."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT = {
    "name": "Midnight",
    "bg": "#0B0E14",
    "bg_alt": "#11151F",
    "card": "#161B26",
    "card_alt": "#1D2330",
    "line": "#242B3A",
    "text": "#F2F4F8",
    "muted": "#8B93A7",
    "accent": "#4C8DFF",
    "accent_alt": "#8B5CF6",
    "radius": 26,
    "ear": 10,
}

# Keys a theme file may set. Anything missing falls back to DEFAULT.
TOKENS = tuple(DEFAULT.keys())


class Theme:
    def __init__(self, data: dict | None = None, path: Path | None = None) -> None:
        self.data = dict(DEFAULT)
        if data:
            self.data.update({k: v for k, v in data.items() if k in TOKENS or k == "name"})
        self.path = path

    @property
    def name(self) -> str:
        return str(self.data.get("name", "Theme"))

    def color(self, token: str, fallback: str = "#ffffff") -> str:
        value = self.data.get(token)
        if isinstance(value, str):
            return value
        return self.data.get(fallback, fallback)

    def number(self, token: str, fallback: float) -> float:
        value = self.data.get(token)
        return float(value) if isinstance(value, (int, float)) else fallback

    def with_accent(self, accent: str) -> "Theme":
        clone = Theme(self.data, self.path)
        clone.data["accent"] = accent
        return clone

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Theme {self.name}>"


def load_themes(folder: Path) -> list:
    """Every *.json in the theme folder, sorted by name, always at least one."""
    themes = []
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            try:
                themes.append(Theme(json.loads(path.read_text(encoding="utf-8")), path))
            except (json.JSONDecodeError, OSError):
                continue
    if not themes:
        themes.append(Theme())
    return themes
