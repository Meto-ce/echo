"""Loads config/settings.json and hands out plain dicts. No global state."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from core import paths

# where echo writes (its own folder when that accepts a write, else %LOCALAPPDATA%\echo).
# core/paths.py is the only place that decides this.
ROOT = paths.app_root()
SETTINGS_PATH = ROOT / "config" / "settings.json"

# Every key the app reads, with the value it falls back to. A settings.json
# from an older version still runs: anything missing is filled in from here.
DEFAULTS: dict[str, Any] = {
    "app": {"name": "echo", "always_on_top": True, "startup": False},
    "ui": {
        "theme": "midnight",
        "language": "ar",
        "celebrate": True,
        "mood_clock": True,
        "closed_view": "eyes",
        "media_takeover": True,
        "shape": "attached",
        "closed": {"width": 120, "height": 36, "radius": 18},
        "attention": {"width": 168, "height": 40, "radius": 20},
        "open": {"width": 600, "height": 372, "radius": 26},
        "animation": {"duration_ms": 240},
        "colors": {"surface_alpha": 246},
        "media": {"poll_ms": 2000, "waveform_when_idle": True, "show_title": False, "album_art": True},
        "eyes": {"width": 9, "height": 17, "gap": 12, "blink_min_s": 2.8, "blink_max_s": 6.5,
                 "sleep_after_minutes": 8, "sleep_after_leave_s": 30, "night_only": True,
                 "night_start_hour": 23, "night_end_hour": 6,
                 "follow_cursor": True, "show_mood": True},
        "peek": {"enabled": True, "duration_ms": 3200},
        "screen": 0,
        "hotkey": "ctrl+alt+e",
        "tray": True,
        "sounds": False,
        "close_on_blur": True,
        "system": {"show": ["wifi", "bluetooth", "volume", "brightness"], "poll_ms": 2500},
    },
    "ai": {"enabled": True, "provider": "notrack", "timeout": 30,
           "system_prompt": "", "providers": {}},
    "conditional": {"enabled": True, "rules": []},
    "skills": {"enabled": True, "auto_approve": [], "ask_before": []},
    "senses": {"media": True, "idle_seconds": 60},
    "memory": {"enabled": True, "match_threshold": 0.72, "min_count": 1, "learn_from_mock": True},
    "speakers": {"default": "echo", "allow_switch": True},
    "inference": {"enabled": True, "min_coverage": 0.3, "min_match": 0.45},
    "generation": {"enabled": True, "min_score": 0.35},
    "learning": {"auto_grow": False, "batch": 4, "interval_minutes": 20, "feedback": True},
    "performance": {"stall_watch": True},
    "selftune": {"enabled": True, "auto": True},
    "search": {"enabled": True, "auto": True, "limit": 8, "timeout": 8,
               "engines": ["ddg", "bing", "wikipedia", "instant"], "history": True, "ai_summary": False},
    "updates": {"enabled": True, "repo": "Meto-ce/echo", "check_on_start": False, "channel": "stable",
                "interval_hours": 0, "skip_version": "", "backup_before": True},
    "notifications": {"enabled": True, "duration_ms": 4200, "windows": True,
                      "muted_apps": [], "dnd": False, "dnd_schedule": False, "dnd_from": "23:00", "dnd_to": "07:00", "show_body": True},
    "sensors": {
        "microphone": {"enabled": False, "model": "models/vosk", "models": {}, "device": None, "auto_send": True,
                       "wake_word": False, "wake_words": ["ايكو", "echo"], "conversation": True, "muted": False, "language": "ar", "min_confidence": 0.0},
        "speech": {"speak_replies": False},
        "camera": {"enabled": False, "index": 0, "look_at_user": True, "greet": True, "mimic": True, "fps": 8,
                   "backend": "auto", "width": 640, "height": 480, "mirror": True,
                   "tracker": "auto", "absent_after_s": 4.0, "pause_when_idle": True},
        "biometric": {"enabled": False},
    },
}


def _merge(base: dict, override: dict) -> dict:
    """Deep merge: the file wins, anything it does not mention comes from DEFAULTS."""
    merged = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load(path: Path | None = None) -> dict[str, Any]:
    target = Path(path) if path else SETTINGS_PATH
    if not target.exists():
        return copy.deepcopy(DEFAULTS)                 # first run: the defaults are the settings
    try:
        with target.open(encoding="utf-8") as handle:
            stored = json.load(handle)
    except json.JSONDecodeError as error:
        # a hand edit went wrong: keep the broken file for the person, run on defaults
        broken = target.with_suffix(".json.bad")
        try:
            target.replace(broken)
        except OSError:
            pass
        print(f"[config] {target.name} is not valid JSON ({error}); moved to {broken.name}, using defaults")
        return copy.deepcopy(DEFAULTS)
    return _merge(DEFAULTS, stored if isinstance(stored, dict) else {})


def get(settings: dict[str, Any], dotted: str, default: Any = None) -> Any:
    node: Any = settings
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def save(settings: dict[str, Any], path: Path | None = None) -> None:
    """Write settings back to disk, keeping the file readable by hand."""
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(settings, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    tmp.replace(target)
