"""The keyboard: typing text, and pressing keys.

Text is sent as Unicode characters, so Arabic arrives as written whatever the
keyboard layout is, no IME tries to compose it and the clipboard is left alone.
``method="paste"`` is there for the program that only understands Ctrl+V.

Both refuse to type into echo itself, and typing stops the moment another
window comes to the front. A key press is the confirm tier - ctrl+w closes a
document, alt+f4 ends a program, and echo cannot know which window is in front.
"""
from __future__ import annotations

from echo import desktop

NO_KEYS = "الكيبورد مش متاح على النظام ده"
IN_ECHO = "النوتش هو اللي قدام — حدد البرنامج في window أو دوس عليه الأول"
CHUNK = 24

VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "printscreen": 0x2C,
}
for _letter in "abcdefghijklmnopqrstuvwxyz":
    VK[_letter] = ord(_letter.upper())
for _digit in "0123456789":
    VK[_digit] = ord(_digit)
for _number in range(1, 13):
    VK[f"f{_number}"] = 0x6F + _number


def _aim(window) -> tuple:
    """(the window that will receive the keys, why it cannot)."""
    desk = desktop.current
    if window:
        if not desk.focus(str(window)):
            return None, f"مفيش نافذة مفتوحة بالاسم ده: {window}"
        front = desk.foreground()
        if not desktop.matches_window(front, window):
            return None, f"ويندوز مخلاش {window} يبقى قدام — دوس عليه بإيدك وجرب تاني"
        return front, ""
    front = desk.foreground()
    if front is None:
        return None, "مفيش نافذة قدام أكتب فيها"
    if front[1].lower() == desktop.HOST_EXE:
        return None, IN_ECHO
    return front, ""


def type_tier(ctx, guard, text, window="", method="auto"):
    """A line break presses Enter, which can run or send what was typed."""
    return "confirm" if any(c in str(text or "") for c in "\r\n") else "control"


def type(ctx, guard, text, window="", method="auto"):
    """Type text into the window in front, or into the one named."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_KEYS}
    body = str(text or "").replace("\r\n", "\n")
    if not body:
        return {"ok": False, "out": "مفيش كلام أكتبه"}
    if type_tier(ctx, guard, body) == "confirm" and not guard.confirmed:
        return {"ok": False, "held": True, "out": "كتابة أكتر من سطر محتاجة تأكيدك"}
    front, problem = _aim(window)
    if problem:
        return {"ok": False, "out": problem}
    if str(method).lower() == "paste":
        from echo import apps
        if not apps.paste(body):
            return {"ok": False, "out": "مقدرتش ألزق في البرنامج اللي قدام"}
        return {"ok": True, "out": f"لزقت {len(body)} حرف (الحافظة اتغيرت)"}
    sent = 0
    for start in range(0, len(body), CHUNK):
        if guard.stopped():
            return {"ok": False, "out": f"⛔ وقفت بعد {sent} حرف"}
        now = desktop.current.foreground()
        if now is None or now[0] != front[0]:
            return {"ok": False, "out": f"النافذة اتغيرت — وقفت بعد {sent} حرف"}
        part = body[start:start + CHUNK]
        if not desktop.current.send_text(part):
            return {"ok": False, "out": f"ويندوز رفض الكتابة بعد {sent} حرف (البرنامج ممكن يكون "
                                        "شغال كمسؤول)"}
        sent += len(part)
        desktop.current.sleep(0.01)
    return {"ok": True, "out": f"كتبت {sent} حرف في {front[2] or front[1]}"}


def press(ctx, guard, keys, window=""):
    """Press a key or a combination: ``enter``, ``ctrl+s``, ``alt+f4``."""
    if not desktop.current.available:
        return {"ok": False, "out": NO_KEYS}
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "ضغط المفاتيح محتاج تأكيدك"}
    parts = [part.strip().lower() for part in str(keys or "").split("+") if part.strip()]
    codes = []
    for part in parts:
        code = VK.get(part)
        if code is None:
            return {"ok": False, "out": f"مفتاح مش معروف: {part}"}
        codes.append(code)
    if not codes:
        return {"ok": False, "out": "مفيش مفاتيح"}
    _front, problem = _aim(window)
    if problem:
        return {"ok": False, "out": problem}
    if not desktop.current.press(codes):
        return {"ok": False, "out": "ويندوز رفض الضغطة (البرنامج ممكن يكون شغال كمسؤول)"}
    return {"ok": True, "out": f"ضغطت {'+'.join(parts)}"}
