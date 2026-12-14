from core.textnorm import is_arabic, jaccard, normalize, stems, tokens


def test_spelling_variants_meet():
    assert normalize("أنا تعبااان قوي!!") == normalize("انا تعبان قوي")
    assert normalize("مَبْسُوط") == "مبسوط"
    assert normalize("مدرسة") == normalize("مدرسه")
    assert normalize("٣ فلوس") == "3 فلوس"


def test_latin_stretch_keeps_double_letters():
    assert normalize("goooood") == "good"
    assert normalize("good") == "good"


def test_stems_strip_prefixes():
    assert "تعب" in stems("التعب")
    assert "مبسوط" in stems("والمبسوط") or "مبسوط" in stems("ومبسوط")


def test_tokens_drop_noise():
    assert tokens("a ب  ، hello") == ["hello"]


def test_direction_detection():
    assert is_arabic("  123 مرحبا")
    assert not is_arabic("hello مرحبا")
    assert not is_arabic("")


def test_jaccard():
    assert jaccard(["a", "b"], ["a", "b"]) == 1.0
    assert jaccard([], ["a"]) == 0.0
