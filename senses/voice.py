"""
Voice in: one microphone stream that can wait for a wake word, then listen to a sentence.

Modes
  wake    cheap recogniser limited to the wake words ("ايكو", "echo" ...); nothing else is transcribed
  listen  full recogniser for one sentence; partial text streams out as you talk

Everything runs offline on Vosk and nothing is stored. A mute switch drops the
audio before it reaches any recogniser, and `hold` pauses it while echo is
speaking so it does not hear itself.

Bus events (STT topic): kind = state | wake | partial | final | error.
state.text is one of: wake, listening, idle, muted.

Untested against a real microphone in this build; the loop is exercised with a
scripted audio source and fake recognisers.
"""
from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path

from core.bus import STT, Bus
from senses.stt import RATE, availability, find_model

DEFAULT_WAKE = ("ايكو", "اكو", "ايكوا", "echo", "hey echo")
LISTEN_PATIENCE = 7.0          # seconds of silence after the wake word before giving up
MAX_SENTENCE = 25.0


def pick_model(root: Path, settings: dict, lang: str) -> Path | None:
    """Model folder for a language: sensors.microphone.models[lang], else .model, else models/vosk."""
    cfg = (settings.get("sensors", {}) or {}).get("microphone", {}) or {}
    candidates = [(cfg.get("models") or {}).get(lang), cfg.get("model"), "models/vosk"]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        found = find_model(path if path.is_absolute() else Path(root) / path)
        if found is not None:
            return found
    return None


def heard_wake_word(text: str, words) -> bool:
    text = (text or "").lower()
    return any(w.lower() in text for w in words)


class Voice:
    def __init__(self, bus: Bus, root: Path, settings: dict, factory=None, source=None) -> None:
        self.bus, self.root, self.settings = bus, Path(root), settings
        self.running = False
        self.mode = "idle"
        self.muted = False
        self.held = False
        self.lang = "ar"
        self._factory = factory            # (mode, lang) -> recogniser; tests inject
        self._source = source              # iterator of audio chunks; tests inject
        self._thread: threading.Thread | None = None
        self._want: str | None = None      # mode requested from another thread
        self._models: dict[str, object] = {}

    # -- control (any thread) ---------------------------------------------------
    @property
    def wake_words(self) -> tuple:
        cfg = (self.settings.get("sensors", {}) or {}).get("microphone", {}) or {}
        return tuple(cfg.get("wake_words") or DEFAULT_WAKE)

    def start(self, mode: str = "wake") -> bool:
        """Start the stream in `mode`; if already running, just switch mode."""
        if self.running:
            self._want = mode
            return True
        if self._factory is None:
            ok, why = availability(self.root, self.settings)
            if not ok:
                self.bus.emit(STT, kind="error", text=why)
                return False
        self.running = True
        self._want = mode
        self._thread = threading.Thread(target=self._run, name="echo-voice", daemon=True)
        self._thread.start()
        return True

    def listen(self) -> bool:
        return self.start("listen")

    def stop(self) -> None:
        self.running = False

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)
        self.bus.emit(STT, kind="state", text="muted" if self.muted else self.mode)

    def hold(self, held: bool) -> None:
        self.held = bool(held)

    def set_language(self, lang: str) -> None:
        if lang and lang != self.lang:
            self.lang = lang
            if self.running:
                self._want = self.mode if self.mode in ("wake", "listen") else "wake"

    # -- worker -----------------------------------------------------------------
    def _recognizer(self, mode: str):
        if self._factory is not None:
            return self._factory(mode, self.lang)
        import vosk
        vosk.SetLogLevel(-1)
        model = self._models.get(self.lang)
        if model is None:
            path = pick_model(self.root, self.settings, self.lang)
            model = self._models[self.lang] = vosk.Model(str(path))
        if mode == "wake":
            grammar = json.dumps(list(self.wake_words) + ["[unk]"], ensure_ascii=False)
            return vosk.KaldiRecognizer(model, RATE, grammar)
        return vosk.KaldiRecognizer(model, RATE)

    def _chunks(self):
        """Yield audio chunks; ends when the voice stops. Real input comes from sounddevice."""
        if self._source is not None:
            yield from self._source
            return
        import sounddevice
        pipe: queue.Queue = queue.Queue()
        device = ((self.settings.get("sensors", {}) or {}).get("microphone", {}) or {}).get("device")
        stream = sounddevice.RawInputStream(samplerate=RATE, blocksize=4000, dtype="int16", channels=1,
                                            device=device, callback=lambda d, f, t, s: pipe.put(bytes(d)))
        stream.start()
        try:
            while self.running:
                try:
                    yield pipe.get(timeout=0.25)
                except queue.Empty:
                    yield b""
        finally:
            stream.stop()
            stream.close()

    def _enter(self, mode: str):
        self.mode = mode
        self._entered = time.time()
        self._last_voice = time.time()
        self._last_partial = ""
        recogniser = self._recognizer(mode)
        self.bus.emit(STT, kind="state", text="muted" if self.muted else ("wake" if mode == "wake" else "listening"))
        return recogniser

    def _run(self) -> None:
        try:
            recogniser = self._enter(self._want or "wake")
            self._want = None
            for chunk in self._chunks():
                if not self.running:
                    break
                if self._want is not None:
                    recogniser = self._enter(self._want)
                    self._want = None
                if self.muted or self.held:
                    continue
                recogniser = self._feed(recogniser, chunk)
        except Exception as error:
            self.bus.emit(STT, kind="error", text=f"الميكروفون: {type(error).__name__}: {error}")
        finally:
            self.running = False
            self.mode = "idle"
            self.bus.emit(STT, kind="state", text="idle")

    def _feed(self, recogniser, chunk: bytes):
        now = time.time()
        if recogniser.AcceptWaveform(chunk):
            text = json.loads(recogniser.Result()).get("text", "").strip()
            if self.mode == "wake":
                if heard_wake_word(text, self.wake_words):
                    return self._woke()
            elif text:
                self.bus.emit(STT, kind="final", text=text)
                return self._enter("wake") if self._wake_enabled() else self._stop_listening()
        else:
            partial = json.loads(recogniser.PartialResult()).get("partial", "").strip()
            if self.mode == "wake":
                if partial and heard_wake_word(partial, self.wake_words):
                    return self._woke()
            elif partial and partial != self._last_partial:
                self._last_partial = partial
                self._last_voice = now
                self.bus.emit(STT, kind="partial", text=partial)
        if self.mode == "listen" and (now - self._last_voice > LISTEN_PATIENCE or now - self._entered > MAX_SENTENCE):
            self.bus.emit(STT, kind="state", text="idle")
            return self._enter("wake") if self._wake_enabled() else self._stop_listening()
        return recogniser

    def _woke(self):
        self.bus.emit(STT, kind="wake", text="wake")
        return self._enter("listen")

    def _wake_enabled(self) -> bool:
        cfg = (self.settings.get("sensors", {}) or {}).get("microphone", {}) or {}
        return bool(cfg.get("wake_word", False))

    def _stop_listening(self):
        self.running = False
        return None
