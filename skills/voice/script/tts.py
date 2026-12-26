"""Saying things out loud: echo's answers read by a real voice.

Two engines, and the settings page picks one:

``edge``
    Microsoft's neural voices through the edge-tts package - the same voices
    Edge's Read Aloud uses. Arabic sounds like a person. It needs the network
    for the second or two it takes to make the audio, and edge-tts itself
    installs on first use like the rest of echo's pieces.

``system``
    The voices Windows already has, through System.Speech. No network, no
    install, starts instantly, and sounds like 2010.

Nothing here runs unless the user turns "Read answers out loud" on. Speech
never blocks the caller: the chat skill calls ``speak`` on its own thread, so
the notch keeps drawing while the sentence plays.

The text is never put on a command line. It goes to a file, and the script that
runs PowerShell only ever reads that file, so a reply full of quotes, ``$`` or
backticks is just words.
"""
from __future__ import annotations

import asyncio
import importlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_CHARS = 700
DEFAULT_VOICE = "ar-EG-SalmaNeural"
ENGINES = ("edge", "system")
RATES = {"slow": ("-25%", -3), "normal": ("+0%", 0), "fast": ("+20%", 3)}

CODE = re.compile(r"```.*?```", re.S)
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
URL = re.compile(r"https?://\S+")
INLINE = re.compile(r"`([^`]*)`")
HEAD = re.compile(r"^\s*#{1,6}\s*", re.M)
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.M)
MARK = re.compile(r"[*_~]{1,3}")
TABLE = re.compile(r"^\s*\|.*\|\s*$", re.M)
SPACE = re.compile(r"[ \t]+")


def clean(text: str) -> str:
    """The words that get said, without the markup around them."""
    out = str(text or "")
    out = CODE.sub(" ", out)
    out = LINK.sub(r"\1", out)
    out = URL.sub(" ", out)
    out = INLINE.sub(r"\1", out)
    out = TABLE.sub(" ", out)
    out = HEAD.sub("", out)
    out = BULLET.sub("", out)
    out = MARK.sub("", out)
    out = out.replace("\r", " ").replace("\n", " ")
    out = SPACE.sub(" ", out).strip()
    if len(out) > MAX_CHARS:
        cut = out[:MAX_CHARS]
        stop = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"), cut.rfind("،"))
        out = cut[: stop + 1] if stop > 80 else cut.rstrip() + "…"
    return out


def _hidden() -> int:
    """No console window flashing up behind the notch."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _powershell(script: str, timeout: float) -> bool:
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, timeout=timeout, creationflags=_hidden())
    except Exception:
        return False
    return done.returncode == 0


def _ensure(module: str, package: str) -> bool:
    try:
        importlib.import_module(module)
        return True
    except Exception:
        pass
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", package],
                       capture_output=True, timeout=180, creationflags=_hidden())
        importlib.invalidate_caches()
        importlib.import_module(module)
        return True
    except Exception:
        return False


# -- the two engines ------------------------------------------------------

def edge_audio(text: str, voice: str, rate: str, path: Path) -> bool:
    """Make an mp3 with the neural voice. False if it could not be made."""
    if not _ensure("edge_tts", "edge-tts"):
        return False
    try:
        import edge_tts
    except Exception:
        return False

    async def make() -> None:
        talker = edge_tts.Communicate(text, voice, rate=rate)
        await talker.save(str(path))

    try:
        asyncio.run(make())
    except Exception:
        return False
    return path.exists() and path.stat().st_size > 0


def play_script(path: Path, volume: int) -> str:
    """PowerShell that plays an mp3 and waits for it to finish."""
    return (
        "Add-Type -AssemblyName PresentationCore\n"
        "$p = New-Object System.Windows.Media.MediaPlayer\n"
        f"$p.Volume = {max(0.0, min(1.0, volume / 100))}\n"
        f"$p.Open([uri]'{path}')\n"
        "Start-Sleep -Milliseconds 400\n"
        "$p.Play()\n"
        "$wait = 8000\n"
        "if ($p.NaturalDuration.HasTimeSpan) { "
        "$wait = [int]$p.NaturalDuration.TimeSpan.TotalMilliseconds + 500 }\n"
        "Start-Sleep -Milliseconds $wait\n"
        "$p.Close()\n"
    )


def system_script(text_path: Path, rate: int, volume: int) -> str:
    """PowerShell that reads a text file with the voices Windows has."""
    return (
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        f"$s.Rate = {max(-10, min(10, rate))}\n"
        f"$s.Volume = {max(0, min(100, volume))}\n"
        f"$s.Speak([IO.File]::ReadAllText('{text_path}', [Text.Encoding]::UTF8))\n"
    )


def speak(text: str, engine: str = "edge", voice: str = "", rate: str = "normal",
          volume: int = 90, auto_install: bool = True) -> bool:
    """Say it. Returns True when something was actually spoken."""
    said = clean(text)
    if not said:
        return False
    if os.name != "nt":
        return False
    engine = str(engine or "edge").lower()
    if engine not in ENGINES:
        engine = "edge"
    edge_rate, system_rate = RATES.get(str(rate or "normal").lower(), RATES["normal"])
    chosen = str(voice or "").strip() or DEFAULT_VOICE
    if not auto_install and engine == "edge":
        try:
            importlib.import_module("edge_tts")
        except Exception:
            engine = "system"

    folder = Path(tempfile.mkdtemp(prefix="echo-tts-"))
    try:
        if engine == "edge":
            audio = folder / "reply.mp3"
            if edge_audio(said, chosen, edge_rate, audio):
                return _powershell(play_script(audio, int(volume)), timeout=90)
            engine = "system"
        words = folder / "reply.txt"
        words.write_text(said, encoding="utf-8")
        return _powershell(system_script(words, system_rate, int(volume)), timeout=120)
    finally:
        for leftover in folder.glob("*"):
            try:
                leftover.unlink()
            except Exception:
                pass
        try:
            folder.rmdir()
        except Exception:
            pass
