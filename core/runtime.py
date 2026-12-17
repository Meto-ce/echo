"""
runtime.py - everything echo is made of, wired once.

The notch, the command-line checks and the tests all build the same Runtime, so
there is exactly one place that says how the brain, the memory, the providers
and the bus fit together.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from core import selftune
from core import config as config_module
from core import i18n
from core.lang import detect
from core.brain import Brain
from core.bus import ANSWER, APPROVE, FEEDBACK, LEARNED, USER_INPUT, Bus
from core.generator import Dictionary, Generator
from core.inference import Inference
from core.learner import Learner
from core.lexicon import Lexicon
from core.memory import Memory
from core.notify import NotificationCenter
from core import searchsmart, websearch
from mock import Mock
from mock.expand import Expander
from providers import ProviderManager
from skills import SkillRegistry


class Runtime:
    def __init__(self, root: Path, settings: dict[str, Any] | None = None,
                 extra_skill_folders=None) -> None:
        self.root = Path(root)
        self.settings = settings if settings is not None else config_module.load()
        self.bus = Bus()
        self.memory = Memory(self.root)
        self.lexicon = Lexicon(self.root)
        self.dictionary = Dictionary(self.root)
        self.learner = Learner(self.memory, self.settings, self.lexicon)
        self.inference = Inference(self.lexicon, self.dictionary, self.settings)
        self.generator = Generator(self.lexicon, self.dictionary, self.settings)
        self.providers = ProviderManager(self.bus, self.settings.get("ai", {}))
        self.skills = SkillRegistry(self.settings, self.root, extra_folders=extra_skill_folders)
        self.mock = Mock(self.providers, self.memory, self.learner, self.settings)
        self.expander = Expander(self.providers, self.lexicon)
        self.brain = Brain(self.bus, self.settings, self.skills, self.learner, self.mock,
                           self.memory, self.inference, self.generator)

        search_cfg = lambda: self.settings.get("search", {}) or {}                       # noqa: E731
        self.brain.searcher = self.brain.default_searcher = websearch.search
        self.brain.full_searcher = lambda query, limit: websearch.search_full(
            query, limit, timeout=float(search_cfg().get("timeout", 8)),
            engines=tuple(search_cfg().get("engines") or websearch.DEFAULT_ENGINES))
        self.usage = selftune.Usage(self.root / "data" / "usage.json")
        self.tuned = selftune.apply(self.settings, self.usage, self.root / "data" / "selftune.json")
        self.search_history = searchsmart.History(self.root / "data" / "search_history.json")
        self.notifications = NotificationCenter(self.bus, self.root / "data" / "notifications.json")

        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="echo-brain")
        self._grow_lock = threading.Lock()
        self._stop = threading.Event()
        self._grower: threading.Thread | None = None

        self.bus.on(USER_INPUT, self._on_input)
        self.bus.on(ANSWER, self._on_answer)
        self.bus.on(FEEDBACK, self._on_feedback)
        self.bus.on(APPROVE, self._on_approve)

    # -- talking ---------------------------------------------------------------
    def respond(self, text: str) -> dict[str, Any]:
        """Run one sentence through the brain. Returns what it said and who said it.

        When the answer has to come from the provider, `text` is empty and
        `source` is "pending": the reply arrives later on the bus as an ANSWER.
        """
        lang = detect(text)
        with i18n.reply_language(lang):                 # echo answers in the language it was spoken to in
            reply = self.brain.handle(text)
        return {"text": reply, "source": self.brain.last_source, "meta": dict(self.brain.last_meta)}

    def _on_input(self, text: str) -> None:
        self._worker.submit(self._work, text)

    def _work(self, text: str) -> None:
        try:
            result = self.respond(text)
        except Exception as error:                      # one bad sentence must not stop the app
            self.bus.emit(ANSWER, request_id="local", ok=False, text="", error=f"{type(error).__name__}: {error}",
                          prompt=text, source="error")
            return
        if result["text"]:
            self.bus.emit(ANSWER, request_id="local", ok=True, text=result["text"], error="",
                          prompt=text, source=result["source"], meta=result["meta"])

    def _on_answer(self, request_id: str, ok: bool, text: str, error: str, prompt: str = "", **_: Any) -> None:
        # an answer that came back through the bus is a lesson: store the pair
        if ok and prompt and request_id != "local" and self.settings.get("memory", {}).get("learn_from_mock", True):
            self.learner.learn(prompt, text, speaker="mock")
            self.memory.save()

    def _on_approve(self, skill: str = "", args: dict | None = None, approved: bool = True, **_: Any) -> None:
        self._worker.submit(self._run_approved, skill, dict(args or {}), bool(approved))

    def _run_approved(self, skill: str, args: dict, approved: bool) -> None:
        if not approved:
            self.bus.emit(ANSWER, request_id="local", ok=True, text="تمام، لغيت.", error="",
                          prompt="", source="switch", meta={})
            return
        ok, text = self.skills.run(skill, args, approved=True)
        self.bus.emit(ANSWER, request_id="local", ok=ok, text=text if ok else "", error="" if ok else text,
                      prompt="", source="skill", meta={"skill": skill, "ok": ok})

    def _on_feedback(self, prompt: str = "", reply: str = "", source: str = "", good: bool = True, **_: Any) -> None:
        if self.settings.get("learning", {}).get("feedback", True):
            self.brain.feedback(prompt, reply, source, bool(good))

    # -- search ----------------------------------------------------------------
    def search(self, query: str, limit: int | None = None) -> dict[str, Any]:
        """A full search (results, answer, suggestions) that also remembers the query. Blocking: call off the UI thread."""
        cfg = self.settings.get("search", {}) or {}
        response = self.brain.search_response(query, int(limit or cfg.get("limit", 8)))
        if cfg.get("history", True):
            self.search_history.add(query)
        self.usage.hit("search", query)
        return response

    def summarize_search(self, response: dict[str, Any]) -> str:
        """An optional provider summary of the top snippets. Returns "" when disabled or the provider fails."""
        if not (self.settings.get("search", {}) or {}).get("ai_summary", False):
            return ""
        if not self.settings.get("ai", {}).get("enabled", True) or not response.get("results"):
            return ""
        prompt = searchsmart.ai_prompt(response["query"], response["results"], response.get("lang", "ar"))
        ok, text, _ = self.providers.ask_sync(prompt)
        return text.strip() if ok else ""

    # -- growing ---------------------------------------------------------------
    def grow_once(self) -> dict[str, Any]:
        """One round of asking mock to enlarge the vocabulary. Safe to call from any thread."""
        if not self._grow_lock.acquire(blocking=False):
            return {"total": 0, "errors": ["busy"]}
        try:
            batch = int(self.settings.get("learning", {}).get("batch", 4))
            report = self.expander.grow(words=batch)
            if report["total"]:
                self.generator.generate_all()          # new parts mean new sentences
            self.bus.emit(LEARNED, **report)
            return report
        finally:
            self._grow_lock.release()

    def grow_async(self) -> None:
        threading.Thread(target=self.grow_once, daemon=True, name="echo-grow").start()

    def start_grower(self) -> None:
        """Background growth when the person has switched it on in the settings."""
        if self._grower is not None:
            return
        self._grower = threading.Thread(target=self._grow_loop, daemon=True, name="echo-grower")
        self._grower.start()

    def _grow_loop(self) -> None:
        self._stop.wait(45)                             # let the app settle before the first round
        while not self._stop.is_set():
            cfg = self.settings.get("learning", {})
            if cfg.get("auto_grow") and self.settings.get("ai", {}).get("enabled", True):
                try:
                    self.grow_once()
                except Exception as error:
                    print(f"[grow] {type(error).__name__}: {error}")
            self._stop.wait(max(120.0, float(cfg.get("interval_minutes", 20)) * 60.0))

    def stop(self) -> None:
        self._stop.set()
        self._worker.shutdown(wait=False, cancel_futures=True)

    # -- files on disk ---------------------------------------------------------
    def reload_learning(self) -> None:
        """Read the learning files again after an import: memory, vocabulary and generated lines."""
        self.memory.reload()
        self.lexicon.reload()
        self.dictionary.reload()
        self.learner.refresh()

    # -- reporting -------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        """Everything the learning dashboard shows, in one dict."""
        return {
            "memory": self.memory.stats(),
            "lexicon": self.lexicon.stats(),
            "dictionary": self.dictionary.stats(),
            "pending": len(self.lexicon.pending(500)),
            "local_rate": round(self.memory.local_rate(), 3),
            "growth": self.memory.growth(14),
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
