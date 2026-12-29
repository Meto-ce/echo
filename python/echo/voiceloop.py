"""Wake word, command, action, spoken answer - with the notch closed.

The voice skill owns the microphone; this owns what happens to the words.
Saying the wake word while echo is talking cuts it off and listens (barge-in).
Voice can stop and cancel, but it cannot confirm: a destructive step waits for
the word to be typed, in the notch or from the phone, because a microphone
hears the television too.
"""
from __future__ import annotations

from . import speech
from .commands import CANCEL_WORDS, CONFIRM_WORDS, normalise

STOP_WORDS = frozenset({"وقف", "اسكت", "كفايه", "خلاص", "stop", "quiet"})
TYPE_IT = "دي محتاجة تأكيد مكتوب. اكتب تأكيد في النوتش أو من الموبايل"


class VoiceLoop:
    def __init__(self, notch) -> None:
        self.notch = notch
        self.state = "idle"               # idle | listening
        self.voice = None                 # the engine while we are listening

    @property
    def active(self) -> bool:
        return self.state == "listening"

    def wake(self, skill) -> None:
        speech.speaker.stop()             # barge-in
        if self.active:
            return
        self.voice = skill.voice
        self.state = "listening"
        self.notch.flash = ("سامعك", 2.0)
        skill.start()

    def step(self) -> None:
        if not self.active or self.voice is None or self.voice.listening:
            return
        engine, self.voice, self.state = self.voice, None, "idle"
        heard = str(engine.take_final() or "").strip()
        if heard:
            self.handle(heard)
        else:
            status = str(getattr(engine, "status", "") or "")
            self.notch.flash = (status or "ما سمعتش حاجة", 2.0)

    def cancel(self) -> None:
        if self.voice is not None:
            self.voice.stop()
        self.voice, self.state = None, "idle"

    def speak(self, line: str) -> None:
        self.notch.flash = (" ".join(str(line).split())[:40], 3.0)
        started, why = speech.speaker.say(line)
        if not started:                   # never silent: what cannot be heard is shown
            self.notch.notify("echo", f"{line[:120]} — ({why})", icon="chat", tab="chat")

    def handle(self, heard: str) -> None:
        word = normalise(heard)
        if word in STOP_WORDS:
            self.notch.stop_all()
            self.notch.flash = ("⛔ وقفت", 2.0)
            return
        router = self.notch.commands
        if router.pending is not None:
            if word in CANCEL_WORDS:
                router.confirm(heard)
                self.speak("لغيتها")
                return
            if word in CONFIRM_WORDS:
                self.speak(TYPE_IT)
                return
        spoken = []

        def say(line: str) -> None:
            spoken.append(line)
            self.notch.chain.announce(line)
            if line.startswith("⚠"):
                self.speak(line)
            elif router.pending is not None and router.pending["command"].ident == "plan.confirm":
                self.speak(TYPE_IT)

        mock = getattr(self.notch, "mock", None)
        thought = mock.think(heard, say=say) if mock is not None else None
        if thought is not None and thought.handled:
            self.notch.chain.announce(f"🎙 {heard}\n{thought.text}")
            self.speak(TYPE_IT if router.pending is not None else thought.text)
            return

        def done(outcome) -> None:
            self.notch.chain.deliver(heard, outcome)
            self.speak(outcome.reply)

        self.notch.chain.submit(heard, done, say=say, source="voice")
