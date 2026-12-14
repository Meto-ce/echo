import json

from core.bus import ANSWER


def test_provider_answer_is_learned_then_reused(rt):
    rt.fake.replies = ["القوائم بتتعدل والـ tuple لأ"]
    first = rt.respond("اشرحلي الفرق بين list و tuple")
    assert first["source"] == "pending"                     # asked the provider
    # the provider answer comes back through the bus and becomes a lesson
    rt.bus.emit(ANSWER, request_id="r1", ok=True, text="القوائم بتتعدل والـ tuple لأ",
                prompt="اشرحلي الفرق بين list و tuple", source="mock")
    again = rt.respond("اشرحلي الفرق بين list و tuple")
    assert again["source"] == "memory" and "tuple" in again["text"]


def test_near_identical_sentence_hits_memory(rt):
    rt.learner.learn("اشرحلي الفرق بين list و tuple", "جواب", "mock")
    hit = rt.respond("اشرحلى الفرق بين  list و tuple؟")
    assert hit["source"] == "memory" and hit["text"] == "جواب"


def test_same_feeling_different_words(rt):
    rt.learner.learn("انا فرحان قوي النهارده", "ده خبر حلو!", "mock")
    hit = rt.learner.lookup("انا مبسوط جدا النهارده")
    assert hit is not None and hit[0] == "ده خبر حلو!"
    assert rt.learner.last_kind in ("fuzzy", "semantic")


def test_unrelated_sentence_does_not_match(rt):
    rt.learner.learn("انا فرحان قوي", "ده خبر حلو!", "mock")
    assert rt.learner.lookup("ازاي اعمل كوباية شاي") is None


def test_feedback_down_forgets_a_reply(rt):
    rt.learner.learn("سؤال", "رد وحش", "mock")
    assert rt.learner.feedback("سؤال", "رد وحش", good=False)
    assert rt.learner.lookup("سؤال") is None


def test_feedback_up_makes_a_reply_win(rt):
    rt.learner.learn("سؤال", "رد أ", "mock")
    rt.learner.learn("سؤال", "رد ب", "mock")
    rt.learner.feedback("سؤال", "رد ب", good=True)
    assert rt.learner.lookup("سؤال")[0] == "رد ب"


def test_old_pairs_are_migrated(tmp_path):
    from core.memory import Memory
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "pairs.json").write_text(json.dumps({
        "أنا تعبااان": {"replies": {"ارتاح": {"count": 2, "last": ""}}, "hits": 2},
        "انا تعبان": {"replies": {"ارتاح": {"count": 1, "last": ""}}, "hits": 1},
    }, ensure_ascii=False), encoding="utf-8")
    memory = Memory(tmp_path)
    assert list(memory.pairs) == ["انا تعبان"]
    assert memory.replies_for("انا تعبان") == [("ارتاح", 3)]
