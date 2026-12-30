"""Speaking: what gets said, and that the words never become a command.

Speech lives in `python/echo/speech.py`: the voice skill only listens, and the
Instinct tab and the `voice` capability ask the speaker to read a line.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import speech  # noqa: E402


def test_markup_is_not_read_out():
    said = speech.speakable("## Title\n- **bold** with `code` and https://x.com/a\n"
                            "[docs](http://a.b) end")
    assert "Title" in said and "docs end" in said
    for mark in ("**", "`", "http", "##", "]"):
        assert mark not in said


def test_code_blocks_are_skipped():
    said = speech.speakable("Before\n```py\nprint('hi')\n```\nAfter")
    assert said == "Before After"
    assert "print" not in said


def test_tables_are_not_read_as_pipes():
    said = speech.speakable("a\n| x | y |\nb")
    assert "|" not in said and "\n" not in said


def test_a_long_answer_stops_at_a_sentence():
    text = ("One sentence here. " * 60).strip()
    said = speech.speakable(text)
    assert len(said) <= speech.MAX_CHARS + 1
    assert said.endswith(".")


def test_nothing_said_for_empty_text():
    assert speech.speakable("   ") == ""
    assert speech.Speaker(windows=True).say("   ") == (False, "مفيش كلام يتقال")


def test_the_words_travel_in_the_environment_not_the_command_line(monkeypatch):
    seen = {}

    class Spawn:
        def __init__(self, args, **kwargs):
            seen["args"] = args
            seen["env"] = kwargs.get("env") or {}
            self.pid = 1

        def poll(self):
            return 0

    speaker = speech.Speaker(spawn=Spawn, windows=True)
    started, why = speaker.say("hello there", 0)
    assert started is True and why == ""
    assert "hello there" not in " ".join(str(part) for part in seen["args"])
    assert seen["env"]["ECHO_SAY_TEXT"] == "hello there"
    assert seen["env"]["ECHO_SAY_LANG"] == "en"


def test_nothing_is_said_off_windows():
    started, why = speech.Speaker(windows=False).say("hello")
    assert started is False
    assert why == "الصوت محتاج ويندوز"


def test_a_broken_engine_does_not_raise():
    def boom(*args, **kwargs):
        raise RuntimeError("no powershell")

    started, why = speech.Speaker(spawn=boom, windows=True).say("hi")
    assert started is False
    assert "الصوت" in why
