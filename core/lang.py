"""Which language a piece of text is in, by script. Good enough to answer in kind."""
from __future__ import annotations

import re

SCRIPTS = (
    ("ar", re.compile(r"[؀-ۿݐ-ݿ]")),
    ("en", re.compile(r"[A-Za-z]")),
    ("ru", re.compile(r"[Ѐ-ӿ]")),
    ("he", re.compile(r"[֐-׿]")),
    ("zh", re.compile(r"[一-鿿]")),
    ("ja", re.compile(r"[぀-ヿ]")),
    ("ko", re.compile(r"[가-힯]")),
)


def detect(text: str, default: str = "ar") -> str:
    """The language whose letters dominate `text`; `default` when there are no letters at all."""
    best, count = default, 0
    for code, pattern in SCRIPTS:
        n = len(pattern.findall(text or ""))
        if n > count:
            best, count = code, n
    return best


def is_rtl(code: str) -> bool:
    return code in ("ar", "he", "fa", "ur")
