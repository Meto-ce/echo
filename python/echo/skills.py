"""Skill loading.

A skill is a folder under ``skills/``:

    <id>/manifest.json   id, name, version, icon, entry, permissions
    <id>/view.json       the notch UI, compiled by echo.view
    <id>/script/main.py  the logic

``script/main.py`` may define any of:

    def create(ctx)          -> object (or return a dict of the hooks)
    def state(ctx)           -> dict      data the view binds to
    def action(ctx, id, x, y)-> bool      True when the click was used
    def tick(ctx, dt)        -> None
    def draw(ctx, canvas, box) -> None    optional: paint instead of using view.json
    def pill(ctx)            -> str       optional: a word in the closed notch
    def caption(ctx)         -> str       optional: a line under the closed player

Nothing is imported unless its manifest parses, and one broken skill can never
take the notch down: failures are caught, logged and shown as a stub.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import traceback
from pathlib import Path

from .icons import SKILL_ICONS
from .skillsettings import field_defaults, read_schema


class SkillError(Exception):
    pass


class Skill:
    def __init__(self, folder: Path, manifest: dict, enabled: bool = True,
                 builtin: bool = True) -> None:
        self.enabled = enabled
        self.builtin = builtin          # shipped with the app, not imported
        # A shipped skill starts as built-in and becomes official once its
        # signature checks out; Notch.mark_trust decides, and the badge follows.
        self.trust = {"kind": "built-in" if builtin else "unofficial", "reason": "", "key": ""}
        self.folder = folder
        self.manifest = manifest
        self.id = str(manifest.get("id") or folder.name)
        self.name = str(manifest.get("name") or self.id.title())
        self.icon = str(manifest.get("icon") or "circle")
        if builtin:
            self.icon = SKILL_ICONS.get((self.id, self.icon), self.icon)
        self.version = str(manifest.get("version") or "0.0.0")
        self.permissions = list(manifest.get("permissions") or [])
        self.hidden = bool(manifest.get("hidden"))     # runs, but has no tab of its own
        self.settings_schema = read_schema(folder)
        self.setting_defaults = field_defaults(self.settings_schema)
        self.view = {}
        self.module = None
        self.instance = None
        self.error = ""
        if not enabled:
            return                    # a disabled skill's code is never run
        self._load_view()
        self._load_script(manifest.get("entry") or "script/main.py")

    # -- loading ---------------------------------------------------------
    def _load_view(self) -> None:
        path = self.folder / "view.json"
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.view = data
        except (OSError, json.JSONDecodeError) as exc:
            self.error = f"view.json: {exc}"

    def _load_script(self, entry: str) -> None:
        path = self.folder / entry
        if not path.is_file():
            return
        module_name = f"echo_skill_{self.id}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                raise SkillError("cannot load " + str(path))
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            self.module = module
        except Exception:
            self.error = "script: " + traceback.format_exc(limit=3)

    def attach(self, ctx) -> None:
        if self.module is None or self.error:
            return
        try:
            factory = getattr(self.module, "create", None)
            self.instance = factory(ctx) if callable(factory) else self.module
            if isinstance(self.instance, dict):
                self.instance = _DictSkill(self.instance)
        except Exception:
            self.error = "create(): " + traceback.format_exc(limit=3)
            self.instance = None

    # -- hooks -----------------------------------------------------------
    def _call(self, name: str, *args, default=None):
        target = self.instance
        hook = getattr(target, name, None) if target is not None else None
        if not callable(hook):
            return default
        try:
            return hook(*args)
        except Exception:
            self.error = f"{name}(): " + traceback.format_exc(limit=3)
            return default

    def state(self, ctx) -> dict:
        value = self._call("state", ctx, default={})
        return value if isinstance(value, dict) else {}

    def drop(self, ctx, paths) -> bool:
        """Files dropped on the notch. True when the skill took them."""
        return bool(self._call("drop", ctx, list(paths), default=False))

    def wheel(self, ctx, direction: int) -> bool:
        """The wheel over an open skill: True when the skill used it."""
        return bool(self._call("wheel", ctx, direction, default=False))

    def height(self, ctx, width: float) -> float:
        """How tall the skill's own drawing wants to be; 0 leaves it to the panel."""
        try:
            return float(self._call("height", ctx, width, default=0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def tick(self, ctx, dt: float) -> None:
        self._call("tick", ctx, dt)

    def pill(self, ctx) -> str:
        """Short live text a skill wants shown in the closed notch."""
        return str(self._call("pill", ctx, default="") or "")

    def caption(self, ctx) -> str:
        """One line a skill wants under the closed notch's player.

        The notch grows a single row for it while there is something to say and
        goes back to its usual height when there is not, so a skill that has
        nothing here changes nothing.
        """
        return str(self._call("caption", ctx, default="") or "")

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        return bool(self._call("action", ctx, ident, x, y, default=False))

    def draw(self, ctx, canvas, box) -> bool:
        # The built-in notification skill keeps its signed logic package intact;
        # its presentation is owned by Echo core so it can use shared app marks
        # and remain consistent with the native notch toast.
        if self.id == "notifications" and self.instance is not None:
            try:
                from .notification_ui import draw_notification_skill
                return bool(draw_notification_skill(self.instance, ctx, canvas, box))
            except Exception:
                self.error = "draw(): " + traceback.format_exc(limit=3)
                return False
        hook = getattr(self.instance, "draw", None) if self.instance is not None else None
        if not callable(hook):
            return False
        try:
            hook(ctx, canvas, box)
            return True
        except Exception:
            self.error = "draw(): " + traceback.format_exc(limit=3)
            return False


class _DictSkill:
    """Adapts a plain dict of hooks returned by create()."""

    def __init__(self, hooks: dict) -> None:
        for name in ("state", "tick", "action", "draw", "pill", "caption", "height"):
            hook = hooks.get(name)
            if callable(hook):
                setattr(self, name, hook)


def discover(folders, ctx, disabled=(), order=(), keep=()) -> list:
    """Every skill in the folders, in the user's order, then manifest order.

    ``folders`` is one folder or a list: the first holds the skills that ship
    with the app, the rest hold what the user imported. A name found in more
    than one folder is taken from the first. ``keep`` holds already running
    skills: they are reused, so switching one skill on or off does not restart
    the others (a running timer keeps running).
    """
    skills = []
    if isinstance(folders, (str, Path)):
        folders = [folders]
    running = {s.folder: s for s in keep if s.enabled}
    seen = set()
    for index, folder in enumerate(folders):
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir()):
            if not entry.is_dir() or entry.name in seen:
                continue
            seen.add(entry.name)
            skill = _load_one(entry, index == 0, running, ctx, disabled)
            if skill is not None:
                skills.append(skill)

    rank = {name: index for index, name in enumerate(order)}

    def key(skill):
        try:
            declared = int(skill.manifest.get("order", 50))
        except (TypeError, ValueError):
            declared = 50
        return rank.get(skill.id, len(rank)), declared, skill.name.lower()

    skills.sort(key=key)
    return skills


def _load_one(entry: Path, builtin: bool, running, ctx, disabled):
    manifest_path = entry / "manifest.json"
    if not manifest_path.is_file():
        return None
    problem = ""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise SkillError("manifest is not an object")
    except (OSError, ValueError, SkillError) as exc:
        manifest = {"id": entry.name, "name": entry.name}
        problem = f"manifest.json: {exc}"
    enabled = str(manifest.get("id") or entry.name) not in disabled
    skill = running.get(entry) if enabled else None
    if skill is None:
        skill = Skill(entry, manifest, enabled and not problem, builtin)
        skill.enabled = enabled
        if problem:
            skill.error = problem
        elif enabled:
            skill.attach(ctx)
    return skill


TEMPLATE_SCRIPT = '''"""A starter skill. Edit this file, then press Reload in Settings > Skills."""


def create(ctx):
    return Skill()


class Skill:
    def __init__(self) -> None:
        self.count = 0

    def state(self, ctx) -> dict:
        return {"count": str(self.count)}

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        if ident != "add":
            return False
        self.count += 1
        return True
'''


def create_template(folder: Path) -> str:
    """Write a new working skill and return its id."""
    number = 1
    while (folder / f"my-skill-{number}").exists():
        number += 1
    name = f"my-skill-{number}"
    target = folder / name
    (target / "script").mkdir(parents=True)
    manifest = {"id": name, "name": f"My Skill {number}", "version": "0.1.0", "icon": "circle",
                "entry": "script/main.py", "order": 80, "permissions": []}
    view = {"type": "column", "gap": 10, "padding": 8, "children": [
        {"type": "text", "value": f"My Skill {number}", "size": 16, "weight": "bold"},
        {"type": "text", "value": "Clicked {{count}} times", "size": 12, "color": "muted"},
        {"type": "button", "id": "add", "label": "Click me", "width": 110, "size": 32,
         "radius": 8, "fill": "card"}]}
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (target / "view.json").write_text(json.dumps(view, indent=2), encoding="utf-8")
    (target / "script" / "main.py").write_text(TEMPLATE_SCRIPT, encoding="utf-8")
    return name
