"""
Offline speech-to-text with Vosk.

Needs two optional packages (`vosk`, `sounddevice`) and a Vosk model folder that
you download once from https://alphacephei.com/vosk/models and unzip into
`models/vosk` (the folder that contains `am/`, `conf/` ... or a single folder
holding it). Nothing leaves the computer.

Events go out on the bus as STT: kind = state | partial | final | error.
Untested against a real microphone in this build: it is checked with a fake
recognizer only.
"""
from __future__ import annotations

import json
import queue
import shutil
import stat
import threading
import tempfile
import zipfile
from pathlib import Path

from core.bus import STT, Bus

RATE = 16000


def find_model(path: Path) -> Path | None:
    """The folder that really holds the model: `path` itself, or its only sub-folder that does."""
    path = Path(path)
    if (path / "am").is_dir() or (path / "conf").is_dir():
        return path
    if path.is_dir():
        for child in sorted(path.iterdir()):
            if child.is_dir() and ((child / "am").is_dir() or (child / "conf").is_dir()):
                return child
    return None


def import_vosk_zip(root: Path, archive_path: Path, name: str = "custom") -> tuple[bool, str, Path | None]:
    """Safely extract and validate a Vosk ZIP into models/vosk/<name> (custom by default)."""
    root, archive_path = Path(root), Path(archive_path)
    target = root / "models" / "vosk" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".import-", dir=target.parent))
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.infolist():
                relative = Path(member.filename)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("الملف المضغوط فيه مسار غير آمن")
                mode = member.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError("الملف المضغوط فيه رابط رمزي غير مسموح")
                destination = temp / relative
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output)
        if find_model(temp) is None:
            raise ValueError("الـ ZIP مش موديل Vosk صالح")

        backup = target.with_name(name + ".backup")
        if backup.exists():
            shutil.rmtree(backup)
        if target.exists():
            target.rename(backup)
        try:
            temp.rename(target)
        except Exception:
            if backup.exists():
                backup.rename(target)
            raise
        if backup.exists():
            shutil.rmtree(backup)
        return True, str(target), target
    except Exception as error:
        return False, str(error), None
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def configured_model(settings: dict) -> str:
    """The model path to use: the one set for the chosen language, else the general one."""
    mic = (settings.get("sensors", {}).get("microphone", {}) or {})
    per_language = mic.get("models") or {}
    lang = str(mic.get("language") or "")
    return str(per_language.get(lang) or mic.get("model") or "models/vosk")


def availability(root: Path, settings: dict) -> tuple[bool, str]:
    """(ok, why-not in Arabic)."""
    try:
        import vosk  # noqa: F401
    except Exception:
        return False, "حزمة vosk مش متسطبة: py -m pip install vosk"
    try:
        import sounddevice  # noqa: F401
    except Exception:
        return False, "حزمة sounddevice مش متسطبة: py -m pip install sounddevice"
    configured = Path(configured_model(settings))
    model = find_model(configured if configured.is_absolute() else Path(root) / configured)
    if model is None:
        return False, "نزّل موديل Vosk من alphacephei.com/vosk/models وفكّه في فولدر models/vosk"
    return True, ""


class SpeechListener:
    def __init__(self, bus: Bus, root: Path, settings: dict) -> None:
        self.bus, self.root, self.settings = bus, Path(root), settings
        self.running = False
        self._thread: threading.Thread | None = None
        self._recognizer_factory = None            # tests replace this

    def toggle(self) -> bool:
        self.stop() if self.running else self.start()
        return self.running

    def start(self) -> bool:
        if self.running:
            return True
        if self._recognizer_factory is None:
            ok, why = availability(self.root, self.settings)
            if not ok:
                self.bus.emit(STT, kind="error", text=why)
                return False
        self.running = True
        self._thread = threading.Thread(target=self._run, name="echo-stt", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self.running = False

    # -- worker ----------------------------------------------------------------
    def _make_recognizer(self):
        if self._recognizer_factory is not None:
            return self._recognizer_factory()
        import vosk
        vosk.SetLogLevel(-1)
        configured = Path(configured_model(self.settings))
        model = find_model(configured if configured.is_absolute() else self.root / configured)
        return vosk.KaldiRecognizer(vosk.Model(str(model)), RATE)

    def _run(self) -> None:
        try:
            recognizer = self._make_recognizer()
            audio: queue.Queue = queue.Queue()
            self.bus.emit(STT, kind="state", text="listening")
            stream = None
            if self._recognizer_factory is None:
                import sounddevice
                device = (self.settings.get("sensors", {}).get("microphone", {}) or {}).get("device")
                stream = sounddevice.RawInputStream(
                    samplerate=RATE, blocksize=4000, dtype="int16", channels=1, device=device,
                    callback=lambda data, frames, t, status: audio.put(bytes(data)))
                stream.start()
            try:
                self._loop(recognizer, audio)
            finally:
                if stream is not None:
                    stream.stop()
                    stream.close()
        except Exception as error:
            self.bus.emit(STT, kind="error", text=f"الميكروفون: {type(error).__name__}: {error}")
        finally:
            self.running = False
            self.bus.emit(STT, kind="state", text="stopped")

    def _loop(self, recognizer, audio: queue.Queue) -> None:
        last_partial = ""
        while self.running:
            try:
                data = audio.get(timeout=0.2)
            except queue.Empty:
                if self._recognizer_factory is not None:
                    data = b""                                  # fake recognizers drive themselves
                else:
                    continue
            if recognizer.AcceptWaveform(data):
                text = json.loads(recognizer.Result()).get("text", "").strip()
                if text:
                    self.bus.emit(STT, kind="final", text=text)
                    self.running = False                        # one sentence per press
                    return
            else:
                partial = json.loads(recognizer.PartialResult()).get("partial", "").strip()
                if partial and partial != last_partial:
                    last_partial = partial
                    self.bus.emit(STT, kind="partial", text=partial)
