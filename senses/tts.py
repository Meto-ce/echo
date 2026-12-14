"""
Voice out: speak a reply with whatever the computer already has. Nothing is downloaded.

  Windows  PowerShell + System.Speech (text goes in through stdin, never into the command line)
  Linux    espeak-ng / espeak / spd-say when present
  macOS    say

`speak` returns at once; `on_done` fires when the sound ends so echo can listen again.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading

CULTURES = {"ar": "ar-EG", "en": "en-US", "fr": "fr-FR", "de": "de-DE", "es": "es-ES"}
SCRIPT = (
    "Add-Type -AssemblyName System.Speech;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "try{$c=[Globalization.CultureInfo]$env:ECHO_CULTURE;$s.SelectVoiceByHints('NotSet','NotSet',0,$c)}catch{};"
    "$s.Speak([Console]::In.ReadToEnd())"
)


def clean(text: str) -> str:
    """Strip what sounds silly when read out: links, markup, emoji."""
    text = re.sub(r"https?://\S+", "", text or "")
    text = re.sub(r"[*_`#>|~]+", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)
    return " ".join(text.split())


class Speaker:
    def __init__(self, runner=None) -> None:
        self._runner = runner                   # tests: callable(text, lang) -> None (blocking)
        self._proc: subprocess.Popen | None = None
        self.speaking = False
        self._lock = threading.Lock()

    def available(self) -> bool:
        if self._runner is not None:
            return True
        if sys.platform == "win32":
            return shutil.which("powershell") is not None
        return any(shutil.which(c) for c in ("espeak-ng", "espeak", "say", "spd-say"))

    def speak(self, text: str, lang: str = "ar", on_done=None) -> bool:
        text = clean(text)[:1200]
        if not text or not self.available():
            if on_done:
                on_done()
            return False
        self.stop()
        threading.Thread(target=self._say, args=(text, lang, on_done), name="echo-tts", daemon=True).start()
        return True

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def _say(self, text: str, lang: str, on_done) -> None:
        self.speaking = True
        try:
            if self._runner is not None:
                self._runner(text, lang)
            else:
                self._system(text, lang)
        except Exception:
            pass
        finally:
            self.speaking = False
            if on_done:
                on_done()

    def _system(self, text: str, lang: str) -> None:
        env = None
        if sys.platform == "win32":
            import os
            env = {**os.environ, "ECHO_CULTURE": CULTURES.get(lang, "en-US")}
            command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT]
            stdin = text
        elif shutil.which("say"):
            command, stdin = ["say"], text
        elif shutil.which("espeak-ng") or shutil.which("espeak"):
            command, stdin = [shutil.which("espeak-ng") or shutil.which("espeak"), "-v", lang, "--stdin"], text
        else:
            command, stdin = ["spd-say", "-l", lang, "-e"], text
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8")
        with self._lock:
            self._proc = proc
        try:
            proc.communicate(stdin, timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
