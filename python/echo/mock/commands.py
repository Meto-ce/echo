"""Things echo can just do, without asking anyone.

Each entry is a set of phrases that mean the same thing and the action behind
them. It runs on this machine, instantly and offline - which is what makes the
notch feel like part of the system rather than a chat window.
"""
from __future__ import annotations

import ctypes
import sys

from .. import apps

# name, the phrases, the action it falls back to, the line it says back, and the
# capability it uses when the control skill is there. The capability is the real
# implementation: the fallback only runs in a test or with the skill switched
# off, so mock does not keep a second copy of the volume code.
COMMANDS = (
    ("volume up", ("ارفع الصوت", "علي الصوت", "صوت اعلى", "volume up", "louder", "turn it up"),
     lambda notch: notch.system.volume_step(1), "عليت الصوت",
     ("system.volume", {"action": "up"})),
    ("volume down", ("وطي الصوت", "صوت اوطى", "volume down", "quieter", "turn it down"),
     lambda notch: notch.system.volume_step(-1), "وطيت الصوت",
     ("system.volume", {"action": "down"})),
    ("mute", ("اكتم", "كتم الصوت", "mute", "silence"), lambda notch: notch.system.toggle_mute(),
     "ظبطت الكتم", ("system.volume", {"action": "mute"})),
    ("brightness up", ("نور الشاشة", "زد السطوع", "brightness up", "brighter"),
     lambda notch: notch.system.brightness_step(1), "نورت الشاشة",
     ("system.brightness", {"action": "up"})),
    ("brightness down", ("وطي السطوع", "السطوع اوطى", "brightness down", "dimmer"),
     lambda notch: notch.system.brightness_step(-1), "وطيت السطوع",
     ("system.brightness", {"action": "down"})),
    ("wifi", ("الواي فاي", "wifi", "wi-fi"), lambda notch: notch.system.wifi_toggle(),
     "ظبطت الواي فاي", ("system.wifi", {})),
    ("network", ("اعدادات الشبكة", "network settings", "bluetooth"),
     lambda notch: notch.system.open_network_settings(), "فتحت إعدادات الشبكة",
     ("system.settings", {"page": "network"})),
    ("lock", ("اقفل الشاشة", "قفل الشاشة", "lock the screen", "lock screen"),
     lambda notch: _lock(), "قفلت الشاشة"),
)


# Sentences that are really one capability of the control skill. mock asks the
# catalogue for the tier, so anything that needs his «تأكيد» is refused here
# with the reason instead of running.
CONTROL = (
    (("سكرين شوت", "خد سكرين شوت", "screenshot", "take a screenshot", "screen shot"),
     "screen.shot", {}),
    (("حالة النظام", "حالة الجهاز", "اخبار الجهاز", "system status", "system state"),
     "system.status", {}),
    (("المساحه", "مساحة الديسك", "disk space", "disk check"), "system.status", {}),
    (("النوافذ المفتوحه", "البرامج المفتوحه", "open windows", "open apps"),
     "apps.windows", {}),
)


def control_request(text: str):
    """(capability, parameters) for a sentence that is one capability, or None."""
    lowered = str(text or "").lower().strip()
    if not lowered:
        return None
    for phrases, cap, params in CONTROL:
        if any(phrase in lowered for phrase in phrases):
            return cap, dict(params)
    return None


# Sentences that are really a request for one of echo's own skills.
SKILL_COMMANDS = (
    (("شغل الموسيقى", "كمل الموسيقى", "play music", "resume"), "media", "playpause", "شغلت الموسيقى"),
    (("وقف الموسيقى", "اقفل الموسيقى", "pause music", "pause"), "media", "playpause", "وقفت الموسيقى"),
    (("الاغنية اللي بعدها", "التالي", "next track"), "media", "next", "اللي بعدها"),
    (("الاغنية اللي قبلها", "اللي قبلها", "previous track"), "media", "prev", "اللي قبلها"),
)


def control_skill(ctx):
    """The control skill, when this machine has it."""
    notch = getattr(ctx, "notch", None)
    skill = getattr(notch, "by_id", {}).get("control") if notch is not None else None
    if skill is None or getattr(skill, "error", "") or not getattr(skill, "enabled", True):
        return None
    return getattr(skill, "instance", None)


def run(ctx, text: str):
    """(handled, reply) for a sentence that asks echo to do something."""
    lowered = str(text or "").lower().strip()
    if not lowered:
        return False, ""
    for entry in COMMANDS:
        name, phrases, action, reply = entry[:4]
        capability = entry[4] if len(entry) > 4 else None
        if not any(phrase in lowered for phrase in phrases):
            continue
        control = control_skill(ctx) if capability else None
        if control is not None:
            result = control.call(capability[0], dict(capability[1]), via="mock")
            if result.get("ok"):
                return True, str(result.get("out") or reply)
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
