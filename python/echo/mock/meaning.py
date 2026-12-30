"""How sure mock is that it understood a sentence, and what it thinks it means.

The rule this file exists for: an offline engine may act on what it understood
and must ask about the rest. So every reading comes back with a score, and the
score decides one of three things:

    >= EXECUTE  run it
    >= REVIEW   do not guess: put the guess in front of him and ask
    below       it is not mine; the sentence goes on to whoever is next

The score is arithmetic anyone can check: how much of the phrase it matched is
actually in the sentence, how much of the sentence the phrase covers, and how
often that phrase has landed before. No model, no weights from nowhere.
"""
from __future__ import annotations

import re

EXECUTE = 0.72
REVIEW = 0.45
MARGIN = 0.12               # the top guess has to be this far ahead of the next

WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
STOP = frozenset({"يا", "بس", "من", "في", "على", "عن", "عايز", "عاوز", "ممكن",
                  "لي", "لو", "سمحت", "please", "the", "a", "to", "for", "me"})


def words(text) -> list[str]:
    return [word for word in WORD.findall(str(text or "").lower()) if word not in STOP]


def forms(word: str) -> set[str]:
    """The shapes one word can take, so «افتح» still meets «فتح».

    Egyptian Arabic drops and adds letters around the same three: a light cut at
    the front and back is enough to match a verb with its own imperative, and it
    costs nothing when the words are already the same.
    """
    word = str(word or "").lower()
    out = {word}
    if word.startswith("ال") and len(word) > 4:
        out.add(word[2:])
    if len(word) >= 4 and word[0] in "اويتن":
        out.add(word[1:])
    if len(word) >= 4 and word[-1] in "هة":
        out.add(word[:-1])
    return out


def _said(text: str) -> set[str]:
    out = set()
    for word in words(text):
        out |= forms(word)
    return out


def _wanted(text: str) -> set[str]:
    return {word for word in words(text)}


def overlap(sentence: str, phrase: str) -> float:
    """How much of the phrase the sentence actually says, 0..1."""
    wanted, said = _wanted(phrase), _said(sentence)
    if not wanted or not said:
        return 0.0
    hits = sum(1 for word in wanted if forms(word) & said)
    return hits / len(wanted)


def cover(sentence: str, phrase: str) -> float:
    """How much of the sentence the phrase explains, 0..1."""
    wanted, said = _wanted(phrase), _said(sentence)
    if not wanted or not said:
        return 0.0
    hits = sum(1 for word in wanted if forms(word) & said)
    return hits / len(wanted)


def blend(sentence: str, phrase: str, base: float = 0.0) -> float:
    """One number for "this sentence is that phrase"."""
    if not str(sentence or "").strip() or not str(phrase or "").strip():
        return 0.0
    return round(min(1.0, 0.55 * overlap(sentence, phrase) + 0.45 * cover(sentence, phrase)
                     + float(base)), 3)


def verdict(score: float) -> str:
    if score >= EXECUTE:
        return "run"
    if score >= REVIEW:
        return "ask"
    return "pass"


def catalogue_readings(text: str, control) -> list[dict]:
    """What the control skill's own catalogue says this sentence might be.

    Read-only candidates: they can be put in front of him, never run on their
    own. The capability names and their Arabic summaries are the vocabulary, so
    the engine learns nothing here and still understands a new sentence.
    """
    if control is None:
        return []
    found = []
    for cap, spec in (control.catalogue().get("capabilities") or {}).items():
        label = str(spec.get("does") or spec.get("summary") or "")
        name = cap.replace(".", " ").replace("_", " ")
        score = max(blend(text, label), blend(text, name) * 0.9)
        if score <= 0:
            continue
        found.append({"cap": cap, "label": label or cap, "score": round(score, 3),
                      "tier": str(spec.get("tier") or "")})
    found.sort(key=lambda row: -row["score"])
    return found[:5]


def best(readings: list[dict]) -> dict | None:
    """The one guess worth acting on: clear winner, or nothing."""
    if not readings:
        return None
    top = readings[0]
    if len(readings) > 1 and top["score"] - readings[1]["score"] < MARGIN:
        return None
    return top


def percent(score: float) -> str:
    return f"{int(round(max(0.0, min(1.0, score)) * 100))}٪"
