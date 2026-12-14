import json
import time

from core.bus import Bus, STT
from senses import tts, voice


class Scripted:
    """A fake Kaldi: each chunk is a tag telling it what to 'hear'."""

    def __init__(self, mode):
        self.mode, self.last = mode, ""

    def AcceptWaveform(self, data):
        self.last = data.decode()
        return self.last.startswith("final:")

    def Result(self):
        return json.dumps({"text": self.last.split(":", 1)[1]})

    def PartialResult(self):
        return json.dumps({"partial": self.last.split(":", 1)[1] if self.last.startswith("part:") else ""})


def run(chunks, settings=None, mode="wake"):
    bus, events = Bus(), []
    bus.on(STT, lambda **p: events.append((p["kind"], p["text"])))
    settings = settings or {"sensors": {"microphone": {"wake_word": True}}}

    def source():
        for chunk in chunks:
            time.sleep(0.01)
            yield chunk.encode()
    v = voice.Voice(bus, ".", settings, factory=lambda mode, lang: Scripted(mode), source=source())
    v.start(mode)
    for _ in range(100):
        if not v.running:
            break
        time.sleep(0.02)
    return events, v


def test_wake_word_then_sentence_then_back_to_waiting():
    events, _ = run(["part:كلام عادي", "final:كلام عادي", "part:ايكو", "part:افتح", "part:افتح الكروم", "final:افتح الكروم", "final:ايكو"])
    kinds = [k for k, _ in events]
    assert ("wake", "wake") in events
    assert kinds.index("wake") < kinds.index("partial") < kinds.index("final")
    assert ("final", "افتح الكروم") in events
    assert ("state", "listening") in events and events.count(("state", "wake")) >= 2   # waits again after the sentence


def test_chatter_without_the_wake_word_is_ignored():
    events, _ = run(["part:بنتكلم في حاجة", "final:بنتكلم في حاجة", "final:تاني"])
    assert not [e for e in events if e[0] in ("wake", "final", "partial")]


def test_muted_audio_never_reaches_a_recogniser():
    bus, events = Bus(), []
    bus.on(STT, lambda **p: events.append((p["kind"], p["text"])))
    v = voice.Voice(bus, ".", {"sensors": {"microphone": {"wake_word": True}}},
                    factory=lambda m, l: Scripted(m), source=iter(["part:ايكو".encode()] * 5))
    v.muted = True
    v.start("wake")
    for _ in range(50):
        if not v.running:
            break
        time.sleep(0.02)
    assert not [e for e in events if e[0] == "wake"]
    v2 = voice.Voice(bus, ".", {}, factory=lambda m, l: Scripted(m), source=iter([]))
    v2.set_muted(True)
    assert ("state", "muted") in events


def test_one_shot_listen_without_wake_word_stops_after_the_sentence():
    events, v = run(["part:ازيك", "final:ازيك"], settings={"sensors": {"microphone": {"wake_word": False}}}, mode="listen")
    assert ("final", "ازيك") in events and not v.running


def test_pick_model_prefers_the_language(tmp_path):
    (tmp_path / "m_ar" / "am").mkdir(parents=True)
    (tmp_path / "m_en" / "am").mkdir(parents=True)
    settings = {"sensors": {"microphone": {"models": {"ar": "m_ar", "en": "m_en"}}}}
    assert voice.pick_model(tmp_path, settings, "en").name == "m_en"
    assert voice.pick_model(tmp_path, settings, "ar").name == "m_ar"


def test_tts_cleans_text_and_reports_when_done():
    spoken, done = [], []
    speaker = tts.Speaker(runner=lambda text, lang: spoken.append((text, lang)))
    assert speaker.speak("**تمام** 😀 شوف https://x.y/z دلوقتي", "ar", on_done=lambda: done.append(1))
    for _ in range(50):
        if done:
            break
        time.sleep(0.02)
    assert spoken == [("تمام شوف دلوقتي", "ar")] and done == [1] and not speaker.speaking
