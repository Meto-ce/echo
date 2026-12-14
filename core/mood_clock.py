"""Echo's background mood: it follows the time of day and how you have been using it. Pure, so it is testable."""
from __future__ import annotations

from datetime import datetime


def ambient_mood(now: datetime, messages_last_hour: int = 0, session_minutes: float = 0.0,
                 idle_minutes: float = 0.0) -> tuple[str, float] | None:
    """(mood dimension, strength 0..1) or None for 'nothing in particular'.

    Dimensions are the ones ui.eyes.MOOD_STYLE knows.
    """
    hour = now.hour + now.minute / 60.0
    if session_minutes > 180:
        return "fatigue", 0.6                       # you have been at it for hours
    if messages_last_hour >= 25:
        return "energy", 0.8                        # a lively conversation
    if hour >= 23 or hour < 5:
        return "fatigue", 0.7 if messages_last_hour < 5 else 0.45
    if 5 <= hour < 10:
        return ("joy", 0.5) if idle_minutes < 30 else ("calm", 0.4)
    if 10 <= hour < 17:
        if messages_last_hour >= 8:
            return "focus", 0.6
        if idle_minutes > 90:
            return "boredom", 0.4
        return None
    if 17 <= hour < 21:
        return "calm", 0.5
    return "calm", 0.7                               # 21-23: winding down
