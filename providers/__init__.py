"""Finds every provider file, answers llm.ask on the bus, never blocks the UI."""
from __future__ import annotations

import importlib
import os
import pkgutil
import threading
from typing import Any

from core.bus import ANSWER, ASK, Bus
from providers.base import CONTRACT


REPLY_IN_USER_LANGUAGE = "Always reply in the same language the user wrote in."


class ProviderManager:
    def __init__(self, bus: Bus, ai_settings: dict[str, Any]) -> None:
        self.bus = bus
        self.ai = ai_settings or {}
        self.providers = self._discover()
        bus.on(ASK, self._on_ask)

    def _discover(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for info in pkgutil.iter_modules(__path__):        # noqa: F821
            if info.name.startswith("_") or info.name == "base":
                continue
            try:
                module = importlib.import_module(f"{__name__}.{info.name}")
            except Exception as error:
                print(f"[providers] skip {info.name}: {error}")
                continue
            if all(hasattr(module, name) for name in CONTRACT):
                found[module.NAME] = module
        return found

    def names(self) -> list[str]:
        return sorted(self.providers)

    def _selected(self):
        name = str(self.ai.get("provider", "mock"))
        module = self.providers.get(name) or self.providers.get("mock")
        if module is None:
            raise RuntimeError("no provider available")
        cfg = dict(self.ai.get("providers", {}).get(module.NAME, {}))
        return module.NAME, module, cfg

    def ask_sync(self, prompt: str) -> tuple[bool, str, str]:
        if not self.ai.get("enabled", True):
            return False, "", "AI_DISABLED"
        try:
            name, module, cfg = self._selected()
        except Exception as error:
            return False, "", str(error)
        api_key = str(cfg.get("api_key") or os.environ.get(str(cfg.get("api_key_env", "")), ""))
        if module.NEEDS_KEY and not api_key:
            return False, "", f"MISSING_API_KEY: ai.providers.{name}.api_key"
        try:
            text = module.run(
                prompt,
                model=str(cfg.get("model") or module.DEFAULT_MODEL),
                api_key=api_key,
                system_prompt=(str(self.ai.get("system_prompt", "")) + " " + REPLY_IN_USER_LANGUAGE).strip(),
                timeout=float(self.ai.get("timeout", 30)),
                config=cfg,
            )
            return True, str(text or "").strip(), ""
        except Exception as error:
            return False, "", f"{type(error).__name__}: {error}"

    def _on_ask(self, prompt: str, request_id: str) -> None:
        threading.Thread(target=self._work, args=(prompt, request_id), daemon=True).start()

    def _work(self, prompt: str, request_id: str) -> None:
        ok, text, error = self.ask_sync(prompt)
        self.bus.emit(ANSWER, request_id=request_id, ok=ok, text=text, error=error, prompt=prompt, source="mock")
