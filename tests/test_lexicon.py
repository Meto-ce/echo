from core import vectors


def top(rt, text):
    vector, _ = rt.lexicon.sentence_vector(text)
    return [name for name, _ in vectors.top(vector, 2)]


def test_seed_is_loaded(rt):
    stats = rt.lexicon.stats()
    assert stats["words"] > 150 and stats["parts"] >= 70 and stats["expressions"] >= 10


def test_spelling_and_prefix_variants_resolve(rt):
    assert rt.lexicon.has("تعبان")
    assert rt.lexicon.has("التعب")          # prefix
    assert rt.lexicon.has("أصحابي") and rt.lexicon.has("اصحابي")


def test_negation_changes_the_mood(rt):
    assert top(rt, "انا مبسوط")[0] == "joy"
    assert top(rt, "انا مش مبسوط")[0] != "joy"
    assert "sadness" in top(rt, "انا مش مبسوط")


def test_expression_beats_its_words(rt):
    # "مش مركز" is an expression: focus goes negative instead of positive
    vector, _ = rt.lexicon.sentence_vector("انا مش مركز")
    assert vector[vectors.INDEX["focus"]] < 0


def test_unknown_words_are_collected_not_guessed(rt):
    assert "فلانتيني" in rt.lexicon.unknown_words("انا فلانتيني النهارده")
    rt.lexicon.note_unknown(["فلانتيني"])
    assert rt.lexicon.pending(5) == ["فلانتيني"]
    rt.lexicon.clear_pending(["فلانتيني"])
    assert rt.lexicon.pending(5) == []


def test_synonym_copies_and_antonym_flips(rt):
    assert rt.lexicon.inherit("منبسطين", "سعيد")
    assert rt.lexicon.inherit("منكسر", "سعيد", opposite=True)
    base = rt.lexicon.vector("سعيد")
    assert rt.lexicon.vector("منبسطين") == base
    assert rt.lexicon.vector("منكسر")[vectors.INDEX["joy"]] < 0


def test_lexicon_survives_reload(rt):
    rt.lexicon.add("فلان", {"joy": 0.5}, source="ai")
    rt.lexicon.save()
    from core.lexicon import Lexicon
    again = Lexicon(rt.root)
    assert again.has("فلان")
