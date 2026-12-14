"""Finds every skill file and runs one by name, with approval rules applied."""
from __future__ import annotations

import importlib
import pkgutil
from typing import Any

from skills.base import CONTRACT, SkillContext


class SkillRegistry:
    def __init__(self, settings: dict[str, Any], root) -> None:
        self.settings = settings
        self.context = SkillContext(settings, root)
        self.skills = self._discover()
        policy = settings.get("skills", {})
        self.enabled = bool(policy.get("enabled", True))
        self.auto = set(policy.get("auto_approve", []))
        self.ask = set(policy.get("ask_before", []))

    def _discover(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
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
