"""
mock - the bridge between echo and a real AI provider.

Its only jobs:
  1. carry a sentence to the provider and bring the reply back
  2. log every exchange and keep the statistics in memory/pairs.json
  3. hand the reply to echo so echo can answer it itself next time

mock never decides anything about the machine. It only speaks and remembers.
"""
from __future__ import annotations

from typing import Any

from core.learner import Learner, normalize
from core.memory import Memory


class Mock:
    def __init__(self, providers, memory: Memory, learner: Learner, settings: dict[str, Any]) -> None:
        self.providers = providers
        self.memory = memory
        self.learner = learner
        self.settings = settings

    def speak(self, prompt: str) -> tuple[bool, str]:
        """Ask the provider, remember the pair, return the reply."""
        ok, text, error = self.providers.ask_sync(prompt)
        if not ok:
            self.memory.log(normalize(prompt), f"[error] {error}", "mock")
            return False, error
        self.learner.learn(prompt, text, speaker="mock")
        self.memory.save()
        return True, text

    def top_replies(self, prompt: str, limit: int = 5) -> list[tuple[str, int]]:
        return self.memory.replies_for(normalize(prompt))[:limit]
