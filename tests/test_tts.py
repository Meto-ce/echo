"""TTS: what gets said, and that nothing is spoken until it is turned on."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOICE = ROOT / "skills" / "voice" / "script"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tts = _load("echo_tts_test", VOICE / "tts.py")
voice = _load("echo_voice_test", VOICE / "main.py")


class Ctx:
    """Just enough of the skill context for say()."""

    def __init__(self, settings):
        self._settings = settings

    def skill_settings(self, skill_id):
        assert skill_id == "voice"
        return self._settings


def test_markup_is_not_read_out():
    said = tts.clean("## Title\n- **bold** with `code` and https://x.com/a\n"
                     "[docs](http://a.b) end")
    assert said == "Title bold with code and docs end"


def test_code_blocks_are_skipped():
    said = tts.clean("Before\n```py\nprint('hi')\n```\nAfter")
    assert said == "Before After"
    assert "print" not in said


def test_tables_are_skipped():
    assert tts.clean("a\n| x | y |\nb") == "a b"


def test_a_long_answer_stops_at_a_sentence():
    text = ("One sentence here. " * 60).strip()
    said = tts.clean(text)
    assert len(said) <= tts.MAX_CHARS + 1
    assert said.endswith(".")


def test_nothing_said_for_empty_text():
    assert tts.clean("   ") == ""
    assert tts.speak("   ") is False


def test_the_words_never_reach_the_command_line():
    script = tts.system_script(Path("/tmp/x.txt"), 0, 90)
    assert "/tmp/x.txt" in script
    assert "ReadAllText" in script
    # The text itself lives in a file; the script only ever holds its path.
    assert "$s.Speak([IO.File]" in script


def test_scripts_carry_the_chosen_speed_and_volume():
    assert "$s.Rate = -3" in tts.system_script(Path("/tmp/x.txt"), -3, 60)
    assert "$p.Volume = 0.6" in tts.play_script(Path("/tmp/x.mp3"), 60)


def test_off_by_default():
    assert voice.VoiceSkill.say(None, Ctx({}), "hello") is False


def test_it_speaks_when_turned_on(monkeypatch):
    calls = {}

    class Stub:
        @staticmethod
        def speak(text, **kwargs):
            calls["text"] = text
            calls.update(kwargs)
            return True

    monkeypatch.setattr(voice, "_tts", lambda: Stub)
    ctx = Ctx({"speak_replies": True, "speak_engine": "system",
               "speak_voice": "en-US-AriaNeural", "speak_rate": "fast",
               "speak_volume": "60"})
    assert voice.VoiceSkill.say(None, ctx, "**hi** there") is True
    assert calls["text"] == "**hi** there"
    assert calls["engine"] == "system"
    assert calls["voice"] == "en-US-AriaNeural"
    assert calls["rate"] == "fast"
    assert calls["volume"] == 60


def test_a_broken_engine_does_not_raise(monkeypatch):
    def boom():
        raise RuntimeError("no tts.py")

    monkeypatch.setattr(voice, "_tts", boom)
    ctx = Ctx({"speak_replies": True})
    assert voice.VoiceSkill.say(None, ctx, "hi") is False
