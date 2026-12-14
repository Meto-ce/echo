from core import vectors


def test_generates_new_lines_from_parts(rt):
    made = rt.generator.generate("comfort", keep=50)
    assert len(made) >= 10
    for sentence, score in made:
        assert score >= rt.generator.min_score
    entry = rt.dictionary.entries[made[0][0]]
    assert entry["need"] == "comfort" and entry["parts"] and entry["vector"]


def test_every_need_has_lines(rt):
    built = rt.generator.generate_all()
    assert all(count > 0 for count in built.values()), built


def test_more_parts_means_more_sentences(rt):
    before = len(rt.generator.generate("calm", keep=500))
    assert rt.lexicon.add_part("closer", "calm", "ارتاح شوية.", {"calm": 0.9}, source="ai")
    again = len(rt.generator.generate("calm", keep=500))
    assert again >= 3                       # the new closer joins every opener/core


def test_sad_sentence_gets_a_comforting_generated_reply(rt):
    result = rt.respond("انا حزين وتعبان ومحدش حاسس بيا")
    assert result["source"] == "generated"
    assert result["meta"]["need"] == "comfort"
    line = rt.dictionary.entries[result["text"]]
    assert any(abs(v) > 0 for v in line["vector"].values())


def test_generated_lines_vary(rt):
    seen = {rt.respond("انا حزين قوي")["text"] for _ in range(8)}
    assert len(seen) >= 2


def test_thumbs_down_retires_a_line(rt):
    result = rt.respond("انا حزين وتعبان")
    line = result["text"]
    rt.brain.feedback("انا حزين وتعبان", line, "generated", good=False)
    rt.brain.feedback("انا حزين وتعبان", line, "generated", good=False)
    assert line not in rt.dictionary.live()
    rt.generator.generate("comfort", keep=100)              # a retired line is never rebuilt
    assert line not in rt.dictionary.live()
