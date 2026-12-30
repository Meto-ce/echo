"""echo in one document: what it can do here, and the rules it follows.

An Instinct that has never seen echo can read this and drive it: the block
protocol, the tiers, the confirm words, every capability with its parameters,
every command he can type, and every setting echo has. It is written from the
live catalogue and the live settings, so it cannot drift away from what runs.

    from echo import definition
    definition.build(notch)     -> the document, as a dict
    definition.write(notch)     -> the same, saved to data/definition.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import autonomy, commands as commands_module, hands as hands_module
from . import settings as settings_module
from .mock import meaning as meaning_module

PROTOCOL = "echo-blocks/1"
FILE_NAME = "definition.json"


def _skill_settings(root: Path) -> dict:
    """Every skill's own settings page, as it declares it."""
    pages = {}
    skills = root / "skills"
    if not skills.is_dir():
        return pages
    for folder in sorted(skills.iterdir()):
        path = folder / "settings.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        pages[folder.name] = {"title": str(data.get("title") or ""),
                              "subtitle": str(data.get("subtitle") or ""),
                              "fields": data.get("fields") or [],
                              "models": bool(data.get("models"))}
    return pages


def _commands() -> list:
    rows = []
    for command in commands_module.CATALOGUE:
        rows.append({"id": command.ident, "tier": command.tier, "skill": command.skill,
                     "summary": command.summary, "phrases": list(command.phrases),
                     "usage": command.usage, "gated": command.gate is not None,
                     "threaded": bool(command.threaded)})
    return rows


def _capabilities(notch) -> dict:
    skill = getattr(notch, "by_id", {}).get("control")
    control = getattr(skill, "instance", None) if skill is not None else None
    if control is None:
        return {}
    try:
        return dict(control.catalogue().get("capabilities") or {})
    except Exception:                                     # noqa: BLE001 - never break a call
        return {}


def _review_count(notch) -> int:
    service = getattr(notch, "mock", None)
    review = getattr(service, "review", None)
    try:
        return int(review.count()) if review is not None else 0
    except Exception:                                      # noqa: BLE001
        return 0


def build(notch) -> dict:
    """The whole of echo, from the things that actually run."""
    capabilities = _capabilities(notch)
    return {
        "app": {"name": "echo", "version": str(getattr(notch, "version", "")),
                "protocol": PROTOCOL, "platform": sys.platform},
        "blocks": {
            "fence": "```echo",
            "shape": {"steps": [{"op": "control", "cap": "files.list", "path": "python"}]},
            "legacy_ops": dict(hands_module.LEGACY),
            "limits": {"steps_per_message": int(getattr(notch.hands, "budget", hands_module.MAX_STEPS)),
                       "blocks_per_message": hands_module.MAX_BLOCKS,
                       "body_bytes": hands_module.MAX_BODY,
                       "output_chars": hands_module.OUT_LIMIT,
                       "turn_seconds": int(getattr(notch.hands, "window", hands_module.TURN_SECONDS))},
            "when_it_runs": ("only in a reply to a message he wrote - from the notch or the app - "
                             "and never in a reply to echo's own line"),
        },
        "tiers": {
            "read": "runs at once, changes nothing",
            "control": "runs at once, changes something he can see",
            "confirm": "waits until he writes the confirm word",
        },
        "levels": [{"id": mode,
                    "steps": autonomy.BUDGET[mode],
                    "window": autonomy.WINDOW[mode],
                    "runs_unasked": sorted({"ask": set(), "auto": autonomy.AUTO,
                                            "full": autonomy.FULL}[mode])}
                   for mode in autonomy.MODES],
        "confirm": {"words": sorted(commands_module.CONFIRM_WORDS),
                    "cancel": sorted(commands_module.CANCEL_WORDS),
                    "remote": "تأكيد <رقم>",
                    "seconds": commands_module.CONFIRM_SECONDS},
        "understanding": {
            "engine": "offline (echo.mock)",
            "thresholds": {"run": meaning_module.EXECUTE, "ask": meaning_module.REVIEW},
            "rule": ("a reading at or above run executes; between ask and run it becomes one "
                     "question in the thread; below ask the sentence is not mock's to answer"),
            "answers": {"yes": sorted(__import__("echo.mock.review", fromlist=["YES"]).YES),
                        "no": sorted(__import__("echo.mock.review", fromlist=["NO"]).NO)},
            "never_asks_about": ["confirm-tier capabilities"],
            "review_pending": _review_count(notch),
        },
        "capabilities": capabilities,
        "commands": _commands(),
        "settings": {"core": dict(settings_module.DEFAULTS), "skills": _skill_settings(notch.root)},
        "safety": {
            "confirms_at_every_level": ["files.delete", "shell.run", "python.run", "power.*"],
            "never_runs_from_an_echo_line": True,
            "secrets": "paths that look like secrets are never touched by an unasked step",
        },
    }


def summary(document: dict) -> str:
    """One line for the thread: what the document holds."""
    return (f"{len(document.get('capabilities') or {})} إمكانية، "
            f"{len(document.get('commands') or [])} أمر، "
            f"{len((document.get('settings') or {}).get('skills') or {})} صفحة إعدادات")


def write(notch) -> Path:
    """Save the document into the data folder, where anything can read it."""
    document = build(notch)
    path = Path(notch.data_dir) / FILE_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        return path
    return path
