"""
generator.py - echo writes new lines instead of replaying old ones.

It picks a need (comfort, celebrate, teach, ...), then chains sentence parts
from the lexicon (an opener, a core, a closer) and scores every chain against
the feeling it is trying to produce. Chains that clear the bar are kept in
memory/dictionary.json together with their vector and score, so the next time
someone is in that place echo already has something to say.

No model is involved. The vocabulary is what makes the sentences new, and mock
keeps growing that vocabulary from the provider in the background.
"""
from __future__ import annotations

import itertools
import json
import random
import threading
import time
from pathlib import Path
from typing import Any

from core import vectors
from core.inference import Inference, target_vector

NEEDS = ("comfort", "calm", "rest", "spark", "encourage", "celebrate", "warm", "teach", "support")
PER_NEED_LIMIT = 80          # how many lines the dictionary keeps for one need
MAX_COMBOS = 700             # how many chains are scored per run


def _join(parts: list[str]) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


class Dictionary:
    """memory/dictionary.json - generated lines, their vectors, and their score."""

    def __init__(self, root: Path) -> None:
        self.path = Path(root) / "memory" / "dictionary.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.entries: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        """Read memory/dictionary.json again (an imported learning file changed it)."""
        with self._lock:
            try:
                with self.path.open(encoding="utf-8") as handle:
                    stored = json.load(handle)
                self.entries = stored if isinstance(stored, dict) else {}
            except (OSError, json.JSONDecodeError):
                self.entries = {}

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".json.tmp")
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(self.entries, handle, ensure_ascii=False, indent=1, sort_keys=True)
            tmp.replace(self.path)

    def live(self, need: str | None = None) -> dict[str, dict[str, Any]]:
        return {text: meta for text, meta in self.entries.items()
                if not meta.get("banned") and (need is None or meta.get("need") == need)}

    def stats(self) -> dict[str, Any]:
        by_need: dict[str, int] = {}
        for meta in self.live().values():
            need = str(meta.get("need", "?"))
            by_need[need] = by_need.get(need, 0) + 1
        return {"lines": sum(by_need.values()), "by_need": by_need,
                "banned": sum(1 for m in self.entries.values() if m.get("banned"))}

    def add(self, sentence: str, meta: dict[str, Any]) -> bool:
        with self._lock:
            if sentence in self.entries:
                return False
            self.entries[sentence] = meta
        return True

    def absorb(self, entries: dict[str, Any]) -> int:
        """Take another machine's generated lines, keeping the ones already here untouched."""
        added = 0
        with self._lock:
            for sentence, meta in (entries or {}).items():
                if not isinstance(meta, dict) or not str(sentence).strip():
                    continue
                if str(sentence) in self.entries:
                    continue
                self.entries[str(sentence)] = meta
                added += 1
        return added

    def touch(self, sentence: str) -> None:
        meta = self.entries.get(sentence)
        if meta is not None:
            meta["uses"] = int(meta.get("uses", 0)) + 1
            meta["last_used"] = time.strftime("%Y-%m-%d %H:%M:%S")

    def rate(self, sentence: str, good: bool) -> bool:
        """Thumbs on a generated line: it climbs, or it is retired and never rebuilt."""
        meta = self.entries.get(sentence)
        if meta is None:
            return False
        meta["rating"] = int(meta.get("rating", 0)) + (1 if good else -1)
        meta["score"] = round(max(0.0, min(1.0, float(meta.get("score", 0.5)) + (0.08 if good else -0.12))), 3)
        if meta["rating"] <= -2:
            meta["banned"] = True
        self.save()
        return True

    def pick(self, need: str, context: list[float] | None = None, rng: random.Random | None = None):
        """One line for this need: good, fits what the person said, and not worn out."""
        rng = rng or random
        pool = self.live(need)
        if not pool:
            return None
        ranked = []
        for text, meta in pool.items():
            fit = vectors.cosine(vectors.from_dict(meta.get("vector", {})), context) if context else 0.0
            value = 0.6 * float(meta.get("score", 0.0)) + 0.4 * max(0.0, fit)
            value += 0.04 * int(meta.get("rating", 0))
            value -= 0.07 * int(meta.get("uses", 0))
            ranked.append((value, text, meta))
        ranked.sort(key=lambda item: item[0], reverse=True)
        top = ranked[:4]
        weights = [max(0.01, value - top[-1][0] + 0.05) for value, _, _ in top]
        _, text, meta = rng.choices(top, weights=weights, k=1)[0]
        return text, float(meta.get("score", 0.0)), meta


class Generator:
    def __init__(self, lexicon, dictionary: Dictionary, settings: dict[str, Any]) -> None:
        self.lexicon = lexicon
        self.dictionary = dictionary
        self.inference = Inference(lexicon, dictionary, settings)
        cfg = settings.get("generation", {})
        self.min_score = float(cfg.get("min_score", 0.35))
        self.enabled = bool(cfg.get("enabled", True))

    # -- chains ----------------------------------------------------------------
    def _chains(self, need: str):
        openers = self.lexicon.parts("opener", need)
        cores = self.lexicon.parts("core", need)
        closers = self.lexicon.parts("closer", need)
        shapes = []
        if openers and cores and closers:
            shapes.append(itertools.product(openers, cores, closers))
        if openers and closers:
            shapes.append(itertools.product(openers, closers))
        if cores and closers:
            shapes.append(itertools.product(cores, closers))
        if openers and cores:
            shapes.append(itertools.product(openers, cores))
        combos = [combo for shape in shapes for combo in shape]
        if len(combos) > MAX_COMBOS:
            combos = random.sample(combos, MAX_COMBOS)
        return combos

    def _score(self, vectors_in_chain: list[list[float]], target: list[float]) -> tuple[float, list[float]]:
        tone = vectors.blend(vectors_in_chain)
        fit = vectors.cosine(tone, target)
        pairs = list(itertools.combinations(vectors_in_chain, 2))
        agree = sum(max(0.0, vectors.cosine(a, b)) for a, b in pairs) / len(pairs) if pairs else 1.0
        return 0.75 * fit + 0.25 * agree, tone

    def generate(self, need: str, keep: int = 6) -> list[tuple[str, float]]:
        """Build candidate lines for one need and keep the ones that hold up."""
        if not self.enabled:
            return []
        target = target_vector(need)
        made: list[tuple[str, float]] = []

        candidates: list[tuple[str, float, list[float], dict[str, Any]]] = []
        for chain in self._chains(need):
            text = _join([part[0] for part in chain])
            if len(text) > 140:
                continue
            score, tone = self._score([part[1] for part in chain], target)
            if len(chain) == 3:
                score += 0.02
            candidates.append((text, score, tone, {"source": "composed", "parts": [part[0] for part in chain]}))

        candidates.sort(key=lambda item: item[1], reverse=True)
        existing = len(self.dictionary.live(need))
        for text, score, tone, meta in candidates:
            if score < self.min_score:
                continue
            row = {
                "vector": vectors.as_dict(tone),
                "score": round(score, 3),
                "need": need,
                "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "uses": 0,
                "rating": 0,
                **meta,
            }
            if existing >= PER_NEED_LIMIT:
                break
            if self.dictionary.add(text, row):
                existing += 1
                made.append((text, score))
        if made:
            self.dictionary.save()
        return made[:keep]

    def ensure(self, need: str, minimum: int = 6) -> int:
        """Make sure there is something to say for this need; returns how many lines exist."""
        have = len(self.dictionary.live(need))
        if have < minimum:
            self.generate(need, keep=minimum * 4)
            have = len(self.dictionary.live(need))
        return have

    def generate_all(self) -> dict[str, int]:
        made = {}
        for need in NEEDS:
            made[need] = len(self.generate(need))
        return made
