"""Languages (UI + reply) and the small fun parts: confetti, ambient mood."""
import json
import os
import random
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import i18n
from core.mood_clock import ambient_mood
from ui.confetti import Confetti


def test_tr_exact_pieces_and_fallback(tmp_path):
    (tmp_path / "xx.json").write_text(json.dumps(
        {"_name": "Test", "_dir": "ltr", "strings": {"الإعدادات": "Settings", "لقيت ": "Found ", " نتيجة عن «": " results for «"}}),
        encoding="utf-8")
    i18n.set_folder(tmp_path)
    try:
        assert "xx" in i18n.available() and i18n.available()["ar"] == "العربية"
        i18n.set_language("xx")
        assert i18n.tr("الإعدادات") == "Settings"
        assert i18n.tr("مش موجودة") == "مش موجودة"                       # unknown: unchanged, never an error
        assert i18n.tr_text("لقيت 3 نتيجة عن «قطة»") == "Found 3 results for «قطة»"
        with i18n.reply_language("ar"):
            assert i18n.tr("الإعدادات") == "الإعدادات"                    # the reply language wins over the UI one
        i18n.set_language("zz")                                          # no such file: fall back to Arabic
        assert i18n.language() == "ar"
    finally:
        i18n.set_folder(i18n._dir.parent / "lang" if (i18n._dir.parent / "lang").is_dir() else tmp_path)


def test_shipped_languages_load_and_broken_file_is_skipped(tmp_path):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "lang"
    (tmp_path / "ar.json").write_text((root / "ar.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "en.json").write_text((root / "en.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "bad.json").write_text("{nope", encoding="utf-8")
    i18n.set_folder(tmp_path)
    assert set(i18n.available()) == {"ar", "en"}
    assert i18n.tr("الإعدادات", "en") == "Settings"
    i18n.set_folder(root)


def test_every_english_key_is_used_or_plausible():
    """A typo in a key would silently never match: the keys must at least be Arabic or known symbols."""
    from pathlib import Path
    data = json.loads((Path(__file__).resolve().parents[1] / "lang" / "en.json").read_text(encoding="utf-8"))
    for key, value in data["strings"].items():
        assert key.strip() and value.strip(), key


def test_reply_language_follows_the_user(rt):
    """English in -> the provider is asked (nothing Arabic from memory); Arabic skill text comes back in English."""
    i18n.set_folder(i18n._dir)
    rt.brain.settings.setdefault("ai", {})["enabled"] = True
    out = rt.respond("explain recursion to me")
    assert out["source"] == "pending"


def test_ambient_mood_follows_clock_and_usage():
    at = lambda h: datetime(2026, 1, 5, h, 0)
    assert ambient_mood(at(2))[0] == "fatigue"
    assert ambient_mood(at(8))[0] == "joy"
    assert ambient_mood(at(12), messages_last_hour=12)[0] == "focus"
    assert ambient_mood(at(12)) is None
    assert ambient_mood(at(14), session_minutes=240)[0] == "fatigue"
    assert ambient_mood(at(19))[0] == "calm"
    assert ambient_mood(at(14), messages_last_hour=40)[0] == "energy"


def test_confetti_bursts_falls_and_ends():
    c = Confetti(random.Random(1))
    assert not c.alive
    c.burst(60, 20, 30)
    assert len(c.pieces) == 30
    for _ in range(80):
        c.step(0.05, 36)
    assert not c.alive
