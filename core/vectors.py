"""
The 24 dimensions echo reasons in: emotions, desires and goals.

Every word, sentence or generated reply becomes a point in this space, so two
things can be compared with a cosine instead of guessed at.

Nothing here talks to a model. It is plain arithmetic on a fixed space.
"""
from __future__ import annotations

import math
from typing import Iterable

DIMENSIONS: list[tuple[str, str]] = [
    ("joy", "فرح"), ("sadness", "حزن"), ("anger", "غضب"), ("fear", "خوف"),
    ("calm", "هدوء"), ("anxiety", "قلق"), ("love", "حب"), ("loneliness", "وحدة"),
    ("pride", "فخر"), ("shame", "خجل"), ("hope", "أمل"), ("despair", "يأس"),
    ("stress", "ضغط"), ("energy", "طاقة"), ("fatigue", "إجهاد"), ("focus", "تركيز"),
    ("curiosity", "فضول"), ("boredom", "ملل"), ("social", "صحبة"), ("solitude", "عزلة"),
    ("work", "شغل"), ("learning", "تعلم"), ("money", "فلوس"), ("health", "صحة"),
]
NAMES = [name for name, _ in DIMENSIONS]
LABELS = dict(DIMENSIONS)
INDEX = {name: i for i, name in enumerate(NAMES)}
SIZE = len(NAMES)


def make(**weights: float) -> list[float]:
    """make(joy=0.9, love=0.4) -> a 24-dim vector. Unknown keys are a bug, not a typo."""
    vector = [0.0] * SIZE
    for key, value in weights.items():
        if key not in INDEX:
            raise KeyError(f"unknown dimension: {key}")
        vector[INDEX[key]] = float(value)
    return vector


def clean(weights: dict, limit: int = 6) -> dict[str, float]:
    """Keep only known dimensions, clamp to [-1, 1], and keep the `limit` strongest."""
    kept: dict[str, float] = {}
    for key, value in (weights or {}).items():
        try:
            number = max(-1.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            continue
        if key in INDEX and abs(number) >= 0.05:
            kept[key] = round(number, 3)
    strongest = sorted(kept.items(), key=lambda item: abs(item[1]), reverse=True)[:limit]
    return dict(strongest)


def as_dict(vector: Iterable[float], threshold: float = 0.05) -> dict[str, float]:
    return {name: round(value, 3) for name, value in zip(NAMES, vector) if abs(value) >= threshold}


def from_dict(data: dict[str, float]) -> list[float]:
    vector = [0.0] * SIZE
    for key, value in (data or {}).items():
        if key in INDEX:
            vector[INDEX[key]] = float(value)
    return vector


def cosine(a: Iterable[float], b: Iterable[float]) -> float:
    dot = norm_a = norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / math.sqrt(norm_a * norm_b)


def top(vector: Iterable[float], count: int = 3) -> list[tuple[str, float]]:
    pairs = [(name, value) for name, value in zip(NAMES, vector) if value > 0.05]
    pairs.sort(key=lambda item: item[1], reverse=True)
    return pairs[:count]


def blend(vectors: list[Iterable[float]]) -> list[float]:
    total = [0.0] * SIZE
    for vector in vectors:
        for i, value in enumerate(vector):
            total[i] += value
    if vectors:
        total = [value / len(vectors) for value in total]
    return total


def invert(vector: Iterable[float]) -> list[float]:
    """The opposite feeling: what an antonym inherits."""
    return [-value for value in vector]


def read(vector: Iterable[float]) -> str:
    tops = top(vector, 3)
    if not tops:
        return "مش واضح"
    return " + ".join(f"{LABELS.get(name, name)} ({value:.2f})" for name, value in tops)
