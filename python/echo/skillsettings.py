"""Settings that belong to one skill.

A skill that wants settings ships a ``settings.json`` next to its manifest: a
small schema the manager draws (toggles, choices, sliders), plus a place for the
values. The values are the user's, so they live in ``data/skill-settings.json``,
never in the skill folder: replacing a skill with a new version keeps them, and
an uninstall can leave them alone.
"""
from __future__ import annotations

import json
from pathlib import Path


class SkillSettings:
    def __init__(self, path) -> None:
        self.path = Path(path)
        self.values = {}
        self._load()

    def _load(self) -> None:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            self.values = {str(k): dict(v) for k, v in stored.items() if isinstance(v, dict)}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.values, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
        except OSError:
            pass

    def all(self, skill_id: str) -> dict:
        return dict(self.values.get(str(skill_id), {}))

    def get(self, skill_id: str, key: str, default=None):
        return self.values.get(str(skill_id), {}).get(str(key), default)

    def set(self, skill_id: str, key: str, value) -> None:
        self.values.setdefault(str(skill_id), {})[str(key)] = value
        self.save()

    def forget(self, skill_id: str) -> None:
        self.values.pop(str(skill_id), None)
        self.save()


class SkillSettingsView:
    """What a skill gets from ``ctx.skill_settings("voice")``."""

    def __init__(self, store: SkillSettings, skill_id: str) -> None:
        self._store = store
        self._id = str(skill_id)

    def get(self, key: str, default=None):
        return self._store.get(self._id, key, default)

    def set(self, key: str, value) -> None:
        self._store.set(self._id, key, value)

    def all(self) -> dict:
        return self._store.all(self._id)


def read_schema(folder: Path) -> dict:
    """The settings page a skill describes, or an empty dict."""
    path = Path(folder) / "settings.json"
    if not path.is_file():
        return {}
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return schema if isinstance(schema, dict) else {}


def field_defaults(schema: dict) -> dict:
    return {str(field.get("key")): field.get("default")
            for field in schema.get("fields") or [] if isinstance(field, dict) and field.get("key")}
