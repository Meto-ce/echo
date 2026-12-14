from core.bus import MOOD


def test_skill_rule_runs_without_ai(rt):
    result = rt.respond("what time is it")
    assert result["source"] == "skill" and result["meta"]["skill"] == "clock"
    assert rt.fake.prompts == []


def test_question_goes_to_provider_not_to_a_canned_line(rt):
    result = rt.respond("ازاي اعمل كوباية شاي")
    assert result["source"] == "pending"
    for text in ("ليه السما زرقا؟", "اشرحلي الـ recursion", "what is a closure"):
        assert rt.respond(text)["source"] == "pending", text


def test_rules_need_whole_words(rt):
    # "الشغل" contains "شغل" but it is not the command to play something
    assert rt.respond("انا مضغوط من الشغل والفلوس")["source"] != "skill"
    assert rt.respond("مفيش شغل النهارده")["source"] != "skill"
    assert rt.brain.match("شغل")[0] == "media_control"
    assert rt.brain.match("الساعة كام")[0] == "clock"
    assert rt.brain.match("وطي الصوت") == ("volume_control", {"action": "down"})
    assert rt.brain.match("كام فلوس معايا") is None


def test_skill_outside_the_allow_list_asks_first(rt):
    result = rt.respond("قفل الشاشة")
    assert result["source"] == "approval" and result["meta"]["skill"] == "lock_screen"
    sent = []
    from core.bus import ANSWER
    rt.bus.on(ANSWER, lambda **p: sent.append(p))
    rt.bus.emit("skill.approve", skill="lock_screen", args={}, approved=False)
    rt._worker.shutdown(wait=True)
    assert sent and "لغيت" in sent[0]["text"]


def test_mood_is_announced(rt):
    seen = []
    rt.bus.on(MOOD, lambda **p: seen.append(p))
    rt.respond("بحبك قوي")
    assert seen and seen[0]["mood"] == "love" and not seen[0]["negative"]
    rt.respond("انا خايف ومرعوب")
    assert seen[-1]["negative"]


def test_speaker_switch(rt):
    assert "mock" in rt.respond("خلي موك يتكلم")["text"]
    assert rt.memory.speaker() == "mock"
    assert rt.respond("خليك انت")["source"] == "switch"
    assert rt.memory.speaker() == "echo"


def test_ai_off_is_explained(rt):
    rt.settings["ai"]["enabled"] = False
    result = rt.respond("ازاي اعمل كوباية شاي")
    assert result["source"] == "none"


def test_unknown_words_wait_for_mock(rt):
    rt.respond("انا مبسوط قوي بالزتونة")
    assert rt.lexicon.pending(10)


def test_search_command_and_fresh_questions_use_the_searcher(rt):
    calls = []
    rt.brain.searcher = lambda q, n: calls.append(q) or [{"title": "t", "url": "https://a.b", "snippet": "s", "host": "a.b"}]
    explicit = rt.respond("/search بايثون")
    assert explicit["source"] == "search" and explicit["meta"]["query"] == "بايثون"
    natural = rt.respond("دور على افضل مطعم كشري")
    assert natural["source"] == "search" and natural["meta"]["query"] == "افضل مطعم كشري"
    fresh = rt.respond("سعر الدولار النهارده")
    assert fresh["source"] == "search"
    assert len(calls) == 3
    assert rt.fake.prompts == []                      # the provider was never asked


def test_search_failure_is_said_plainly_and_can_be_switched_off(rt):
    def broken(q, n):
        raise RuntimeError("مفيش نت")
    rt.brain.searcher = broken
    result = rt.respond("/search حاجة")
    assert result["source"] == "none" and "مفيش نت" in result["text"]
    rt.settings["search"]["enabled"] = False
    assert rt.brain.web_query("/search حاجة") == ""
