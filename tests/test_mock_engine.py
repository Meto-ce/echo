"""The offline engine: what it understood runs, what it half-understood is asked.

The rule under test is not "mock answers more". It is that mock never acts on a
guess: a clear reading runs, an unclear one becomes exactly one question in the
thread, and «صح» is what runs it and teaches the engine that sentence.
"""
import shutil
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.mock import meaning                              # noqa: E402
from echo.notch import Notch                               # noqa: E402


@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


@pytest.fixture
def service(notch):
    return notch.mock


def test_the_score_reads_a_phrase_the_way_a_person_would():
    assert meaning.blend("وريني النوافذ المفتوحة", "النوافذ المفتوحة") >= meaning.EXECUTE
    assert meaning.blend("الحاجات المفتوحة عندي", "النوافذ المفتوحة") < meaning.EXECUTE
    assert meaning.blend("ازيك يا سوسو", "حالة النظام") < meaning.REVIEW
    assert meaning.verdict(0.9) == "run" and meaning.verdict(0.5) == "ask" \
        and meaning.verdict(0.1) == "pass"


def test_a_sentence_it_clearly_understood_runs(service):
    reply = service.think("وريني النوافذ المفتوحة")
    assert reply.handled and reply.source == "control"
    assert reply.confidence >= meaning.EXECUTE
    assert service.review.count() == 0                    # no question, it was sure


def test_a_half_understood_sentence_becomes_one_question_and_runs_nothing(service):
    control = service.control()
    before = control.calls
    reply = service.think("الحاجات المفتوحة عندي")
    assert reply.handled and reply.source == "review"
    assert "صح" in reply.text and "غلط" in reply.text
    assert control.calls == before                        # nothing was executed
    assert service.review.count() == 1


def test_saying_sah_runs_it_and_teaches_the_sentence(service):
    service.think("الحاجات المفتوحة عندي")
    reply = service.think("صح")
    assert reply.handled and reply.source in ("control", "learned")
    assert service.review.count() == 0
    again = service.think("الحاجات المفتوحة عندي")
    assert again.handled and again.source == "control"     # it knows it now
    assert again.confidence >= 0.8


def test_saying_ghalat_drops_it_and_nothing_runs(service):
    control = service.control()
    before = control.calls
    service.think("الحاجات المفتوحة عندي")
    reply = service.think("غلط")
    assert reply.handled and service.review.count() == 0
    assert control.calls == before
    again = service.think("الحاجات المفتوحة عندي")
    assert again.source == "review"                        # it asks again, never guesses


def test_a_sentence_it_does_not_know_is_not_its_to_answer(service):
    reply = service.think("ازيك يا سوسو")
    assert not reply.handled and reply.text == ""
    assert service.review.count() == 0


def test_a_step_that_needs_his_word_is_never_put_in_the_queue(service):
    """The engine may ask about a look; it may not line up a delete for «صح»."""
    rows = meaning.catalogue_readings("امسح الملفات القديمة", service.control())
    assert all(row["tier"] != "confirm" for row in rows if row["score"] >= meaning.REVIEW) \
        or not rows


def test_the_question_goes_stale_instead_of_waiting_forever(service):
    item = service.review.add("حاجة", {"cap": "apps.windows", "label": "النوافذ", "score": 0.5})
    item["at"] = time.time() - 1000
    service.review.save()
    assert service.review.pending() is None
    assert service.think("صح").handled is False
