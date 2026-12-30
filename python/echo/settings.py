"""Persisted user settings. Written atomically so a crash cannot truncate them."""
from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path

# Bumped when a default changes in a way an existing settings file should follow.
SCHEMA = 3

DEFAULTS = {
    "schema": SCHEMA,
    "theme": "Black",
    "accent": "",              # empty: use the theme's accent
    "collapsed_width": 236,
    "collapsed_height": 38,
    "expanded_width": 560,
    "expanded_height": 268,
    "notch_radius": 0,          # 0: follow the theme
    "ear": -1,                  # flare into the screen edge; -1: follow the theme
    "corner": "theme",          # theme | smooth | round
    "opacity": 1.0,
    "motion": "smooth",         # smooth | snappy | bouncy | reduced
    "hover_open": True,
    "click_open": True,
    "show_media_bars": True,
    "start_tab": "media",
    "mode": "island",            # notch: flush with the screen edge | island: floating pill
    "glow": True,               # accent light that reacts to state
    "clock_in_collapsed": False,   # the collapsed face shows the time instead of the eyes
    "peek_clock": True,          # clock bubble on the right while hovering
    "peek_date": True,           # date bubble on the left while hovering
    "clock_24h": True,
    "peek_extra": 120,           # how far the notch widens while hovering
    "compact_tabs": False,
    "skills": {},               # per-skill settings, keyed by skill id
    # -- who answers, and what echo may do with the screen
    "provider_chain": ["instinct", "echo", "mock"],
    "instinct_timeout": 90,
    "echo_timeout": 45,
    "remote_confirm": True,      # «تأكيد <code>» from the phone or web counts
    "input_pace": "human",       # human | instant
    "screen_confidence": 0.75,
    # -- full screen and games
    "fullscreen_mode": "edge",  # hide | edge (reveal at the top edge) | mini | show
    "game_mode": "auto",        # off | auto | on
    "game_action": "hide",      # hide | mini | show
    "game_apps": [],            # extra executables to treat as games
    # -- behaviour
    "idle_face": "eyes",        # eyes | clock | none
    "idle_fade": False,
    "badges": True,
    "notch_toasts": True,            # show a notification in the notch itself
    "sounds": True,
    "wheel_action": "volume",   # volume | tabs | off
    "date_language": "ar",      # ar | en
    "hover_delay": 0,           # ms before the hover peek
    "close_delay": 300,         # ms before closing after the pointer leaves
    # -- placement and performance
    "offset_x": 0,
    "offset_y": 0,
    "monitor": 0,               # 0: primary, 1..n: that display
    "fps_limit": 60,
    # -- windows notifications and quick replies
    "windows_notifications": True,   # read what other apps put in the notification centre
    "chat_url": "",                  # legacy OpenAI-compatible endpoint; chat uses notrack.ai
    "chat_key": "",                  # legacy
    "chat_model": "",                # notrack model identifier; C is the default
    # -- commands typed into the chat
    "commands": True,                # a chat line may be a command for echo
    "command_share": True,           # and the result goes back to Instinct
    "command_confirm_seconds": 45,   # how long a held command waits for "تأكيد"
    # -- Instinct's hands: a block in a reply that runs on this machine
    "agent_autonomy": "ask",       # ask | auto | full - see echo/autonomy.py
    "agent_full_ack": False,       # he read the warning and took full control as his own risk
    "agent_hands": True,             # a reply from Instinct may carry work for this PC
    "agent_hands_steps": 20,         # steps one message of his may run before asking again
    "agent_hands_seconds": 600,      # how long a turn stays open
    # -- the control skill: every capability on this machine, one file each
    "control": True,                 # a reply may name a capability from its catalogue
    # -- echo reaching Instinct, one message at a time
    "echo_reach": True,              # echo may send Instinct a message
    "echo_reach_auto": False,        # ... on its own, when it has nothing else
    "echo_reach_per_hour": 6,        # at most this many in an hour
    "echo_reach_gap": 90,            # and at least this many seconds apart
    "update_repo": "Meto-ce/echo",   # GitHub repo whose releases update this app
    "quick_replies": ["تمام", "هشوف وأرد عليك", "مشغول شوية، هكلمك بعدين", "أوكي"],
    # -- skills
    "disabled_skills": [],
    "skill_order": [],
}

# key: (low, high, step) for every number the settings window can change
NUMBERS = {
    "collapsed_width": (120, 500, 8),
    "collapsed_height": (28, 80, 2),
    "expanded_width": (420, 760, 20),
    "expanded_height": (220, 440, 12),
    "notch_radius": (0, 40, 1),
    "ear": (-1, 28, 1),
    "peek_extra": (40, 240, 20),
    "opacity": (0.3, 1.0, 0.05),
    "hover_delay": (0, 1000, 100),
    "close_delay": (300, 2000, 100),
    "offset_x": (-600, 600, 20),
    "offset_y": (0, 120, 4),
    "monitor": (0, 8, 1),
}

CHOICES = {
    "motion": ("smooth", "snappy", "bouncy", "reduced"),
    "corner": ("theme", "smooth", "round"),
    "mode": ("notch", "island"),
    "fullscreen_mode": ("hide", "edge", "mini", "show"),
    "game_mode": ("off", "auto", "on"),
    "game_action": ("hide", "mini", "show"),
    "idle_face": ("eyes", "clock", "none"),
    "wheel_action": ("volume", "tabs", "off"),
    "date_language": ("ar", "en"),
    "fps_limit": (30, 60),
}


class Settings:
    def __init__(self, path: Path) -> None:
        self.path = path
        # A deep copy: ``DEFAULTS["skills"]`` is a dict, and a shallow copy
        # would let one notch's skill state leak into the next one's.
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stored = {}
        if isinstance(stored, dict):
            for key, value in stored.items():
                if key == "skills" and isinstance(value, dict):
                    merged = dict(DEFAULTS["skills"])
                    merged.update(value)
                    self.data["skills"] = merged
                elif key in DEFAULTS:
                    self.data[key] = value
        try:
            previous = int(stored.get("schema", 1) or 1)
        except (AttributeError, TypeError, ValueError):
            previous = 1
        if previous < 2:
            # 1.5: the notch is black and Mac-shaped by default. An old settings
            # file would otherwise keep the previous theme and corner radius and
            # the new look would never appear.
            self.data["theme"] = DEFAULTS["theme"]
            self.data["notch_radius"] = 0
            self.data["schema"] = SCHEMA
        if isinstance(stored, dict) and "idle_face" not in stored and stored.get("clock_in_collapsed"):
            self.data["idle_face"] = "clock"
        self._sanitize()
        self.data["schema"] = SCHEMA
        if previous != SCHEMA or not isinstance(stored, dict):
            self.save()

    def _sanitize(self) -> None:
        """Keep malformed or hand-edited settings from breaking layout or the renderer."""
        for key, default in DEFAULTS.items():
            value = self.data.get(key)
            if isinstance(default, bool):
                if not isinstance(value, bool):
                    self.data[key] = default
            elif key in CHOICES:
                if value not in CHOICES[key]:
                    self.data[key] = default
            elif key in NUMBERS:
                low, high = NUMBERS[key][:2]
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    number = float(default)
                if number != number:          # NaN
                    number = float(default)
                self.data[key] = max(low, min(high, number))
            elif isinstance(default, list):
                self.data[key] = [str(v) for v in value] if isinstance(value, list) else []
            elif isinstance(default, str) and not isinstance(value, str):
                self.data[key] = default
        if not isinstance(self.data.get("skills"), dict):
            self.data["skills"] = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(self.path.parent),
                                             delete=False) as handle:
                json.dump(self.data, handle, indent=2, ensure_ascii=False)
                temp_name = handle.name
            os.replace(temp_name, self.path)
        except OSError:
            pass

    def export_to(self, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    def import_from(self, source: Path) -> bool:
        try:
            stored = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(stored, dict) or stored.get("format") not in (None, "echo-notch-settings"):
            return False
        self.data = copy.deepcopy(DEFAULTS)
        for key, value in stored.items():
            if key in DEFAULTS:
                self.data[key] = value
        self._sanitize()
        self.data["schema"] = SCHEMA
        self.save()
        return True

    def reset(self) -> None:
        self.data = copy.deepcopy(DEFAULTS)
        self.data["skills"] = {}
        self.save()

    # -- access ----------------------------------------------------------
    def get(self, key: str, fallback=None):
        return self.data.get(key, DEFAULTS.get(key, fallback))

    def set(self, key: str, value) -> None:
        if self.data.get(key) != value:
            self.data[key] = value
            self.save()

    def skill(self, skill_id: str, key: str, fallback=None):
        return self.data.setdefault("skills", {}).get(skill_id, {}).get(key, fallback)

    def set_skill(self, skill_id: str, key: str, value) -> None:
        bucket = self.data.setdefault("skills", {}).setdefault(skill_id, {})
        if bucket.get(key) != value:
            bucket[key] = value
            self.save()
