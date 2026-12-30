"""Speaking out loud with the voices Windows already has.

No package and no network: a fixed PowerShell script asks the Windows speech
engine (the newer OneCore voices first, which is where the Arabic ones live,
then the classic System.Speech ones) and plays the result. The words travel in
an environment variable, never inside the script, so nothing in a reply can
turn into a command. One voice at a time: a new line stops the one before.
"""
from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import threading

IS_WINDOWS = sys.platform.startswith("win")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_CHARS = 1500
NO_VOICE_EXIT = 3

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$text = $env:ECHO_SAY_TEXT
$lang = $env:ECHO_SAY_LANG
$rate = [int]$env:ECHO_SAY_RATE
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
    $voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices |
        Where-Object { $_.Language -like "$lang*" } | Select-Object -First 1
    if (-not $voice) { throw 'no onecore voice' }
    $synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
    $synth.Voice = $voice
    try { $synth.Options.SpeakingRate = 1.0 + ($rate * 0.08) } catch {}
    $task = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke(
        $null, @($synth.SynthesizeTextToStreamAsync($text)))
    $task.Wait()
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
    (New-Object System.Media.SoundPlayer $stream).PlaySync()
    exit 0
} catch {}
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice = $synth.GetInstalledVoices() |
    Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like "$lang*" } | Select-Object -First 1
if (-not $voice) { exit 3 }
$synth.SelectVoice($voice.VoiceInfo.Name)
$synth.Rate = $rate
$synth.Speak($text)
"""

_BLOCK = re.compile(r"(`{3,}|~{3,}).*?(\1|\Z)|\[\[echo.*?\[\[/echo\]\]", re.DOTALL)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"https?://\S+")
_MARKS = re.compile(r"[*_#`>|~]+|[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23F1\u231B\u2699\uFE0F]")


def speakable(text) -> str:
    """A reply as it should be heard: no code, no links, no decoration."""
    out = _BLOCK.sub(" ", str(text or ""))
    out = _URL.sub(" ", _LINK.sub(r"\1", out))
    out = " ".join(_MARKS.sub(" ", out).split())
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS].rsplit(" ", 1)[0] + " …"
    return out


def language_of(text: str) -> str:
    """'ar' when most of the letters are Arabic, else 'en'."""
    letters = [ch for ch in str(text) if ch.isalpha()]
    arabic = sum(1 for ch in letters if "\u0600" <= ch <= "\u06ff")
    return "ar" if letters and arabic * 2 >= len(letters) else "en"


def powershell(script: str) -> list:
    """The argument list that runs a fixed script, quoting-proof."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-EncodedCommand", encoded]


class Speaker:
    def __init__(self, spawn=None, windows: bool | None = None) -> None:
        self._spawn = spawn or subprocess.Popen
        self.windows = IS_WINDOWS if windows is None else windows
        self.process = None
        self.problem = ""              # "no_voice" | "failed" | ""
        self._lock = threading.Lock()

    @property
    def speaking(self) -> bool:
        process = self.process
        return process is not None and process.poll() is None

    def say(self, text, rate: int = 0) -> tuple:
        """(started, why not). Returns at once; the voice plays on its own."""
        words = speakable(text)
        if not words:
            return False, "مفيش كلام يتقال"
        if not self.windows:
            return False, "الصوت محتاج ويندوز"
        try:
            rate = max(-5, min(5, int(rate)))
        except (TypeError, ValueError):
            rate = 0
        env = dict(os.environ, ECHO_SAY_TEXT=words, ECHO_SAY_LANG=language_of(words),
                   ECHO_SAY_RATE=str(rate))
        with self._lock:
            self._kill()
            self.problem = ""
            try:
                self.process = self._spawn(
                    powershell(SCRIPT), env=env, creationflags=NO_WINDOW,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
            except Exception as exc:      # noqa: BLE001 - a voice must never take the app down
                self.problem = "failed"
                return False, f"مقدرتش أشغّل الصوت: {exc}"
        return True, ""

    def poll(self) -> str:
        """The problem of a voice that just ended, once; "" otherwise."""
        with self._lock:
            process = self.process
            if process is None or process.poll() is None:
                return ""
            self.process = None
            code = process.returncode
        self.problem = "" if code == 0 else ("no_voice" if code == NO_VOICE_EXIT else "failed")
        return self.problem

    def stop(self) -> bool:
        with self._lock:
            return self._kill()

    def _kill(self) -> bool:
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return False
        try:
            process.kill()
        except OSError:
            return False
        return True


speaker = Speaker()                  # the one voice the whole app shares
