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
        self.watcher = None
        self._lock = threading.Lock()
        self.sync_wake_word(ctx)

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

    def tick(self, ctx, dt: float) -> None:
        """While echo is listening it must not hear itself and wake again."""
        if self.watcher is not None:
            self.watcher.paused = bool(self.voice.listening)

    # -- the wake word -----------------------------------------------------
    def wanted_phrase(self, ctx) -> str:
        if not ctx.skill_settings("voice").get(
                "wake_word", ctx.skill_defaults("voice").get("wake_word", False)):
            return ""
        chosen = str(ctx.skill_settings("voice").get(
            "phrase", ctx.skill_defaults("voice").get("phrase", "echo")) or "echo")
        return chosen

    def sync_wake_word(self, ctx) -> None:
        """Start or stop the always-on listener to match the setting."""
        phrase = self.wanted_phrase(ctx)
        if not phrase:
            if self.watcher is not None:
                self.watcher.stop()
                self.watcher = None
            return
        if self.watcher is not None and self.watcher.phrase == phrase:
            return
        if self.watcher is not None:
            self.watcher.stop()
        self.watcher = self.module.Watcher(ctx.notch.data_dir, phrase, self.language(),
                                          on_wake=lambda: self.woken(ctx))
        self.watcher.start()

    def woken(self, ctx) -> None:
        """The phrase was heard: open the chat and start listening properly."""
        if self.voice.listening:
            return
        ctx.open_skill("chat")
        ctx.notch.pinned = True
        ctx.notch.set_open(True)
        ctx.notch.flash = (f"Heard {self.watcher.phrase if self.watcher else 'you'}", 1.2)
        self.start()

    def wake_status(self) -> str:
        if self.watcher is None:
            return ""
        return self.watcher.status or ("Listening for the wake word"
                                       if self.watcher.running else "")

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
        return {"status": self.voice.status or self.wake_status()
                or ("Listening" if self.voice.listening else ""),
                "models": models}

    def settings_action(self, ctx, action: str) -> bool:
        """A button on the settings page: use:en, get:ar, remove:en."""
        name, _, argument = str(action).partition(":")
        store = ctx.skill_settings("voice")
        if name == "use":
            store.set("language", argument)
            self.sync_wake_word(ctx)
            return True
        if name == "get":
            threading.Thread(target=self.voice.fetch, args=(argument,), daemon=True).start()
            return True
        if name == "remove":
            self.voice.remove(argument)
            return True
        if name == "wake":
            self.sync_wake_word(ctx)
            return True
        return False
