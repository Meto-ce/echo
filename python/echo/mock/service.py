"""mock as a service the whole notch can reach.

Two directions, both live:

    echo -> mock     the chat asks mock first; any skill can call
                     `notch.mock.think("...")` and get a handled reply
    mock -> echo     mock can ask the model (`ask_echo`), run the system
                     commands, and drive the skills it finds installed

So neither side is the entry point: whichever one understands the sentence
answers it, and the other is a capability it can call.
"""
from __future__ import annotations

from .brain import Brain
from .commands import COMMANDS, run


class Reply(dict):
    """What mock came back with: text, where it came from, how sure."""

    @property
    def text(self) -> str:
        return str(self.get("reply", ""))

    @property
    def handled(self) -> bool:
        return bool(self.get("handled"))

    @property
    def source(self) -> str:
        return str(self.get("source", ""))

    @property
    def confidence(self) -> float:
        return float(self.get("confidence", 0.0))


class MockService:
    available = True

    def __init__(self, folder, notch=None) -> None:
        self.notch = notch
        self.brain = Brain(folder)
        self.ask_echo = None            # set by whoever owns the model (the chat)
        self.last_mood = ""

    # -- what echo asks of mock -------------------------------------------
    def think(self, text: str) -> Reply:
        """Answer if mock can: a system action, or something it has learned."""
        self.settle(text)
        handled, reply = run(self._ctx(), text)
        if handled:
            return Reply(handled=True, reply=reply, source="system", confidence=1.0)
        known, confidence = self.brain.answer(text)
        if known:
            self.brain.note(text, known, "mock")
            return Reply(handled=True, reply=known, source="mock", confidence=confidence)
        return Reply(handled=False, reply="", source="", confidence=confidence)

    def settle(self, text: str) -> None:
        """Was the previous answer any good? Ask the brain to score it."""
        self.brain.settle(text)

    def learn(self, said: str, answered: str, source: str = "ai") -> None:
        """Keep an answer, and what it was an answer to."""
        self.brain.learn(said, answered, source)

    def note(self, said: str, answered: str, source: str) -> None:
        self.brain.note(said, answered, source)

    # -- what mock asks of echo -------------------------------------------
    def can_ask_echo(self) -> bool:
        return callable(self.ask_echo)

    def ask(self, text: str) -> str:
        """The model's answer, when mock does not know one."""
        if not self.can_ask_echo():
            return ""
        try:
            return str(self.ask_echo(text) or "").strip()
        except Exception:  # noqa: BLE001 - a dead model is not a dead notch
            return ""

    # -- what mock can see of echo ----------------------------------------
    def skills(self) -> list[str]:
        notch = self.notch
        if notch is None:
            return []
        return [skill.id for skill in notch.skills if skill.enabled and not skill.error]

    def use_skill(self, skill_id: str, action: str) -> bool:
        """Drive an installed skill, so mock can act through echo's features."""
        notch = self.notch
        if notch is None:
            return False
        skill = notch.by_id.get(skill_id)
        if skill is None or not skill.enabled or skill.error:
            return False
        try:
            return bool(skill.action(notch.ctx, action, 0.0, 0.0))
        except Exception:  # noqa: BLE001
            return False

    def capabilities(self) -> dict:
        return {
            "commands": [name for name, *_ in COMMANDS],
            "skills": self.skills(),
            "phrases": self.brain.stats()["phrases"],
        }

    # -- internals ---------------------------------------------------------
    def _ctx(self):
        return self.notch.ctx if self.notch is not None else _Bare()


class _Bare:
    """A context with no notch, so mock still works in a test."""

    class _Notch:
        class system:
            @staticmethod
            def volume_step(direction): pass

            @staticmethod
            def toggle_mute(): pass

            @staticmethod
            def brightness_step(direction): pass

            @staticmethod
            def wifi_toggle(): pass

            @staticmethod
            def open_network_settings(): pass

    notch = _Notch()
