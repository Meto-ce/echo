"""
expand.py - mock's vocabulary job.

mock asks the provider three kinds of question and writes the answers into
memory/lexicon.json, so echo's vocabulary grows much faster than it could from
conversation alone:

  expand()         synonyms and antonyms of words echo already has. A synonym
                   copies the source vector and an antonym flips it, so every
                   new word arrives already placed in the 24-dimension space.
  learn_unknown()  words echo met in conversation and could not place. The
                   provider places them in the space directly.
  expand_parts()   new openers / cores / closers for a need, which multiplies
                   the sentences the generator can compose.

Every answer is validated: unknown dimensions are dropped, weights are clamped,
and anything that is not JSON is ignored instead of trusted.
"""
from __future__ import annotations

import json
from typing import Any

from core import vectors

SYNONYM_PROMPT = """You are filling a vocabulary file for a small local agent.
For each word below, give its common synonyms and antonyms in the same language
(keep Egyptian Arabic words in Egyptian Arabic).
Reply with JSON only, no explanation, exactly this shape:

{{"words": [{{"word": "...", "synonyms": ["...", "..."], "antonyms": ["...", "..."]}}]}}

Words: {words}"""

PLACE_PROMPT = """You place words in a 24-dimension emotion space for a small local agent.
Dimensions: {dims}.
For each word give the dimensions it expresses, each between -1.0 and 1.0
(negative means the opposite). Use at most 4 non-zero dimensions per word.
Skip a word if it carries no feeling, desire or goal.
Reply with JSON only, exactly this shape:

{{"words": [{{"word": "...", "vector": {{"joy": 0.8, "energy": 0.4}}}}]}}

Words: {words}"""

PARTS_PROMPT = """You write short supportive phrases in Egyptian Arabic for a small local assistant.
Need: {need} (what the person needs: comfort, calm, rest, spark, encourage, celebrate, teach, support).
Write {count} different {role} phrases, each under 60 characters, natural and warm.
Roles: opener = first sentence, core = the main idea, closer = a closing line.
For each, rate the feeling it creates in the listener on the dimensions: {dims} (0.0 to 1.0, at most 4 non-zero).
Reply with JSON only, exactly this shape:

{{"parts": [{{"text": "...", "vector": {{"calm": 0.7, "love": 0.4}}}}]}}"""


def _extract_json(text: str) -> dict[str, Any] | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


class Expander:
    def __init__(self, providers, lexicon) -> None:
        self.providers = providers
        self.lexicon = lexicon

    # -- synonyms and antonyms -------------------------------------------------
    def pick_words(self, count: int = 4) -> list[str]:
        bare = [word for word, entry in self.lexicon.entries.items()
                if entry.get("kind", "word") == "word" and not entry.get("synonyms")
                and not entry.get("tried")]
        bare.sort(key=lambda word: -int(self.lexicon.entries[word].get("count", 0)))
        return bare[:count]

    def expand(self, words: list[str] | None = None, count: int = 4) -> dict[str, Any]:
        words = words or self.pick_words(count)
        if not words:
            return {"asked": [], "added": 0, "error": "no words to expand"}
        ok, text, error = self.providers.ask_sync(SYNONYM_PROMPT.format(words=", ".join(words)))
        if not ok:
            return {"asked": words, "added": 0, "error": error}
        data = _extract_json(text)
        if not data:
            return {"asked": words, "added": 0, "error": "model did not return JSON"}

        added = 0
        for item in data.get("words", []):
            word = str(item.get("word", "")).strip()
            key = self.lexicon.resolve(word) if word else None
            if not key:
                continue
            synonyms = [str(s).strip() for s in (item.get("synonyms") or [])[:8]]
            antonyms = [str(a).strip() for a in (item.get("antonyms") or [])[:8]]
            for synonym in synonyms:
                if synonym and self.lexicon.inherit(synonym, key):
                    added += 1
            for antonym in antonyms:
                if antonym and self.lexicon.inherit(antonym, key, opposite=True):
                    added += 1
            self.lexicon.add(key, synonyms=synonyms, antonyms=antonyms, source="ai")
            self.lexicon.entries[key]["tried"] = True
        self.lexicon.save()
        return {"asked": words, "added": added}

    # -- words from conversation ----------------------------------------------
    def learn_unknown(self, words: list[str] | None = None, count: int = 8) -> dict[str, Any]:
        words = words or self.lexicon.pending(count)
        if not words:
            return {"asked": [], "added": 0, "error": "nothing pending"}
        dims = ", ".join(vectors.NAMES)
        ok, text, error = self.providers.ask_sync(PLACE_PROMPT.format(dims=dims, words=", ".join(words)))
        if not ok:
            return {"asked": words, "added": 0, "error": error}
        data = _extract_json(text)
        if not data:
            return {"asked": words, "added": 0, "error": "model did not return JSON"}
        added = 0
        for item in data.get("words", []):
            word = str(item.get("word", "")).strip()
            weights = vectors.clean(item.get("vector") or {}, limit=4)
            if word and weights and not self.lexicon.has(word):
                if self.lexicon.add(word, weights, source="sentence"):
                    added += 1
        self.lexicon.clear_pending(words)          # asked once; do not nag the provider again
        self.lexicon.save()
        return {"asked": words, "added": added}

    # -- sentence parts --------------------------------------------------------
    def expand_parts(self, need: str, role: str, count: int = 5) -> dict[str, Any]:
        dims = ", ".join(vectors.NAMES)
        ok, text, error = self.providers.ask_sync(
            PARTS_PROMPT.format(need=need, role=role, count=count, dims=dims))
        if not ok:
            return {"asked": [need, role], "added": 0, "error": error}
        data = _extract_json(text)
        if not data:
            return {"asked": [need, role], "added": 0, "error": "model did not return JSON"}
        added = 0
        for item in data.get("parts", [])[:count + 3]:
            phrase = str(item.get("text", "")).strip()
            weights = vectors.clean(item.get("vector") or {}, limit=4)
            if 3 <= len(phrase) <= 90 and self.lexicon.add_part(role, need, phrase, weights, source="ai"):
                added += 1
        self.lexicon.save()
        return {"asked": [need, role], "added": added}

    def thinnest_slot(self) -> tuple[str, str]:
        """The (need, role) with the fewest parts, so growth goes where echo is weakest."""
        from core.generator import NEEDS
        from core.lexicon import ROLES
        best = ("comfort", "opener")
        best_count = 10 ** 9
        for need in NEEDS:
            for role in ROLES:
                have = len(self.lexicon.parts(role, need))
                if have < best_count:
                    best, best_count = (need, role), have
        return best

    # -- one round of everything ----------------------------------------------
    def grow(self, words: int = 4) -> dict[str, Any]:
        """One background round: place new words, expand old ones, add a few phrases."""
        report = {"placed": 0, "synonyms": 0, "parts": 0, "errors": []}
        for job, run in (
            ("placed", lambda: self.learn_unknown(count=words * 2)),
            ("synonyms", lambda: self.expand(count=words)),
            ("parts", lambda: self.expand_parts(*self.thinnest_slot())),
        ):
            result = run()
            report[job] = int(result.get("added", 0))
            error = result.get("error")
            if error and error not in ("nothing pending", "no words to expand"):
                report["errors"].append(str(error))
                break                                   # provider is down: stop asking
        report["total"] = report["placed"] + report["synonyms"] + report["parts"]
        return report
