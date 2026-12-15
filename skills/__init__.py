"""
skills/__init__.py - finds every skill file and runs one by name, with approval rules applied.

A skill is a plain .py file in the skills folder. After an install that folder
sits next to echo.exe, so it stays readable and editable there, and a file
dropped into it later is loaded on the next start. A source run uses the same
folder (the package itself). The copy packed into the exe is only the fallback
for when the folder is missing.
"""
from __future__ import annotations

import importlib
import importlib.util
import pkgutil
import sys
from pathlib import Path
from typing import Any

from core import paths
from skills.base import CONTRACT, SkillContext


class SkillRegistry:
    def __init__(self, settings: dict[str, Any], root) -> None:
        self.settings = settings
        self.root = Path(root)
        self.folder = paths.content("skills", self.root)
        self.context = SkillContext(settings, root)
        self.skills = self._discover()
        policy = settings.get("skills", {})
        self.enabled = bool(policy.get("enabled", True))
        self.auto = set(policy.get("auto_approve", []))
        self.ask = set(policy.get("ask_before", []))

    # -- finding ---------------------------------------------------------------
    def _files(self) -> list[Path]:
        """The skill files in the folder, when it is there and holds any."""
        if not self.folder.is_dir():
            return []
        return sorted(path for path in self.folder.glob("*.py")
                      if not path.name.startswith("_") and path.name != "base.py")

    def _load(self, path: Path):
        """One file as a module, under a name that cannot collide with the package."""
        name = f"echo_skill_{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    def _discover(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for path in self._files():
            try:
                module = self._load(path)
            except Exception as error:                   # one bad file must not hide the others
                print(f"[skills] skip {path.name}: {error}")
                continue
            if module is not None and all(hasattr(module, name) for name in CONTRACT):
                found[module.NAME] = module
        if found:
            return found
        for info in pkgutil.iter_modules(__path__):          # noqa: F821
            if info.name.startswith("_") or info.name == "base":
                continue
            try:
                module = importlib.import_module(f"{__name__}.{info.name}")
            except Exception as error:
                print(f"[skills] skip {info.name}: {error}")
                continue
            if all(hasattr(module, name) for name in CONTRACT):
                found[module.NAME] = module
        return found

    # -- using -----------------------------------------------------------------
    def names(self) -> list[str]:
        return sorted(self.skills)

    def needs_approval(self, name: str) -> bool:
        if name in self.ask:
            return True
        return name not in self.auto

    def describe(self, name: str) -> str:
        module = self.skills.get(name)
        return str(getattr(module, "DESCRIPTION", name)) if module else name

    def run(self, name: str, args: dict[str, Any] | None = None, approved: bool = False) -> tuple[bool, str]:
        if not self.enabled:
            return False, "المهارات مقفولة في الإعدادات."
        module = self.skills.get(name)
        if module is None:
            return False, f"مفيش مهارة اسمها {name}."
        if self.needs_approval(name) and not approved:
            return False, f"NEEDS_APPROVAL: {name}"
        try:
            return True, str(module.run(self.context, **(args or {})))
        except Exception as error:
            return False, f"{type(error).__name__}: {error}"
