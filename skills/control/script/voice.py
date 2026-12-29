"""The voice: say a line out loud with Windows' own speech, or stop it."""
from __future__ import annotations


def say(ctx, guard, text, rate=0):
    """Read a line aloud. It returns as soon as the voice starts."""
    from echo import speech
    started, why = speech.speaker.say(text, rate)
    return {"ok": started, "out": "بقولها بصوت" if started else why}


def stop(ctx, guard):
    """Cut the voice off."""
    from echo import speech
    return {"ok": True, "out": "سكت" if speech.speaker.stop() else "مفيش صوت شغال"}
