"""The icon set: one visual language on a 24 x 24 grid.

Every icon is line art with the same weight and round joins (transport glyphs
are solid). The data is absolute M/L/C/Q/Z path commands, which the host turns
into Direct2D geometry once and then only scales, so icons stay sharp at any
size and cost a single draw call each.
"""
from __future__ import annotations

_K = 0.5523


def _f(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _pts(*values) -> str:
    return " ".join(_f(v) for v in values)


def circle(cx: float, cy: float, r: float) -> str:
    k = r * _K
    return (f"M{_pts(cx + r, cy)}"
            f"C{_pts(cx + r, cy + k, cx + k, cy + r, cx, cy + r)}"
            f"C{_pts(cx - k, cy + r, cx - r, cy + k, cx - r, cy)}"
            f"C{_pts(cx - r, cy - k, cx - k, cy - r, cx, cy - r)}"
            f"C{_pts(cx + k, cy - r, cx + r, cy - k, cx + r, cy)}Z")


def box(x: float, y: float, w: float, h: float, r: float = 0.0) -> str:
    if r <= 0:
        return f"M{_pts(x, y)}L{_pts(x + w, y)}L{_pts(x + w, y + h)}L{_pts(x, y + h)}Z"
    c = r * (1 - _K)
    right, bottom = x + w, y + h
    return (f"M{_pts(x + r, y)}L{_pts(right - r, y)}"
            f"C{_pts(right - c, y, right, y + c, right, y + r)}L{_pts(right, bottom - r)}"
            f"C{_pts(right, bottom - c, right - c, bottom, right - r, bottom)}L{_pts(x + r, bottom)}"
            f"C{_pts(x + c, bottom, x, bottom - c, x, bottom - r)}L{_pts(x, y + r)}"
            f"C{_pts(x, y + c, x + c, y, x + r, y)}Z")


def line(*values) -> str:
    """An open polyline through x, y pairs."""
    head, rest = values[:2], values[2:]
    return "M" + _pts(*head) + "".join("L" + _pts(*rest[i:i + 2]) for i in range(0, len(rest), 2))


def poly(*values) -> str:
    return line(*values) + "Z"


def dot(cx: float, cy: float, r: float = 0.35) -> str:
    return circle(cx, cy, r)


# name -> (stroked path data, filled path data)
ICONS = {
    "play": ("", poly(7, 4.5, 19.5, 12, 7, 19.5)),
    "pause": ("", box(6, 4.5, 4.2, 15, 1.4) + box(13.8, 4.5, 4.2, 15, 1.4)),
    "next": ("", poly(5, 5.5, 15.5, 12, 5, 18.5) + box(16.5, 5.5, 3, 13, 1.2)),
    "prev": ("", poly(19, 5.5, 8.5, 12, 19, 18.5) + box(4.5, 5.5, 3, 13, 1.2)),
    "gear": (circle(12, 12, 3.2) +
             "M10.3 3L13.7 3L14.3 5.6L16.2 6.7L18.8 5.9L20.5 8.9L18.5 10.8L18.5 13.2"
             "L20.5 15.1L18.8 18.1L16.2 17.3L14.3 18.4L13.7 21L10.3 21L9.7 18.4L7.8 17.3"
             "L5.2 18.1L3.5 15.1L5.5 13.2L5.5 10.8L3.5 8.9L5.2 5.9L7.8 6.7L9.7 5.6Z", ""),
    "clock": (circle(12, 12, 9) + line(12, 7, 12, 12, 15.5, 14), ""),
    "timer": (circle(12, 13.5, 7.5) + line(12, 10, 12, 13.5) + line(9.5, 2.8, 14.5, 2.8) +
              line(17.8, 7.2, 19.3, 5.7), ""),
    "note": (box(5, 3, 14, 18, 2.5) + line(8.5, 8, 15.5, 8) + line(8.5, 12, 15.5, 12) +
             line(8.5, 16, 12.5, 16), ""),
    "selection": (line(4, 8, 4, 4, 8, 4) + line(16, 4, 20, 4, 20, 8) +
                  line(20, 16, 20, 20, 16, 20) + line(8, 20, 4, 20, 4, 16) +
                  line(8.5, 9.5, 15.5, 9.5) + line(8.5, 14.5, 13, 14.5), ""),
    "bell": ("M6 16.5L6 10C6 6.4 8.6 3.8 12 3.8C15.4 3.8 18 6.4 18 10L18 16.5"
             "L19.8 17.8L4.2 17.8L6 16.5" + "M10 20.6Q12 22 14 20.6", ""),
    "media": (line(4, 10, 4, 14) + line(8, 6, 8, 18) + line(12, 3.5, 12, 20.5) +
              line(16, 7.5, 16, 16.5) + line(20, 10, 20, 14), ""),
    "music": (circle(6.5, 17.5, 2.8) + circle(17, 15.5, 2.8) +
              line(9.3, 17.5, 9.3, 5.5, 19.8, 3.5, 19.8, 15.5), ""),
    "chip": (box(6, 6, 12, 12, 2.5) + box(9.5, 9.5, 5, 5, 1) +
             line(9, 3, 9, 6) + line(15, 3, 15, 6) + line(9, 18, 9, 21) + line(15, 18, 15, 21) +
             line(3, 9, 6, 9) + line(3, 15, 6, 15) + line(18, 9, 21, 9) + line(18, 15, 21, 15), ""),
    "gauge": ("M4.5 18C3.5 16.5 3 14.8 3 13C3 8 7 4 12 4C17 4 21 8 21 13C21 14.8 20.500 16.5 19.5 18"
              + line(12, 13, 16, 9), circle(12, 13, 1.6)),
    "volume": (poly(3.5, 9, 7, 9, 12, 4.5, 12, 19.5, 7, 15, 3.5, 15) +
               "M15.5 8.5Q18.8 12 15.5 15.5M18 6Q23 12 18 18", ""),
    "mute": (poly(3.5, 9, 7, 9, 12, 4.5, 12, 19.5, 7, 15, 3.5, 15) +
             line(15.5, 9.5, 20.5, 14.5) + line(20.5, 9.5, 15.5, 14.5), ""),
    "sun": (circle(12, 12, 4) + line(12, 2.5, 12, 4.8) + line(12, 19.2, 12, 21.5) +
            line(2.5, 12, 4.8, 12) + line(19.2, 12, 21.5, 12) + line(5.3, 5.3, 6.9, 6.9) +
            line(17.1, 17.1, 18.7, 18.7) + line(5.3, 18.7, 6.9, 17.1) + line(17.1, 6.9, 18.7, 5.3), ""),
    "moon": ("M20.5 14.5C19.4 15 18.2 15.2 17 15.2C12.4 15.2 8.8 11.6 8.8 7C8.8 5.8 9 4.6 9.5 3.5"
             "C5.7 4.6 3.5 8 3.5 12C3.5 16.7 7.3 20.5 12 20.5C16 20.5 19.4 18.3 20.5 14.5Z", ""),
    "close": (line(6.5, 6.5, 17.5, 17.5) + line(17.5, 6.5, 6.5, 17.5), ""),
    "minus": (line(5.5, 12, 18.5, 12), ""),
    "plus": (line(5.5, 12, 18.5, 12) + line(12, 5.5, 12, 18.5), ""),
    "reset": ("M4.5 12C4.5 7.9 7.9 4.5 12 4.5C14.6 4.5 16.9 5.8 18.3 7.8"
              "M19.5 12C19.5 16.1 16.1 19.5 12 19.5C9.4 19.5 7.1 18.2 5.7 16.2" +
              line(18.8, 3.8, 18.6, 8.2, 14.2, 8) + line(5.2, 20.2, 5.4, 15.8, 9.8, 16), ""),
    "chat": ("M4 17.5L3 21L7.5 19.5C8.8 20.1 10.4 20.5 12 20.5C17 20.5 21 16.8 21 12"
             "C21 7.2 17 3.5 12 3.5C7 3.5 3 7.2 3 12C3 14.1 3.4 16 4 17.5Z",
             dot(8, 12, 1.1) + dot(12, 12, 1.1) + dot(16, 12, 1.1)),
    "mic": (box(9, 2.8, 6, 11.5, 3) + "M5.5 11C5.5 14.6 8.4 17.5 12 17.5C15.6 17.5 18.5 14.6 18.5 11"
            + line(12, 17.5, 12, 21) + line(8.5, 21, 15.5, 21), ""),
    "folder": (poly(3, 5, 9.5, 5, 12, 7.5, 21, 7.5, 21, 19, 3, 19), ""),
    "shelf": (poly(3.5, 13.5, 6.5, 5, 17.5, 5, 20.5, 13.5, 20.5, 19, 3.5, 19) +
              line(3.5, 13.5, 8.5, 13.5, 10, 16, 14, 16, 15.5, 13.5, 20.5, 13.5), ""),
    "file": (poly(6, 3, 14, 3, 19, 8, 19, 21, 6, 21) + line(14, 3, 14, 8, 19, 8) +
             line(9, 13, 16, 13) + line(9, 16.5, 14, 16.5), ""),
    "network": ("M2.8 9C7.9 4.3 16.1 4.3 21.2 9M6 12.8C9.4 9.9 14.6 9.9 18 12.8"
                "M9.3 16.3C10.9 15 13.1 15 14.7 16.3", circle(12, 19.5, 1.3)),
    "bluetooth": (line(7, 7.5, 17, 16.5, 12, 21, 12, 3, 17, 7.5, 7, 16.5), ""),
    "battery": (box(2.5, 7, 17, 10, 2.5) + line(21.8, 10.5, 21.8, 13.5), box(5, 9.5, 9, 5, 1)),
    "memory": (box(2.5, 7, 19, 9, 1.8) + line(6, 16, 6, 19) + line(10, 16, 10, 19) +
               line(14, 16, 14, 19) + line(18, 16, 18, 19) + line(7, 10.5, 7, 12.5) +
               line(12, 10.5, 12, 12.5) + line(17, 10.5, 17, 12.5), ""),
    "disk": (box(3, 4, 18, 16, 3) + line(3, 13.5, 21, 13.5) + line(12.5, 16.8, 17, 16.8),
             circle(7, 16.8, 1.1)),
    "shield": ("M12 2.8L19.5 5.8L19.5 11.5C19.5 16.2 16.4 19.6 12 21.2C7.6 19.6 4.5 16.2 4.5 11.5"
               "L4.5 5.8Z", ""),
    "eye": ("M2.5 12C4.6 7.8 8 5.7 12 5.7C16 5.7 19.4 7.8 21.5 12C19.4 16.2 16 18.3 12 18.3"
            "C8 18.3 4.6 16.2 2.5 12Z" + circle(12, 12, 3), ""),
    "eye-off": ("M2.5 12C4.6 7.8 8 5.7 12 5.7C16 5.7 19.4 7.8 21.5 12C19.4 16.2 16 18.3 12 18.3"
                "C8 18.3 4.6 16.2 2.5 12Z" + line(4, 20, 20, 4), ""),
    "lock": (box(5, 10.5, 14, 10, 2.5) + "M8 10.5L8 8C8 5.8 9.8 4 12 4C14.2 4 16 5.8 16 8L16 10.5",
             dot(12, 15.5, 1.3)),
    "unlock": (box(5, 10.5, 14, 10, 2.5) + "M8 10.5L8 8C8 5.8 9.8 4 12 4C13.8 4 15.3 5.2 15.8 6.8",
               dot(12, 15.5, 1.3)),
    "power": ("M7.5 5.8C5.4 7.3 4 9.8 4 12.6C4 17 7.6 20.6 12 20.6C16.4 20.6 20 17 20 12.6"
              "C20 9.8 18.6 7.3 16.5 5.8" + line(12, 2.8, 12, 11.5), ""),
    "trash": (line(4, 6.5, 20, 6.5) + line(9, 6.5, 9.5, 3.5, 14.5, 3.5, 15, 6.5) +
              "M6 6.5L7 19Q7.2 21 9.2 21L14.8 21Q16.8 21 17 19L18 6.5" +
              line(10, 10.5, 10, 17) + line(14, 10.5, 14, 17), ""),
    "send": (poly(3.5, 4.5, 21, 12, 3.5, 19.5, 6.5, 12) + line(6.5, 12, 12, 12), ""),
    "email": (box(3, 5, 18, 14, 2.5) + line(3.8, 7, 12, 13, 20.2, 7), ""),
    "camera": (box(3, 7, 18, 13, 3) + line(8, 7, 9.5, 4, 14.5, 4, 16, 7) + circle(12, 13.5, 3.5), ""),
    "image": (box(3, 4, 18, 16, 3) + circle(8.5, 9.5, 1.8) + line(5, 19, 14, 11, 21, 16.5), ""),
    "video": (box(2.5, 6, 13, 12, 2.5) + poly(15.5, 10.5, 21.5, 7, 21.5, 17, 15.5, 13.5), ""),
    "calendar": (box(3.5, 5, 17, 16, 3) + line(3.5, 10, 20.5, 10) + line(8, 2.8, 8, 7) +
                 line(16, 2.8, 16, 7), dot(8, 14.5, 1) + dot(12, 14.5, 1) + dot(16, 14.5, 1)),
    "check": (line(4.5, 12.5, 9.5, 17.5, 19.5, 6.5), ""),
    "alert": (poly(12, 3.5, 22, 20, 2, 20) + line(12, 9.5, 12, 13.5), dot(12, 16.8, 1.1)),
    "info": (circle(12, 12, 9) + line(12, 11, 12, 16.5), dot(12, 7.8, 1.1)),
    "magnifier": (circle(10.5, 10.5, 6.5) + line(15.3, 15.3, 21, 21), ""),
    "chevron-left": (line(14.5, 5.5, 8, 12, 14.5, 18.5), ""),
    "chevron-right": (line(9.5, 5.5, 16, 12, 9.5, 18.5), ""),
    "chevron-up": (line(5.5, 14.5, 12, 8, 18.5, 14.5), ""),
    "chevron-down": (line(5.5, 9.5, 12, 16, 18.5, 9.5), ""),
    "globe": (circle(12, 12, 9) + line(3, 12, 21, 12) +
              "M12 3C9.3 5.5 8 8.5 8 12C8 15.5 9.3 18.5 12 21C14.7 18.5 16 15.5 16 12C16 8.5 14.7 5.5 12 3Z", ""),
    "download": (line(12, 3.5, 12, 15) + line(7, 10.5, 12, 15.5, 17, 10.5) +
                 line(4.5, 17, 4.5, 20.5, 19.5, 20.5, 19.5, 17), ""),
    "upload": (line(12, 15.5, 12, 4) + line(7, 8.5, 12, 3.5, 17, 8.5) +
               line(4.5, 17, 4.5, 20.5, 19.5, 20.5, 19.5, 17), ""),
    "grid": (box(3.5, 3.5, 7, 7, 1.8) + box(13.5, 3.5, 7, 7, 1.8) + box(3.5, 13.5, 7, 7, 1.8) +
             box(13.5, 13.5, 7, 7, 1.8), ""),
    "terminal": (box(3, 4, 18, 16, 3) + line(7, 9, 10, 12, 7, 15) + line(12.5, 15.5, 17, 15.5), ""),
    "code": (line(8.5, 7, 3, 12, 8.5, 17) + line(15.5, 7, 21, 12, 15.5, 17), ""),
    "monitor": (box(3, 4, 18, 12.5, 2.5) + line(12, 16.5, 12, 20) + line(8, 20.5, 16, 20.5), ""),
    "laptop": (box(5, 5, 14, 10, 2) + line(2.5, 19, 21.5, 19), ""),
    "users": (circle(9, 8, 3.5) + "M2.8 20C3.2 16.5 5.8 14.5 9 14.5C12.2 14.5 14.8 16.5 15.2 20"
              "M16 4.8C17.6 5.3 18.6 6.6 18.6 8.2C18.6 9.8 17.6 11 16 11.5"
              "M17.5 14.8C19.7 15.5 21 17.4 21.2 20", ""),
    "user": (circle(12, 8, 4) + "M4.5 20.5C5 16.6 8.1 14.5 12 14.5C15.9 14.5 19 16.6 19.5 20.5", ""),
    "phone": ("M5 4L9 3.5L11 8.5L8.5 10.3C9.8 13 11 14.2 13.7 15.5L15.5 13L20.5 15L20 19"
              "C19.8 20 19 20.6 18 20.5C10.5 20 4 13.5 3.5 6C3.4 5 4 4.2 5 4Z", ""),
    "gamepad": (box(2.5, 6.5, 19, 11.5, 5.5) + line(6, 12.2, 10, 12.2) + line(8, 10.2, 8, 14.2),
                dot(15, 13.7, 1.2) + dot(17.8, 10.8, 1.2)),
    "keyboard": (box(2.5, 6, 19, 12, 2.5) + line(8, 14.5, 16, 14.5),
                 dot(6.5, 10, 0.9) + dot(10, 10, 0.9) + dot(14, 10, 0.9) + dot(17.5, 10, 0.9)),
    "mouse": (box(6.5, 3, 11, 18, 5.5) + line(12, 6.5, 12, 10.5), ""),
    "star": (poly(12, 3, 14.7, 8.8, 21, 9.6, 16.4, 13.9, 17.6, 20.2, 12, 17.1, 6.4, 20.2, 7.6, 13.9,
                  3, 9.6, 9.3, 8.8), ""),
    "heart": ("M12 20C6 16 3 12.7 3 9C3 6.4 5 4.5 7.5 4.5C9.4 4.5 11 5.6 12 7.2C13 5.6 14.6 4.5 16.5 4.5"
              "C19 4.5 21 6.4 21 9C21 12.7 18 16 12 20Z", ""),
    "sparkle": ("M11 4C12 9.5 13.5 11 19 12C13.5 13 12 14.5 11 20C10 14.5 8.5 13 3 12"
                "C8.5 11 10 9.5 11 4Z" + line(19, 3.5, 19, 7.5) + line(17, 5.5, 21, 5.5), ""),
    "circle": ("", circle(12, 12, 7)),
    "copy": (box(8.5, 8.5, 11, 11.5, 2) + line(15.5, 5.5, 15.5, 4.5, 4.5, 4.5, 4.5, 15.5, 5.8, 15.5), ""),
    "pin": (poly(8.5, 4, 15.5, 4, 14.8, 10, 17.5, 13.5, 6.5, 13.5, 9.2, 10) + line(12, 13.5, 12, 20.5), ""),
    "paste": (box(6, 5, 12, 16, 2.5) + box(9, 3, 6, 4, 1.2), ""),
    "external": (line(10, 6, 5, 6, 5, 19, 18, 19, 18, 14) + line(14, 4.5, 19.5, 4.5, 19.5, 10) + line(19.5, 4.5, 11.5, 12.5), ""),
    "flag": (line(6, 21, 6, 4) + poly(6, 4.5, 18, 4.5, 15, 8.5, 18, 12.5, 6, 12.5), ""),
    "skip": (line(6, 5.5, 14, 12, 6, 18.5) + line(17.5, 5.5, 17.5, 18.5), ""),
    "search-web": (circle(10.5, 10.5, 6) + line(15, 15, 20, 20), ""),
}

ALIASES = {
    "settings": "gear", "notification": "bell", "notifications": "bell",
    "volume-up": "volume", "volume-down": "volume", "wifi": "network",
    "internet": "globe", "storage": "disk", "drive": "disk",
    "processor": "cpu", "cpu": "chip", "ram": "memory", "power-button": "power",
    "power-off": "power", "delete": "trash", "bin": "trash", "message": "chat",
    "messages": "chat", "mail": "email", "e-mail": "email", "search": "magnifier",
    "refresh": "reset", "sync": "reset", "arrow-left": "chevron-left",
    "arrow-right": "chevron-right", "minimize": "minus", "maximize": "plus",
    "warning": "alert", "info-circle": "info", "app": "grid", "applications": "grid",
    "system": "gauge", "screen": "monitor", "display": "monitor", "computer": "laptop",
    "contacts": "users", "person": "user", "call": "phone",
}

# Several shipped skills declare the same stock glyph. Their folders are signed,
# so the distinct icon is chosen here rather than by editing their manifests.
SKILL_ICONS = {
    ("selection", "note"): "selection",
    ("system", "chip"): "gauge",
    ("disk", "chip"): "disk",
    ("shelf", "folder"): "shelf",
    ("media", "media"): "music",
}


def lookup(name: str):
    key = str(name or "").lower()
    key = ALIASES.get(key, key)
    key = ALIASES.get(key, key)
    return ICONS.get(key)
