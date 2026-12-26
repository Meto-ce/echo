"""Voice: the microphone, offline, for whoever asks for it.

This skill has no view of its own. It sits behind the others: the chat skill
calls ``ctx.skill("voice")`` and gets back an object with ``start()``,
``stop()``, ``take_final()``, ``listening``, ``partial`` and ``status``.

Its settings page is where the models live: pick the language, see which
models are on disk and how big they are, download one or delete one.
"""
from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

MODULE = "echo_skill_voice_engine"


def _engine():
    spec = importlib.util.spec_from_file_location(
        MODULE, Path(__file__).resolve().with_name("voice.py"))
    if spec is None or spec.loader is None:
        raise RuntimeError("voice.py is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def create(ctx):
    return VoiceSkill(ctx)


class VoiceSkill:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.module = _engine()
        self.voice = self.module.Voice(ctx.notch.data_dir)
        self._lock = threading.Lock()

    # -- what the chat skill uses -----------------------------------------
    @property
    def listening(self) -> bool:
        return self.voice.listening

    @property
    def partial(self) -> str:
        return self.voice.partial

    @property
    def status(self) -> str:
        return self.voice.status

    def language(self) -> str:
        chosen = self.ctx.skill_settings("voice").get(
            "language", self.ctx.skill_defaults("voice").get("language", "en"))
        return str(chosen or "en")

    def start(self, language: str = "") -> None:
        self.voice.start(language or self.language())

    def stop(self) -> None:
        self.voice.stop()

    def take_final(self) -> str:
        return self.voice.take_final()

    # -- the settings page ------------------------------------------------
    def settings_state(self, ctx) -> dict:
        """Live data for the manager: models, what is installed, what is running."""
        models = []
        chosen = self.language()
        for key in ("en", "ar"):
            models.append({
                "key": key,
                "name": {"en": "English", "ar": "العربية"}.get(key, key),
                "size": self.voice.model_size(key),
                "installed": self.voice.installed(key),
                "current": key == chosen,
            })
        return {"status": self.voice.status or ("Listening" if self.voice.listening else ""),
                "models": models}

    def settings_action(self, ctx, action: str) -> bool:
        """A button on the settings page: use:en, get:ar, remove:en."""
        name, _, argument = str(action).partition(":")
        store = ctx.skill_settings("voice")
        if name == "use":
            store.set("language", argument)
            return True
        if name == "get":
            threading.Thread(target=self.voice.fetch, args=(argument,), daemon=True).start()
            return True
        if name == "remove":
            self.voice.remove(argument)
            return True
        return False
