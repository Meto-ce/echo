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
import os
import pkgutil
import re
import sys
from pathlib import Path
from typing import Any

from skills.base import CONTRACT, SkillContext

MAX_SKILL_BYTES = 256 * 1024


class SkillRegistry:
    def __init__(self, settings: dict[str, Any], root, extra_folders=None) -> None:
        self.settings = settings
        self.root = Path(root)
        self.folder = self.root / "skills"                  # imported skills land here
        self.folders = [self.folder] + [Path(folder) for folder in (extra_folders or [])]
        self.context = SkillContext(settings, root)
        self.skills = self._discover()
        self._apply_policy()

    def _apply_policy(self) -> None:
        policy = self.settings.get("skills", {})
        self.enabled = bool(policy.get("enabled", True))
        self.auto = set(policy.get("auto_approve", []))
        self.ask = set(policy.get("ask_before", []))

    # -- finding ---------------------------------------------------------------
    def _files(self) -> list[Path]:
        """The skill files in every folder that holds any, a file in the first folder winning."""
        found: list[Path] = []
        seen: set[str] = set()
        for folder in self.folders:
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.py")):
                if path.name.startswith((".", "_")) or path.name == "base.py" or path.stem in seen:
                    continue
                seen.add(path.stem)
                found.append(path)
        return found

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
    def reload(self) -> list[str]:
        """Look for skill files again (an imported one has to work without a restart)."""
        self.skills = self._discover()
        self._apply_policy()
        return self.names()

    def add_file(self, source) -> tuple[bool, str]:
        """Check a skill file, then install it and load it. Nothing is left half-written.

        The file is compiled first and loaded from a copy inside the skills folder, so a
        file that raises on import is refused before it can reach the folder.
        """
        source = Path(source)
        try:
            text = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            return False, f"مش قادر أقرا الملف: {error}"
        if len(text) > MAX_SKILL_BYTES:
            return False, "الملف كبير أوي لمهارة (الحد 256 كيلوبايت)."
        try:
            compile(text, source.name, "exec")
        except SyntaxError as error:
            return False, f"في خطأ في الكود: السطر {error.lineno}: {error.msg}"
        self.folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^\w\-]+", "_", source.stem, flags=re.UNICODE).strip("_") or "skill"
        target = self.folder / f"{stem}.py"
        temporary = self.folder / f".{stem}.import.py"
        try:
            temporary.write_text(text, encoding="utf-8")
            module = self._load(temporary)
        except Exception as error:
            temporary.unlink(missing_ok=True)
            return False, f"المهارة مش بتشتغل: {type(error).__name__}: {error}"
        missing = [name for name in CONTRACT if not hasattr(module, name)]
        if missing:
            temporary.unlink(missing_ok=True)
            return False, "الملف مش مهارة echo: ناقص " + ", ".join(missing)
        name = str(getattr(module, "NAME", "") or "").strip()
        if not name:
            temporary.unlink(missing_ok=True)
            return False, "المهارة مفيهاش اسم (NAME)."
        if name in self.skills and getattr(self.skills[name], "__file__", "") != str(target):
            temporary.unlink(missing_ok=True)
            return False, f"فيه مهارة اسمها {name} متسطبة بالفعل."
        if target.exists() and target.read_text(encoding="utf-8") != text:
            temporary.unlink(missing_ok=True)
            return False, f"فيه ملف بنفس الاسم ({target.name}) ومش نفس المحتوى."
        try:
            os.replace(temporary, target)
        except OSError as error:
            temporary.unlink(missing_ok=True)
            return False, f"مش قادر أحفظ المهارة: {error}"
        self.reload()
        if name not in self.skills:
            return False, f"اتحفظت بس مش اتحمّلت: {name}"
        return True, name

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
