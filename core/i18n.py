"""Interface translation. Arabic text in the code is the key; a language file maps it to another language.

Files live in lang/*.json:
    {"_name": "English", "_dir": "ltr", "strings": {"الإعدادات": "Settings", ...}}
Drop a new file there and it shows in the settings (the language "system" follows Windows).
Arabic needs no file: a missing key returns the Arabic text itself.

Two languages are in play and they are independent:
  * the interface language (set_language) - what the notch and settings are written in;
  * the reply language (reply_language context) - follows what the user typed or said.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import locale
import re
from pathlib import Path

ARABIC = re.compile(r"[؀-ۿ]")

_dir = Path(__file__).resolve().parents[1] / "lang"
_ui = "ar"
_tables: dict[str, dict[str, str]] = {}
_meta: dict[str, dict] = {"ar": {"name": "العربية", "dir": "rtl"}}
_reply: contextvars.ContextVar[str | None] = contextvars.ContextVar("echo_reply_lang", default=None)
_pieces: dict[str, list[tuple[str, str]]] = {}


def set_folder(path) -> None:
    global _dir
    _dir = Path(path)
    load()


def load() -> None:
    """Read every lang/*.json; a broken file is skipped, never fatal."""
    _tables.clear()
    _pieces.clear()
    _meta.clear()
    _meta["ar"] = {"name": "العربية", "dir": "rtl"}
    if not _dir.is_dir():
        return
    for path in sorted(_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            strings = data.get("strings", {})
            if not isinstance(strings, dict):
                raise ValueError("strings must be an object")
        except Exception as error:
            print(f"[lang] skip {path.name}: {error}")
            continue
        code = path.stem
        _tables[code] = {str(k): str(v) for k, v in strings.items()}
        _meta[code] = {"name": str(data.get("_name", code)), "dir": str(data.get("_dir", "ltr"))}
        # longest keys first, so a long phrase wins over a word inside it
        _pieces[code] = sorted(((k, v) for k, v in _tables[code].items() if len(k) >= 4 and ARABIC.search(k)),
                               key=lambda kv: -len(kv[0]))


def available() -> dict[str, str]:
    """code -> display name, Arabic first."""
    return {code: meta["name"] for code, meta in sorted(_meta.items(), key=lambda kv: (kv[0] != "ar", kv[0]))}


def system_language() -> str:
    try:
        code = (locale.getlocale()[0] or locale.getdefaultlocale()[0] or "")[:2].lower()
    except Exception:
        code = ""
    return code if code in _meta else "en" if "en" in _meta else "ar"


def resolve(choice: str) -> str:
    """'system' -> the Windows language when we have a file for it; unknown codes fall back to Arabic."""
    if choice == "system":
        return system_language()
    return choice if choice == "ar" or choice in _tables else "ar"


def set_language(choice: str) -> str:
    global _ui
    _ui = resolve(choice or "ar")
    return _ui


def language() -> str:
    return _ui


def is_rtl(code: str | None = None) -> bool:
    return _meta.get(code or _ui, {}).get("dir", "ltr") == "rtl"


@contextlib.contextmanager
def reply_language(code: str | None):
    """While inside, tr_text() translates to `code` (the user's language) instead of the interface language."""
    token = _reply.set(code)
    try:
        yield
    finally:
        _reply.reset(token)


def tr(text: str, lang: str | None = None) -> str:
    """Exact lookup. Unknown text comes back unchanged, so a missing translation is never an error."""
    code = lang or _reply.get() or _ui
    if code == "ar" or not text:
        return text
    return _tables.get(code, {}).get(text, text)


def tr_text(text: str, lang: str | None = None) -> str:
    """Exact lookup, then phrase-by-phrase replacement for sentences built from pieces (counts, names)."""
    code = lang or _reply.get() or _ui
    if code == "ar" or not text or not ARABIC.search(text):
        return text
    table = _tables.get(code)
    if not table:
        return text
    if text in table:
        return table[text]
    out = text
    for key, value in _pieces.get(code, ()):
        if key in out:
            out = out.replace(key, value)
    return out


load()
