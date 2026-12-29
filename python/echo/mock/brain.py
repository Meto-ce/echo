"""mock: what echo answers from what it has learned.

The loop is small on purpose.

    read a sentence  ->  which dimensions does it touch?
    answer           ->  the best phrase mock already knows for those dimensions
    learn            ->  the AI's answer is kept with those dimensions, so next
                         time the same kind of sentence is answered here, offline
    score            ->  when the next sentence is a thanks the phrase wins, when
                         it is a complaint it loses and is offered less often
"""
from __future__ import annotations

import re

from .dimensions import DEFAULT_LEXICON, DIMENSIONS, NEGATIVE, POSITIVE
from .store import Store

WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
MIN_CONFIDENCE = 0.34


class Brain:
    def __init__(self, folder) -> None:
        self.store = Store(folder)
        if not self.store.lexicon:
            self.store.lexicon = {word: dict(tags) for word, tags in DEFAULT_LEXICON.items()}
            self.store.save()
        self._pending: dict | None = None

    # -- reading a sentence ------------------------------------------------
    def lexicon(self) -> dict:
        merged = {word: dict(tags) for word, tags in DEFAULT_LEXICON.items()}
        for word, tags in self.store.lexicon.items():
            if isinstance(tags, dict):
                merged[str(word).lower()] = {str(k): float(v) for k, v in tags.items()}
        return merged

    def read(self, text: str) -> dict[str, float]:
        """The dimensions a sentence touches, normalised to 0..1."""
        lexicon = self.lexicon()
        lowered = str(text or "").lower()
        found: dict[str, float] = {}
        for word in WORD.findall(lowered):
            for dimension, weight in (lexicon.get(word) or {}).items():
                if dimension in DIMENSIONS:
                    found[dimension] = found.get(dimension, 0.0) + float(weight)
        # two-word phrases from the lexicon ("مش قادر")
        for phrase, tags in lexicon.items():
            if " " in phrase and phrase in lowered:
                for dimension, weight in tags.items():
                    found[dimension] = found.get(dimension, 0.0) + float(weight) * 0.8
        if not found:
            return {}
        peak = max(found.values()) or 1.0
        return {k: round(v / peak, 3) for k, v in found.items()}

    def mood(self, text: str) -> str:
        """One word for how the sentence feels, for the notch to show."""
        dimensions = self.read(text)
        if not dimensions:
            return ""
        best = max(dimensions.items(), key=lambda item: item[1])
        return best[0] if best[1] >= 0.5 else ""

    # -- answering ---------------------------------------------------------
    def answer(self, text: str) -> tuple[str, float]:
        """The best phrase mock knows for this sentence, and how sure it is."""
        dimensions = self.read(text)
        if not dimensions:
            return "", 0.0
        best, best_score = "", 0.0
        for phrase, entry in self.store.dictionary.items():
            tags = entry.get("tags") or {}
            if not tags:
                continue
            overlap = sum(min(dimensions.get(k, 0.0), float(v)) for k, v in tags.items())
            if overlap <= 0:
                continue
            uses = int(entry.get("uses", 0))
            wins = int(entry.get("wins", 0))
            trust = (wins + 1.0) / (uses + 2.0)        # 0.5 with no history
            score = overlap * (0.6 + 0.8 * trust)
            if score > best_score:
                best, best_score = phrase, score
        confidence = min(1.0, best_score / 2.0)
        if confidence < MIN_CONFIDENCE:
            return "", confidence
        self.store.state["from_memory"] = int(self.store.state.get("from_memory", 0)) + 1
        self.store.save()
        self._pending = {"said": text, "answered": best, "dimensions": dimensions}
        return best, confidence

    def settle(self, text: str) -> None:
        """The sentence that followed: did the last answer land?"""
        pending, self._pending = self._pending, None
        if not pending:
            return
        words = set(WORD.findall(str(text or "").lower()))
        positive = bool(words & POSITIVE)
        negative = bool(words & NEGATIVE)
        if positive and not negative:
            self.store.score_phrase(pending["answered"], True)
        elif negative and not positive:
            self.store.score_phrase(pending["answered"], False)

    def learn(self, said: str, answered: str, source: str = "ai") -> None:
        """Keep an answer worth having, tagged with what it was an answer to."""
        dimensions = self.read(said)
        self.store.learn_phrase(answered, dimensions, source)
        self.store.remember(said, answered, dimensions, source)
        self.store.log("learn", said=said[:120], answered=answered[:120], source=source)

    # -- what it did on the machine ----------------------------------------
    def remember_action(self, said: str, cap: str, params: dict, ok: bool) -> None:
        """Keep the capability a sentence ran, tagged with how the sentence read."""
        self.store.learn_action(said, cap, params, ok, self.read(said))
        self.store.log("action", said=str(said)[:120], cap=str(cap), ok=bool(ok))

    def recall_action(self, text: str):
        """The capability this sentence ran before, if it ran one."""
        return self.store.find_action(text, self.read(text))

    def note(self, said: str, answered: str, source: str) -> None:
        """Record an exchange without adding a phrase (used when mock answered)."""
        self.store.remember(said, answered, self.read(said), source)

    # -- a look at what it has ---------------------------------------------
    def stats(self) -> dict:
        return {
            "phrases": len([p for p in self.store.dictionary.values() if p.get("tags")]),
            "pairs": len(self.store.pairs),
            "from_memory": int(self.store.state.get("from_memory", 0)),
            "learned": int(self.store.state.get("learned", 0)),
            "mood": "",
        }
