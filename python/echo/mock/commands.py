"""Things echo can just do, without asking anyone.

Each entry is a set of phrases that mean the same thing and the action behind
them. It runs on this machine, instantly and offline - which is what makes the
notch feel like part of the system rather than a chat window.
"""
from __future__ import annotations

import ctypes
import sys

from .. import apps

COMMANDS = (
    ("volume up", ("ارفع الصوت", "علي الصوت", "صوت اعلى", "volume up", "louder", "turn it up"),
     lambda notch: notch.system.volume_step(1), "عليت الصوت"),
    ("volume down", ("وطي الصوت", "صوت اوطى", "volume down", "quieter", "turn it down"),
     lambda notch: notch.system.volume_step(-1), "وطيت الصوت"),
    ("mute", ("اكتم", "كتم الصوت", "mute", "silence"), lambda notch: notch.system.toggle_mute(),
     "ظبطت الكتم"),
    ("brightness up", ("نور الشاشة", "زد السطوع", "brightness up", "brighter"),
     lambda notch: notch.system.brightness_step(1), "نورت الشاشة"),
    ("brightness down", ("وطي السطوع", "السطوع اوطى", "brightness down", "dimmer"),
     lambda notch: notch.system.brightness_step(-1), "وطيت السطوع"),
    ("wifi", ("الواي فاي", "wifi", "wi-fi"), lambda notch: notch.system.wifi_toggle(),
     "ظبطت الواي فاي"),
    ("network", ("اعدادات الشبكة", "network settings", "bluetooth"),
     lambda notch: notch.system.open_network_settings(), "فتحت إعدادات الشبكة"),
    ("lock", ("اقفل الشاشة", "قفل الشاشة", "lock the screen", "lock screen"),
     lambda notch: _lock(), "قفلت الشاشة"),
)


# Sentences that are really a request for one of echo's own skills.
SKILL_COMMANDS = (
    (("شغل الموسيقى", "كمل الموسيقى", "play music", "resume"), "media", "playpause", "شغلت الموسيقى"),
    (("وقف الموسيقى", "اقفل الموسيقى", "pause music", "pause"), "media", "playpause", "وقفت الموسيقى"),
    (("الاغنية اللي بعدها", "التالي", "next track"), "media", "next", "اللي بعدها"),
    (("الاغنية اللي قبلها", "اللي قبلها", "previous track"), "media", "prev", "اللي قبلها"),
)


def run(ctx, text: str):
    """(handled, reply) for a sentence that asks echo to do something."""
    lowered = str(text or "").lower().strip()
    if not lowered:
        return False, ""
    for name, phrases, action, reply in COMMANDS:
        if any(phrase in lowered for phrase in phrases):
            try:
                action(ctx.notch)
            except Exception:  # noqa: BLE001 - a failed action must not break chat
                return True, "مش عارفة أنفذها دلوقتي"
            return True, reply
    notch = getattr(ctx, "notch", None)
    for phrases, skill_id, action, reply in SKILL_COMMANDS:
        if any(phrase in lowered for phrase in phrases):
            skill = getattr(notch, "by_id", {}).get(skill_id) if notch is not None else None
            if skill is not None and not skill.error and skill.action(ctx, action, 0.0, 0.0):
                return True, reply
            break
    if lowered.startswith(("افتح ", "open ")):
        target = lowered.split(" ", 1)[1].strip()
        if target and apps.focus(target):
            return True, f"فتحت {target}"
    return False, ""


def _lock() -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        return bool(ctypes.windll.user32.LockWorkStation())
    except Exception:  # noqa: BLE001 - no lock on this machine
        return False
