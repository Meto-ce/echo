"""
textnorm.py - one way to read a sentence, used by every part of the learner.

Egyptians write the same word in many ways: with or without hamza, with a
final alef-maqsura or yaa, stretched out ("تعبااان"), with or without
diacritics. Two sentences that a person reads as the same should land on the
same key, so everything that stores or compares text goes through here first.
"""
from __future__ import annotations

import re
import unicodedata

_TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_PUNCT = re.compile(r"[^\w\s؀-ۿ]+", re.UNICODE)
_SPACES = re.compile(r"\s+")
_STRETCH_AR = re.compile(r"([ء-ي])\1{1,}")
_STRETCH_LATIN = re.compile(r"([a-z])\1{2,}")
_WORD = re.compile(r"[\w؀-ۿ]+", re.UNICODE)

_LETTERS = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه",
    "گ": "ك", "ک": "ك", "ی": "ي", "ڤ": "ف", "پ": "ب", "چ": "ج",
})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# words that flip what comes right after them
NEGATORS = frozenset({"مش", "مو", "ما", "لا", "لم", "لن", "مفيش", "ميش", "not", "no", "never", "dont", "cant"})

# prefixes that stick to a word without changing what it means
_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ب", "ل", "ف", "ك")


def normalize(text: str) -> str:
    """Lower-case, no diacritics, one spelling per letter, no punctuation."""
    text = unicodedata.normalize("NFKC", text or "").lower().strip()
    text = _TASHKEEL.sub("", text)
    text = text.translate(_LETTERS).translate(_DIGITS)
    text = _STRETCH_AR.sub(r"\1", text)
    text = _STRETCH_LATIN.sub(r"\1\1", text)
    text = _PUNCT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def tokens(text: str) -> list[str]:
    """Normalized words, in order. One-letter words are noise and are dropped."""
    return [t for t in _WORD.findall(normalize(text)) if len(t) > 1 or t in ("ا",)][:80]


def stems(token: str) -> list[str]:
    """The token itself, then the shapes it takes with a prefix removed."""
    found = [token]
    for prefix in _PREFIXES:
        if token.startswith(prefix) and len(token) - len(prefix) >= 2:
            rest = token[len(prefix):]
            if rest not in found:
                found.append(rest)
    return found


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def is_arabic(text: str) -> bool:
    """True when the first letter that carries direction is Arabic."""
    for char in text or "":
        if "؀" <= char <= "ۿ" or "ݐ" <= char <= "ݿ":
            return True
        if char.isalpha():
            return False
    return False
