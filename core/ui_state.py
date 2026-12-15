"""What the notch remembers between runs: which section was open last."""
from __future__ import annotations

import json
from core import paths
from pathlib import Path

DEFAULTS = {"section": "chat", "shape": None, "theme": None}


def path(root) -> Path:
    return paths.user("data", root) / "ui_state.json"


def load(root) -> dict:
    state = dict(DEFAULTS)
    target = path(root)
    if target.exists():
        try:
            with target.open(encoding="utf-8") as handle:
                stored = json.load(handle)
            if isinstance(stored, dict):
                state.update(stored)
        except Exception as error:
            print(f"[ui_state] {error}")
    return state


def save(root, **changes) -> dict:
    state = load(root)
    state.update(changes)
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=1)
    return state
