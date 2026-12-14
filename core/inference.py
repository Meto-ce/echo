"""
inference.py - a small reasoning step, not a model.

Given a sentence, it produces:
  state     what the sentence is mostly about (the top dimensions)
  polarity  is it a good or a bad place to be in
  need      the dimension echo should answer on (comfort, celebrate, focus, ...)
  match     the closest line it can already generate, with a score

Everything is cosine distance in the 24-dimension space from vectors.py.
"""
from __future__ import annotations

from typing import Any

from core import vectors

# what to do when the user is in a given place
NEEDS = {
    "sadness": "comfort", "loneliness": "comfort", "despair": "comfort",
    "anxiety": "calm", "stress": "calm", "fear": "calm", "anger": "calm",
    "fatigue": "rest", "boredom": "spark", "shame": "encourage",
    "joy": "celebrate", "pride": "celebrate", "love": "warm",
    "curiosity": "teach", "learning": "teach", "focus": "support",
    "work": "support", "money": "support", "health": "support",
}

# the feeling a need is trying to produce
NEED_TARGETS = {
    "comfort": ("calm", "joy"),
    "calm": ("calm",),
    "rest": ("calm", "energy"),
    "spark": ("curiosity", "energy", "joy"),
    "encourage": ("pride", "hope"),
    "celebrate": ("joy", "pride"),
    "warm": ("love", "joy"),
    "teach": ("curiosity", "learning"),
    "support": ("hope", "focus"),
}


NEGATIVE = ("sadness", "loneliness", "despair", "anxiety", "stress",
            "fear", "anger", "fatigue", "shame")


def target_vector(need: str) -> list[float]:
    return vectors.make(**{name: 1.0 for name in NEED_TARGETS.get(need, ("calm",))})


class Inference:
    def __init__(self, lexicon, dictionary, settings: dict[str, Any]) -> None:
        self.lexicon = lexicon
        self.dictionary = dictionary
        cfg = settings.get("inference", {})
        self.enabled = bool(cfg.get("enabled", True))
        self.min_coverage = float(cfg.get("min_coverage", 0.3))
        self.min_match = float(cfg.get("min_match", 0.55))

    def read(self, text: str) -> dict[str, Any]:
        vector, coverage = self.lexicon.sentence_vector(text)
        tops = vectors.top(vector, 3)
        need = NEEDS.get(tops[0][0], "") if tops else ""
        negative = any(name in NEGATIVE for name, _ in tops[:2])
        return {
            "vector": vector,
            "coverage": coverage,
            "tops": tops,
            "need": need,
            "negative": negative,
            "readable": vectors.read(vector),
            "mood": tops[0][0] if tops else "",
        }

    def best_generated(self, text: str, ensure=None, reading: dict[str, Any] | None = None):
        """A line built for the need the user is in right now, tuned to what they said.

        `ensure(need)` lets the caller build lines on demand, so echo is never
        stuck for want of something it could have written.
        """
        reading = reading or self.read(text)
        if reading["coverage"] < self.min_coverage or not reading["need"]:
            return None
        need = reading["need"]
        if ensure is not None:
            ensure(need)
        picked = self.dictionary.pick(need, reading["vector"])
        if picked is None:
            return None
        sentence, score, meta = picked
        self.dictionary.touch(sentence)
        return sentence, score, meta
