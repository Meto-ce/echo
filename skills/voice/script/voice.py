"""Voice input for the notch: vosk on the microphone, fully offline.

Nothing here talks to a cloud service. The first time it runs it installs
`vosk` and `sounddevice` and downloads a small speech model into
`data/voice/`, then recognises what the microphone hears on this machine.

The models are managed from the skill's settings page (Settings > Skills >
Voice): which ones are installed, how big they are, and which one is used.
"""
from __future__ import annotations

import array
import importlib
import json
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
SAMPLE_RATE = 16000

# The small English model is quick to fetch; Arabic has no small general model,
# so the MGB-2 one (318 MB) is the honest choice.
MODELS = {
    "en": ("vosk-model-small-en-us-0.15",
           "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"),
    "ar": ("vosk-model-ar-mgb2-0.4",
           "https://alphacephei.com/vosk/models/vosk-model-ar-mgb2-0.4.zip"),
}


_KNOWN_SIZE = {"en": "40 MB", "ar": "318 MB"}

# What the wake word listens for: one phrase and everything else thrown away.
# Vosk keeps a grammar this small on a fraction of a core, which is what makes an
# always-on microphone honest rather than expensive.
UNKNOWN = "[unk]"


def matches(text: str, phrase: str) -> bool:
    """True when the transcript holds the wake phrase and not just noise."""
    heard = [word for word in str(text or "").lower().split() if word != UNKNOWN]
    wanted = [word for word in str(phrase or "").lower().split() if word]
    if not heard or not wanted:
        return False
    return all(word in heard for word in wanted)


def _size(count: int) -> str:
    if count >= 1 << 30:
        return f"{count / (1 << 30):.1f} GB"
    if count >= 1 << 20:
        return f"{count / (1 << 20):.0f} MB"
    return f"{max(1, count // 1024)} KB"


class Watcher:
    """The microphone, awake, doing nothing but waiting for one phrase."""

    def __init__(self, data_dir, phrase: str = "echo", language: str = "en",
                 on_wake=None) -> None:
        self.dir = Path(data_dir) / "voice"
        self.phrase = phrase or "echo"
        self.language = language
        self.on_wake = on_wake
        self.running = False
        self.paused = False          # true while a listening session has the mic
        self.status = ""
        self._stop = threading.Event()
        self._thread = None
        self._quiet_until = 0.0

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="echo-wake", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.running = False

    def hold(self, seconds: float = 2.5) -> None:
        """After waking, ignore the microphone: echo's own answer must not wake it."""
        self._quiet_until = time.time() + seconds

    def _run(self) -> None:
        try:
            import json as _json
            from vosk import KaldiRecognizer, Model
            import sounddevice as sd
        except Exception:                       # noqa: BLE001 - no vosk, no wake word
            self.status = "Wake word needs vosk"
            self.running = False
            return
        try:
            name, _url = MODELS.get(self.language) or MODELS["en"]
            folder = self.dir / name
            if not (folder / "conf").is_dir():
                self.status = "No voice model"
                self.running = False
                return
            model = Model(str(folder))
            grammar = _json.dumps([self.phrase, UNKNOWN])
            recogniser = KaldiRecognizer(model, SAMPLE_RATE, grammar)
            self.status = f"Listening for {self.phrase}"

            def audio(indata, frames, time_info, flags) -> None:
                if self._stop.is_set() or self.paused or time.time() < self._quiet_until:
                    return
                try:
                    if recogniser.AcceptWaveform(bytes(indata)):
                        text = _json.loads(recogniser.Result()).get("text", "")
                    else:
                        text = _json.loads(recogniser.PartialResult()).get("partial", "")
                except Exception:               # noqa: BLE001 - a bad frame is not fatal
                    return
                if matches(text, self.phrase):
                    self.hold()
                    hook = self.on_wake
                    if callable(hook):
                        try:
                            hook()
                        except Exception:       # noqa: BLE001
                            pass

            with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=4000, dtype="int16",
                                   channels=1, callback=audio):
                while not self._stop.wait(0.2):
                    pass
        except Exception as exc:                # noqa: BLE001 - show it, do not crash
            self.status = f"Wake: {type(exc).__name__}"
        finally:
            self.running = False
            self.status = ""


class Voice:
    """One microphone, one recogniser, and the text it produces."""

    def __init__(self, data_dir) -> None:
        self.dir = Path(data_dir) / "voice"
        self.status = ""
        self.listening = False
        self.partial = ""
        self._final = ""
        self._stop = threading.Event()
        self._thread = None
        self._models = {}
        self.level = 0.0             # how loud the microphone is right now, 0..1
        self.silence = 2.5           # stop this long after you stop talking; 0 = never
        self.auto_install = True

    # -- what the notch shows ---------------------------------------------
    def take_final(self) -> str:
        text, self._final = self._final, ""
        return text

    # -- start / stop ------------------------------------------------------
    def start(self, language: str = "en") -> None:
        if self.listening:
            return
        self.listening = True
        self.partial = ""
        self._final = ""
        self.status = "Starting"
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(language,),
                                        name="echo-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # -- the worker --------------------------------------------------------
    def _run(self, language: str) -> None:
        try:
            if not self._ensure("vosk") or not self._ensure("sounddevice"):
                self.status = "Voice needs vosk"
                return
            model = self._model(language)
            if model is None:
                self.status = "No voice model"
                return
            from vosk import KaldiRecognizer
            import sounddevice as sd

            recogniser = KaldiRecognizer(model, SAMPLE_RATE)
            self.status = "Listening"

            changed = [time.monotonic()]

            def heard(indata, frames, time_info, flags) -> None:
                if self._stop.is_set():
                    return
                before = self.partial
                try:
                    samples = array.array("h", bytes(indata))
                    if samples:
                        peak = max(max(samples), -min(samples)) / 32768.0
                        self.level = max(peak, self.level * 0.6)
                    if recogniser.AcceptWaveform(bytes(indata)):
                        text = json.loads(recogniser.Result()).get("text", "").strip()
                        if text:
                            self.partial = text
                    else:
                        self.partial = json.loads(recogniser.PartialResult()).get("partial", "") \
                            or self.partial
                except Exception:  # noqa: BLE001 - a bad frame must not kill the mic
                    pass
                if self.partial != before:
                    changed[0] = time.monotonic()

            with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=4000, dtype="int16",
                                   channels=1, callback=heard):
                started = time.monotonic()
                while not self._stop.wait(0.1):
                    now = time.monotonic()
                    if self.silence <= 0:
                        continue
                    # Done talking, or never started: close the microphone by itself.
                    if self.partial and now - changed[0] >= self.silence:
                        break
                    if not self.partial and now - started >= 10.0:
                        break
            text = json.loads(recogniser.FinalResult()).get("text", "").strip()
            self._final = (text or self.partial).strip()
        except Exception as exc:  # noqa: BLE001 - show it, do not crash the notch
            self.status = f"Mic: {type(exc).__name__}"
        finally:
            self.listening = False
            self.level = 0.0
            if self.status == "Listening":
                self.status = ""

    # -- dependencies ------------------------------------------------------
    def _ensure(self, module: str) -> bool:
        try:
            importlib.import_module(module)
            return True
        except ImportError:
            pass
        if not self.auto_install:
            return False
        self.status = f"Installing {module}"
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                            "--disable-pip-version-check", module],
                           capture_output=True, timeout=900, creationflags=NO_WINDOW)
        except Exception:  # noqa: BLE001 - no pip, no voice
            return False
        importlib.invalidate_caches()
        try:
            importlib.import_module(module)
            return True
        except ImportError:
            return False

    # -- the model ---------------------------------------------------------
    def _model(self, language: str):
        name, url = MODELS.get(language) or MODELS["en"]
        cached = self._models.get(name)
        if cached is not None:
            return cached
        folder = self.dir / name
        if not (folder / "conf").is_dir():
            self.dir.mkdir(parents=True, exist_ok=True)
            archive = self.dir / f"{name}.zip"
            try:
                self._download(url, archive)
                with zipfile.ZipFile(archive) as bundle:
                    bundle.extractall(self.dir)
            except Exception as exc:  # noqa: BLE001 - no model, no voice
                self.status = f"Model: {type(exc).__name__}"
                return None
            finally:
                archive.unlink(missing_ok=True)
        from vosk import Model
        self.status = "Loading model"
        model = Model(str(folder))
        self._models[name] = model
        return model

    # -- managing the models ------------------------------------------------
    def installed(self, language: str) -> bool:
        name, _ = MODELS.get(language) or MODELS["en"]
        return (self.dir / name / "conf").is_dir()

    def model_size(self, language: str) -> str:
        """Roughly how big the download is, from the server's own answer."""
        name, url = MODELS.get(language) or MODELS["en"]
        folder = self.dir / name
        if folder.is_dir():
            total = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
            return _size(total)
        return _KNOWN_SIZE.get(language, "")

    def fetch(self, language: str) -> None:
        """Download a model now, from the settings page."""
        name, url = MODELS.get(language) or MODELS["en"]
        folder = self.dir / name
        if (folder / "conf").is_dir():
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        archive = self.dir / f"{name}.zip"
        try:
            self.status = f"Downloading {name}"
            self._download(url, archive)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(self.dir)
            self.status = f"{name} ready"
        except Exception as exc:  # noqa: BLE001 - say what happened, do not crash
            self.status = f"Download failed: {type(exc).__name__}"
        finally:
            archive.unlink(missing_ok=True)
            self._models.pop(name, None)

    def remove(self, language: str) -> None:
        """Delete a model from the disk."""
        import shutil
        name, _ = MODELS.get(language) or MODELS["en"]
        self._models.pop(name, None)
        shutil.rmtree(self.dir / name, ignore_errors=True)
        self.status = f"{name} removed"

    def _download(self, url: str, target: Path) -> None:
        with urllib.request.urlopen(url, timeout=120) as source, open(target, "wb") as out:
            total = int(source.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = source.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    self.status = f"Model {int(done * 100 / total)}%"
