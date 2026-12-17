"""
brain.py - who answers, and why.

Order for every sentence:
  1. the user is talking to mock by name, or the speaker is switched to mock -> mock
  2. a conditional rule matches -> the skill runs locally, no AI at all
  3. echo remembers this sentence, or one that reads or means the same -> memory
  4. echo can read how the person feels and writes a line for it -> generated
  5. nothing left -> mock asks the provider, stores the pair, and answers

Only the last step costs a network call, and it shrinks over time because steps
3 and 4 keep growing. Whatever happens, the mood of the sentence is announced on
the bus, so the notch can react to how the person sounds.

After handle(), `last_source` says which step answered:
    switch | mock | skill | memory | generated | search | none | pending
and `last_meta` has the detail (score, kind, skill name).
"""
from __future__ import annotations

import itertools
import re
from typing import Any

from core.bus import ASK, MOOD, STATE, Bus
from core.i18n import tr_text
from core.lang import detect
from core.textnorm import normalize, tokens

MOCK_WORDS = ("mock", "موك", "يا موك", "يا ايكو موك")
# a question or a request for information needs a real answer, never a comforting line
QUESTION_WORDS = frozenset(normalize(w) for w in (
    "ازاي ليه ايه إيه امتى فين مين كام هل ممكن اشرحلي اشرح قولي عرفني وريني قارن اعملي اكتبلي "
    "what how why when where who which can could explain tell show write compare"
).split())
# needs that only a real answer can meet, so they always go to the provider
ANSWER_NEEDS = frozenset({"teach", "support"})

SEARCH_COMMAND = re.compile(r"^\s*/(?:search|s|بحث)\s+(.+)$", re.I | re.S)
SEARCH_REQUEST = re.compile(
    r"^\s*(?:(?:لو سمحت|ممكن|يا ايكو|يا echo)\s+)?(?:دور|ابحث|سيرش|search|google|جوجل)\s+"
    r"(?:لي|ليا|على|عن|for)?\s*(.+)$", re.I | re.S)
# things that change by the hour: echo should look them up instead of guessing
FRESH_WORDS = re.compile(
    r"(?:اخر\s+اخبار|اخبار\s+(?:النهارده|اليوم)|سعر|اسعار|طقس|الجو\s+(?:ايه|عامل)|نتيجه\s+ماتش|"
    r"مين\s+(?:كسب|رئيس)|latest|news\s+about|price\s+of|weather)", re.I)

SWITCH_TO_MOCK = ("mock talk", "خلي موك يتكلم", "خلي موك يرد", "خليه هو يتكلم")
SWITCH_TO_ECHO = ("echo talk", "خليك انت", "ارجع انت", "انت اتكلم")


def is_question(text: str) -> bool:
    if "?" in text or "؟" in text:
        return True
    words = tokens(text)
    return bool(words) and (words[0] in QUESTION_WORDS or any(w in QUESTION_WORDS for w in words[:2]))


class Brain:
    def __init__(self, bus: Bus, settings: dict[str, Any], skills, learner, mock, memory,
                 inference=None, generator=None) -> None:
        self.bus = bus
        self.settings = settings
        self.skills = skills
        self.learner = learner
        self.mock = mock
        self.memory = memory
        self.inference = inference
        self.generator = generator
        self.searcher = None                       # callable(query, limit) -> list[dict]; set by Runtime
        self.default_searcher = None
        self.full_searcher = None                  # callable(query, limit) -> dict with results, answer, suggestions
        self.rules = self._compile(settings.get("conditional", {}))
        self.ids = itertools.count(1)
        self.last_answer = ""
        self.last_source = ""
        self.last_meta: dict[str, Any] = {}
        self.reading: dict[str, Any] = {}

    # ------------------------------------------------------------- rules
    def _compile(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        if not cfg.get("enabled", True):
            return []
        compiled = []
        for rule in cfg.get("rules", []):
            item: dict[str, Any] = {"skill": rule.get("skill"), "args": dict(rule.get("args") or {})}
            if "match" in rule:
                try:
                    item["regex"] = re.compile(rule["match"], re.IGNORECASE)
                except re.error as error:
                    print(f"[brain] bad rule {rule.get('match')!r}: {error}")
                    continue
            if "contains" in rule:
                needles = rule["contains"]
                item["contains"] = [needles] if isinstance(needles, str) else list(needles)
            if "skill" in rule:
                compiled.append(item)
        return compiled

    def match(self, text: str) -> tuple[str, dict[str, Any]] | None:
        """First rule that fits. Regexes see the sentence as typed and as normalized
        (so ة/ه and أ/ا do not matter); `contains` needs the whole word, never a piece of one."""
        plain = text.strip()
        flat = normalize(text)
        words = set(tokens(text))
        for rule in self.rules:
            regex = rule.get("regex")
            if regex is not None:
                for subject in (plain, flat):
                    found = regex.search(subject)
                    if found:
                        args = {k: v for k, v in found.groupdict().items() if v is not None}
                        args.update(rule["args"])
                        return rule["skill"], args
            needles = rule.get("contains")
            if needles and any(normalize(n) in words for n in needles):
                return rule["skill"], dict(rule["args"])
        return None

    # -------------------------------------------------------- addressing
    def _addressed_to_mock(self, text: str) -> tuple[bool, str]:
        lowered = text.lower().strip()
        for word in MOCK_WORDS:
            if lowered.startswith(word):
                return True, text[len(word):].lstrip(" :،,.")
        return False, text

    def _maybe_switch(self, text: str) -> str | None:
        lowered = text.lower()
        if any(p in lowered for p in SWITCH_TO_MOCK):
            self.memory.set_speaker("mock")
            return "تمام، mock هو اللي بيتكلم دلوقتي."
        if any(p in lowered for p in SWITCH_TO_ECHO):
            self.memory.set_speaker("echo")
            return "رجعنا ليا. أنا اللي برد."
        return None

    # --------------------------------------------------------------- mood
    def _read_mood(self, text: str) -> dict[str, Any]:
        """How does this sentence sound? Announce it; the notch's eyes follow."""
        if self.inference is None or not self.inference.enabled:
            return {}
        reading = self.inference.read(text)
        self.reading = reading
        if reading["coverage"] > 0 and reading["mood"]:
            self.bus.emit(MOOD, mood=reading["mood"], negative=reading["negative"],
                          strength=float(reading["tops"][0][1]) if reading["tops"] else 0.0)
        try:                                   # words it could not place wait for mock to place them
            self.inference.lexicon.note_unknown(self.inference.lexicon.unknown_words(text))
        except Exception:
            pass
        return reading

    def _say(self, source: str, text: str, **meta: Any) -> str:
        self.last_source = source
        self.last_meta = meta
        if source in ("switch", "approval", "skill", "none", "search"):
            text = tr_text(text)          # echo's own wording follows the language the user wrote in
        return text

    # ------------------------------------------------------------ handle
    def handle(self, text: str) -> str:
        text = (text or "").strip()
        self.last_source, self.last_meta = "", {}
        if not text:
            return ""

        switched = self._maybe_switch(text)
        if switched:
            return self._say("switch", switched)

        reading = self._read_mood(text)

        direct, remainder = self._addressed_to_mock(text)
        if direct or self.memory.speaker() == "mock":
            self._ask_provider(remainder or text, source="mock")
            return ""

        query = self.web_query(text)
        if query:
            return self._web(query)

        hit = self.match(text)
        if hit:
            skill, args = hit
            if self.skills.enabled and skill in self.skills.skills and self.skills.needs_approval(skill):
                self.bus.emit(STATE, state="ATTENTION")
                return self._say("approval", f"عايز أنفّذ «{self.skills.describe(skill)}». موافق؟",
                                 skill=skill, args=args)
            ok, result = self.skills.run(skill, args)
            self.bus.emit(STATE, state="SPEAKING" if ok else "ALERT")
            return self._say("skill", result, skill=skill, ok=ok)

        # what echo learned and wrote is Arabic: for another language the provider answers in kind
        foreign = detect(text) != "ar" and self.settings.get("ai", {}).get("enabled", True)
        remembered = None if foreign else self.learner.lookup(text)
        if remembered:
            reply, score = remembered
            self.bus.emit(STATE, state="SPEAKING")
            self.memory.log(text, reply, "echo")
            return self._say("memory", reply, score=round(score, 3), kind=self.learner.last_kind)

        # nothing stored, but echo may still have a line it can write itself
        if (not foreign and self.inference is not None and self.inference.enabled and reading
                and not is_question(text) and reading.get("need") not in ANSWER_NEEDS):
            ensure = self.generator.ensure if self.generator is not None else None
            made = self.inference.best_generated(text, ensure=ensure, reading=reading)
            if made:
                sentence, score, meta = made
                self.bus.emit(STATE, state="SPEAKING")
                self.memory.log(text, sentence, "echo:generated")
                return self._say("generated", sentence, score=round(score, 3), need=reading["need"])

        if not self.settings.get("ai", {}).get("enabled", True):
            self.bus.emit(STATE, state="ALERT")
            return self._say("none", "مفيش قاعدة ولا ذكرى مطابقة، والـAI مقفول في الإعدادات.")

        self._ask_provider(text, source="mock")
        return ""

    def web_query(self, text: str) -> str:
        """The search terms if this sentence is a search command, a plain request, or about fresh facts."""
        cfg = self.settings.get("search", {}) or {}
        if self.searcher is None or not cfg.get("enabled", True):
            return ""
        for pattern in (SEARCH_COMMAND, SEARCH_REQUEST):
            found = pattern.match(text)
            if found:
                return found.group(1).strip(" ؟?.")
        if cfg.get("auto", True) and FRESH_WORDS.search(normalize(text)):
            return text.strip(" ؟?.")
        return ""

    def search_response(self, query: str, limit: int) -> dict[str, Any]:
        """One search as a dict (results, answer, suggestions...). A replaced `searcher` wins, which is how tests
        and plugins swap the network out; otherwise the multi-engine search is used."""
        if self.full_searcher is not None and self.searcher is self.default_searcher:
            return self.full_searcher(query, limit)
        return {"query": query, "results": self.searcher(query, limit)}

    def _web(self, query: str) -> str:
        limit = int((self.settings.get("search", {}) or {}).get("limit", 8))
        self.bus.emit(STATE, state="THINKING")
        extra: dict[str, Any] = {}
        try:
            response = self.search_response(query, limit)
            results = response.get("results") or []
            extra = {k: response.get(k) for k in ("answer", "suggestions", "engines", "took", "kinds", "terms")
                     if response.get(k) is not None}
        except Exception as error:
            self.bus.emit(STATE, state="ALERT")
            return self._say("none", str(error) or "البحث مشتغلش.")
        if not results and not extra.get("answer"):
            return self._say("none", f"ملقيتش حاجة عن «{query}».")
        self.bus.emit(STATE, state="SPEAKING")
        answer = extra.get("answer")
        if answer and answer.get("text"):
            reply = f"{answer['text']}\n\nلقيت {len(results)} نتيجة عن «{query}»"
        else:
            reply = f"لقيت {len(results)} نتيجة عن «{query}»"
        return self._say("search", reply, query=query, results=results, **extra)

    def _ask_provider(self, prompt: str, source: str = "mock") -> None:
        self.bus.emit(ASK, prompt=prompt, request_id=f"r{next(self.ids)}")
        self.bus.emit(STATE, state="THINKING")
        self.last_source = "pending"
        self.last_meta = {"via": source}

    # ---------------------------------------------------------- feedback
    def feedback(self, prompt: str, reply: str, source: str, good: bool) -> bool:
        """A thumbs up or down: echo's memory of what works changes with it."""
        if source == "generated" and self.generator is not None:
            return self.generator.dictionary.rate(reply, good)
        if source in ("memory", "mock"):
            return self.learner.feedback(prompt, reply, good)
        return False
