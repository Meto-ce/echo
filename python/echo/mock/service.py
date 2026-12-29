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
from .commands import COMMANDS, control_request, run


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
    def think(self, text: str, say=None) -> Reply:
        """Answer if mock can: a plan, a system action, a capability, or what it learned."""
        self.settle(text)
        planned = self._plan(text, say)
        if planned is not None:
            return planned
        handled, reply = run(self._ctx(), text)
        if handled:
            return Reply(handled=True, reply=reply, source="system", confidence=1.0)
        asked = control_request(text)
        if asked is not None:
            result = self.use_control(asked[0], asked[1], said=text)
            if result.get("ok") or result.get("held"):
                return Reply(handled=True, reply=str(result.get("out") or ""),
                             source="control", confidence=1.0)
        learned = self.brain.recall_action(text)
        if learned:
            result = self.use_control(str(learned.get("cap") or ""),
                                      learned.get("params") or {}, said=text)
            if result.get("ok"):
                return Reply(handled=True, reply=str(result.get("out") or ""),
                             source="control", confidence=0.8)
        known, confidence = self.brain.answer(text)
        if known:
            self.brain.note(text, known, "mock")
            return Reply(handled=True, reply=known, source="mock", confidence=confidence)
        self.reach(text)
        return Reply(handled=False, reply="", source="", confidence=confidence)

    def _plan(self, text: str, say):
        """A sentence that is a job: several steps, or one the old words never did."""
        planner = getattr(self.notch, "planner", None)
        if planner is None:
            return None
        plan = planner.plan(text)
        if plan is None:
            return None
        simple = ("system.", "screen.shot", "apps.windows")
        if len(plan["steps"]) == 1 and plan["source"] == "rules" \
                and plan["steps"][0]["cap"].startswith(simple) \
                and plan["steps"][0]["cap"] != "system.lock":
            return None                       # the quick path below says it better
        shown = planner.preview(plan)
        planner.start(plan, say or self.notch.chain.announce, "mock")
        return Reply(handled=True, reply=shown, source="plan", confidence=1.0)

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
            "control": self.control_ids(),
            "phrases": self.brain.stats()["phrases"],
        }

    # -- control: the same capabilities, from mock ------------------------
    def control(self):
        """The control skill, which owns every capability on this machine."""
        notch = self.notch
        skill = getattr(notch, "by_id", {}).get("control") if notch is not None else None
        if skill is None or getattr(skill, "error", ""):
            return None
        return getattr(skill, "instance", None)

    def control_ids(self) -> list:
        control = self.control()
        return control.capabilities() if control is not None else []

    def use_control(self, cap: str, params: dict | None = None, said: str = "") -> dict:
        """Run one capability, learn it, and refuse anything that needs his word.

        mock is echo's own voice, not his: it cannot answer a «تأكيد», so the
        dispatcher holds every confirm-tier capability and says so.
        """
        control = self.control()
        if control is None:
            return {"ok": False, "out": "مهارة control مش متاحة"}
        result = control.run(str(cap), dict(params or {}), via="mock")
        if said:
            self.brain.remember_action(said, str(cap), dict(params or {}),
                                       bool(result.get("ok")))
        return result

    # -- what mock asks of Instinct ---------------------------------------
    def reach(self, text: str) -> dict:
        """Ask Instinct, when he has turned that on and the limit allows it."""
        reach = getattr(self.notch, "reach", None) if self.notch is not None else None
        if reach is None or not reach.automatic or not reach.enabled:
            return {"ok": False, "out": "الوصول التلقائي لإنستنكت مقفول"}
        return reach.ask(text, reason="mock")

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
