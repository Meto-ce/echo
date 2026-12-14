import json


def reply(rt, payload):
    rt.fake.replies = [json.dumps(payload, ensure_ascii=False)]


def test_unknown_words_get_placed(rt):
    rt.lexicon.note_unknown(["متحمسين", "رائع"])
    reply(rt, {"words": [{"word": "رائع", "vector": {"joy": 0.9, "pride": 0.4, "nonsense": 1}}]})
    result = rt.expander.learn_unknown()
    assert result["added"] == 1
    assert rt.lexicon.has("رائع")
    assert "nonsense" not in rt.lexicon.entries["رائع"]["vector"]
    assert rt.lexicon.pending(10) == []                       # asked once, not nagged again


def test_synonyms_and_antonyms_extend_the_lexicon(rt):
    before = rt.lexicon.stats()["words"]
    reply(rt, {"words": [{"word": "سعيد", "synonyms": ["مرتاح البال", "هنيان"], "antonyms": ["تعيس"]}]})
    result = rt.expander.expand(["سعيد"])
    assert result["added"] == 3
    assert rt.lexicon.stats()["words"] >= before + 2
    assert rt.lexicon.entries["سعيد"]["antonyms"] == ["تعيس"]


def test_new_parts_are_validated(rt):
    reply(rt, {"parts": [
        {"text": "الدنيا لسه بخير.", "vector": {"hope": 0.8, "calm": 0.4}},
        {"text": "x", "vector": {"hope": 0.8}},                         # too short
        {"text": "جملة من غير مشاعر", "vector": {}},                    # no vector
    ]})
    result = rt.expander.expand_parts("comfort", "closer", 3)
    assert result["added"] == 1


def test_garbage_from_the_provider_changes_nothing(rt):
    rt.fake.replies = ["sorry, I can't do that"]
    result = rt.expander.expand(["سعيد"])
    assert result["added"] == 0 and "JSON" in result["error"]


def test_grow_round_reports_and_stops_on_error(rt):
    rt.providers.ask_sync = lambda prompt: (False, "", "network down")
    report = rt.expander.grow()
    assert report["total"] == 0 and report["errors"] == ["network down"]
