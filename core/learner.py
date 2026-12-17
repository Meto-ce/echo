"""
learner.py - turns what echo has heard into an answer it can give without asking anyone.

Lookup, from the most certain match to the loosest:
  1. the exact sentence (after normalizing the spelling), if it has been seen enough
  2. a stored sentence that reads almost the same: character overlap blended with
     shared words, so word order and small slips do not matter
  3. a stored sentence that *means* almost the same: its 24-dimension vector points
     the same way as this one (only when both are made of words echo knows)
  4. nothing -> the caller has to ask mock

Every answer it gives is the stored reply with the highest count for that prompt,
so echo repeats what proved useful, not what it guessed. A thumbs up or down on a
reply changes that count.
"""
from __future__ import annotations

import difflib
from typing import Any

from core import vectors
from core.textnorm import jaccard, normalize, tokens

__all__ = ["Learner", "normalize"]


class Learner:
    def __init__(self, memory, settings: dict[str, Any], lexicon=None) -> None:
        cfg = settings.get("memory", {})
        self.memory = memory
        self.lexicon = lexicon
        self.threshold = float(cfg.get("match_threshold", 0.72))
        self.min_count = int(cfg.get("min_count", 1))
        self.enabled = bool(cfg.get("enabled", True))
        self.semantic_threshold = float(cfg.get("semantic_threshold", 0.93))
        self.last_kind = ""
        self._vector_cache: dict[str, tuple[list[float], float]] = {}

    # -- teaching --------------------------------------------------------------
    def learn(self, prompt: str, reply: str, speaker: str) -> None:
        self.memory.record(normalize(prompt), reply, speaker)

    def feedback(self, prompt: str, reply: str, good: bool) -> bool:
        return self.memory.rate(normalize(prompt), reply, good)

    def refresh(self) -> None:
        """Forget the sentence vectors it cached: the vocabulary they came from just changed."""
        self._vector_cache.clear()

    # -- recalling -------------------------------------------------------------
    def _surface_score(self, key: str, stored: str, key_tokens: list[str]) -> float:
        sequence = difflib.SequenceMatcher(None, key, stored).ratio()
        overlap = jaccard(key_tokens, tokens(stored))
        return max(sequence, 0.55 * sequence + 0.45 * overlap)

    def _vector_of(self, key: str) -> tuple[list[float], float]:
        cached = self._vector_cache.get(key)
        if cached is None:
            cached = self.lexicon.sentence_vector(key) if self.lexicon is not None else ([], 0.0)
            if len(self._vector_cache) > 4000:
                self._vector_cache.clear()
            self._vector_cache[key] = cached
        return cached

    def lookup(self, prompt: str) -> tuple[str, float] | None:
        self.last_kind = ""
        if not self.enabled:
            return None
        key = normalize(prompt)
        if not key:
            return None

        replies = self.memory.replies_for(key)
        if replies and replies[0][1] >= self.min_count:
            self.last_kind = "exact"
            return replies[0][0], 1.0

        key_tokens = tokens(key)
        best_key, best_score = "", 0.0
        for stored in self.memory.prompts():
            score = self._surface_score(key, stored, key_tokens)
            if score > best_score:
                best_key, best_score = stored, score
        if best_score >= self.threshold:
            replies = self.memory.replies_for(best_key)
            if replies:
                self.last_kind = "fuzzy"
                return replies[0][0], best_score

        found = self._semantic(key)
        if found is not None:
            self.last_kind = "semantic"
        return found

    def _semantic(self, key: str) -> tuple[str, float] | None:
        """Same feeling, different words: 'انا مبسوط' finds the reply stored for 'انا فرحان'."""
        if self.lexicon is None:
            return None
        vector, coverage = self._vector_of(key)
        if coverage < 0.6 or not vectors.top(vector, 1):
            return None
        lead = vectors.top(vector, 1)[0][0]
        best_key, best_score = "", 0.0
        for stored in self.memory.prompts():
            other, other_coverage = self._vector_of(stored)
            if other_coverage < 0.6:
                continue
            tops = vectors.top(other, 1)
            if not tops or tops[0][0] != lead:
                continue
            score = vectors.cosine(vector, other)
            if score > best_score:
                best_key, best_score = stored, score
        if best_score >= self.semantic_threshold:
            replies = self.memory.replies_for(best_key)
            if replies:
                return replies[0][0], best_score
        return None
