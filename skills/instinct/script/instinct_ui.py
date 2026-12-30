"""Drawing the tab. Uses only the canvas primitives every echo 2.x has."""
from __future__ import annotations

import base64
import sys

from echo.canvas import fade, icon as core_icon, text_width
from echo.view import Box

FIELD = "input:instinct.say"
COOKIE_FIELD = "input:instinct.cookie"

# Icons the older echo does not ship: strokes on a 24 x 24 grid. Lines only,
# because echo 2.24 has no vector paths.
STROKES = {
    "clip": ["20,11 12,19 8,20 5,17 6,13 15,5 18,4 20,6 19,9 10,17 8,17 8,15 15,8"],
    "paste": ["9,4 6,4 6,21 18,21 18,4 15,4", "9,3 15,3 15,6 9,6 9,3"],
    "screen": ["3,8 3,4 8,4", "16,4 21,4 21,8", "21,16 21,20 16,20", "8,20 3,20 3,16",
               "9,9 15,9 15,15 9,15 9,9"],
    "copy": ["9,9 19,9 19,20 9,20 9,9", "5,15 5,4 15,4"],
    "reply": ["10,6 4,12 10,18", "4,12 15,12 18,13 20,16 20,19"],
    "open": ["14,4 20,4 20,10", "20,4 11,13", "10,5 5,5 5,19 19,19 19,14"],
    "out": ["10,4 5,4 5,20 10,20", "15,8 19,12 15,16", "19,12 9,12"],
    "up": ["12,19 12,5", "6,11 12,5 18,11"],
    "refresh": ["19,9 17,6 14,4.5 11,4.5 8,6 5.5,8.5 4.5,12 5.5,15.5 8,18 11,19.5 14,19.5 17,18 19,15",
                "19,4 19,9 14,9"],
}


def rtl(text: str) -> bool:
    for ch in text:
        if "\u0590" <= ch <= "\u08ff" or "\ufb1d" <= ch <= "\ufefc":
            return True
        if ch.isalpha():
            return False
    return False


def fit(text, width: float, size: float, bold: bool = False) -> str:
    text = " ".join(str(text or "").split())
    if text_width(text, size, bold) <= width:
        return text
    while text and text_width(text + "…", size, bold) > width:
        text = text[:max(0, int(len(text) * 0.9) - 1)]
    return text.rstrip() + "…" if text else ""


def wrap(text: str, width: float, size: float, limit: int = 60) -> list:
    lines = []
    for paragraph in str(text).replace("\r", "").split("\n"):
        line = ""
        for word in paragraph.split():
            trial = f"{line} {word}" if line else word
            if text_width(trial, size) <= width:
                line = trial
                continue
            if line:
                lines.append(line)
            while len(word) > 1 and text_width(word, size) > width:
                cut = max(1, int(len(word) * width / text_width(word, size)))
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
        if len(lines) > limit:
            break
    while lines and not lines[-1]:
        lines.pop()
    if len(lines) > limit:
        lines = lines[:limit]
        lines[-1] = fit(lines[-1] + " …", width, size)
    return lines


def size_text(value: int) -> str:
    if value >= 1 << 20:
        return f"{value / (1 << 20):.1f} MB"
    return f"{max(1, value // 1024)} KB" if value else ""


def clock(ms: float) -> str:
    seconds = int(ms // 1000)
    return f"{seconds // 60}:{seconds % 60:02d}"


class Painter:
    def __init__(self, ctx, canvas) -> None:
        self.ctx, self.canvas = ctx, canvas
        theme = ctx.theme
        self.text_color = theme.color("text")
        self.muted = theme.color("muted")
        self.accent = theme.color("accent")
        self.card = theme.color("card")
        self.card_alt = theme.color("card_alt")
        self.line = theme.color("line")
        self.on_accent = theme.color("on_accent", theme.color("bg", "#000000"))
        self.danger = theme.color("danger", "#F87171")

    def hot(self, ident: str) -> bool:
        return getattr(self.ctx.notch, "hover", "") == f"instinct.{ident}"

    def label(self, text, x, y, w, h=16.0, size=11.0, color=None, align="left", bold=False):
        if w > 2:
            self.canvas.text(fit(text, w, size, bold), x, y, w, h, size,
                             color or self.text_color, align, bold)

    def icon(self, name, cx, cy, size, color):
        if name in STROKES:
            unit, x, y = size / 24.0, cx - size / 2, cy - size / 2
            for stroke in STROKES[name]:
                points = [tuple(map(float, pair.split(","))) for pair in stroke.split()]
                for (ax, ay), (bx, by) in zip(points, points[1:]):
                    self.canvas.line(x + ax * unit, y + ay * unit, x + bx * unit, y + by * unit,
                                     color, 1.5)
        else:
            core_icon(self.canvas, name, cx, cy, size, color)

    def button(self, ident, x, y, w, h, label="", icon="", kind="soft", size=10.5, radius=None):
        hot = self.hot(ident)
        radius = min(10.0, h / 2) if radius is None else radius
        fill, ink = {"primary": (self.accent, self.on_accent), "soft": (self.card_alt, self.text_color),
                     "ghost": ("", self.muted), "danger": (self.danger, "#ffffff")}[kind]
        if hot and kind in ("soft", "ghost"):
            fill, ink = fade(self.accent, 0.26), self.text_color
        if fill:
            self.canvas.rrect(x, y, w, h, radius, fill)
        if hot and kind in ("primary", "danger"):
            self.canvas.rrect(x, y, w, h, radius, "#ffffff22")
        if icon and label:
            start = x + max(4.0, (w - text_width(label, size, True) - 20) / 2)
            self.icon(icon, start + 7, y + h / 2, 13, ink)
            self.label(label, start + 19, y, x + w - start - 21, h, size, ink, "left", True)
        elif icon:
            self.icon(icon, x + w / 2, y + h / 2, min(16.0, h * 0.6), ink)
        else:
            self.label(label, x + 3, y, w - 6, h, size, ink, "center", True)
        self.canvas.hit(ident, x, y, w, h)

    def paragraph(self, text, x, y, w, size=10.5, color=None, align="center", step=16.0, limit=6):
        for line in wrap(text, w, size, limit):
            self.canvas.text(line, x, y, w, step, size, color or self.muted, align)
            y += step
        return y

    def lines(self, text, width, size=10.5, limit=6):
        """The lines ``paragraph`` would draw, for measuring before drawing."""
        return wrap(text, width, size, limit)

    def rtl(self, text) -> bool:
        """Arabic reads from the right, in a script's own words as much as a message."""
        return rtl(str(text or ""))

    def wave(self, data, x, y, w, h, color, bars=32):
        try:
            values = list(base64.b64decode(data)) if isinstance(data, str) else list(data)
        except (ValueError, TypeError):
            values = []
        if not values:
            values = [60] * bars
        step = w / bars
        for i in range(bars):
            value = values[int(i * len(values) / bars)] / 255.0
            tall = max(2.0, h * value)
            self.canvas.rrect(x + i * step, y + (h - tall) / 2, max(1.0, step - 1.5), tall, 1.0, color)


# -- the screens ------------------------------------------------------------
def draw(skill, ctx, canvas, box) -> None:
    p = Painter(ctx, canvas)
    view = skill.snapshot(ctx)
    header(p, view, box)
    tabs(p, view, box.x, box.y + 36, box.w)
    body = Box(box.x, box.y + 70, box.w, box.h - 70)
    if view["tab"] != "chat":
        from_panels = sys.modules["echo_skill_instinct_panels"]
        from_panels.draw(p, skill, view, body)
        return
    {"chat": chat, "signed_out": signed_out, "linking": linking, "manual": manual}[view["face"]](
        p, skill, view, body)


def tabs(p, view, x, y, w):
    names = ("chat", "scan", "plans", "tools")
    p.canvas.rrect(x, y, w, 28, 10, fade(p.card, 0.9))
    each = (w - 4) / len(names)
    for index, name in enumerate(names):
        p.button(f"tab:{name}", x + 2 + index * each, y + 2, each, 24, view["t"][f"tab_{name}"],
                 kind="primary" if view["tab"] == name else "ghost", size=10, radius=8)


def header(p, view, box):
    t, x, y, w = view["t"], box.x, box.y, box.w
    p.canvas.circle(x + 15, y + 15, 14, fade(p.accent, 0.18))
    p.label(view["name"][:1], x + 1, y + 6, 28, 18, 13, p.accent, "center", True)
    right = x + w
    right -= 28
    p.button("voice_toggle", right, y + 3, 28, 24, icon="volume" if view["speak"] else "mute",
             kind="soft" if view["speak"] else "ghost")
    right -= 3
    if view["face"] == "chat":
        armed = view["armed"]
        width = text_width(t["confirm_out"], 9.5, True) + 22 if armed else 28
        right -= width
        p.button("signout", right, y + 3, width, 24, t["confirm_out"] if armed else "",
                 "" if armed else "out", "danger" if armed else "ghost", 9.5)
        for ident, glyph in (("web", "open"), ("refresh", "refresh")):
            right -= 31
            p.button(ident, right, y + 3, 28, 24, icon=glyph, kind="ghost")
    p.label(view["name"], x + 36, y - 1, right - x - 44, 17, 12.5, p.text_color, "left", True)
    color = {"ok": p.accent, "bad": p.danger}.get(view["tone"], p.muted)
    p.canvas.circle(x + 39, y + 23, 2.6, color)
    # The level is a fact about this app, not a word in a status line: it gets
    # its own chip, and it is on every tab, because full control should never
    # be something he has to remember.
    level = str(view.get("level") or "")
    ink = p.danger if view["mode"] == "full" else p.accent if view["mode"] == "auto" else p.muted
    chip = 0.0
    if level and right - x > 120:
        chip = min(96.0, text_width(level, 9, True) + 16)
        p.canvas.rrect(right - chip, y + 17, chip, 15, 7.5, fade(ink, 0.16))
        p.label(level, right - chip + 3, y + 17, chip - 6, 15, 9, ink, "center", True)
        chip += 6
    p.label(view["status"], x + 46, y + 16, right - x - 54 - chip, 14, 9.5, p.muted)


def signed_out(p, skill, view, body):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    p.canvas.rrect(x, y, w, h, 14, fade(p.card, 0.95))
    p.canvas.circle(x + w / 2, y + 36, 21, fade(p.accent, 0.16))
    p.icon("chat", x + w / 2, y + 36, 22, p.accent)
    p.label(t["welcome"].format(name=view["name"]), x + 16, y + 64, w - 32, 20, 14,
            p.text_color, "center", True)
    cursor = p.paragraph(t["how"], x + 24, y + 88, w - 48, limit=3)
    if view["phone"]:
        cursor = p.paragraph(t["phone"].format(phone=view["phone"]), x + 24, cursor, w - 48, 9.5)
    if view["error"]:
        p.paragraph(view["error"], x + 20, cursor + 2, w - 40, 10, p.danger, limit=2)
    p.button("login", x + w / 2 - 100, y + h - 68, 200, 36, t["link"], kind="primary", size=12.5)
    p.button("manual", x + w / 2 - 80, y + h - 28, 160, 22, t["trouble"], kind="ghost", size=9.5)


def linking(p, skill, view, body):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    p.canvas.rrect(x, y, w, h, 14, fade(p.card, 0.95))
    for dot in range(3):
        lift = max(0.0, 1.0 - abs(((p.ctx.now * 3.0) % 4.0) - dot))
        p.canvas.circle(x + w / 2 - 14 + dot * 14, y + 56 - 5 * lift, 4,
                        fade(p.accent, 0.4 + 0.6 * lift))
    p.paragraph(view["link_step"], x + 24, y + 86, w - 48, 12, p.text_color, limit=3, step=19)
    p.paragraph(t["waiting_hint"], x + 24, y + 148, w - 48, limit=3)
    p.button("cancel_login", x + w / 2 - 60, y + h - 42, 120, 28, t["cancel"])


def manual(p, skill, view, body):
    t, x, y, w, h = view["t"], body.x, body.y, body.w, body.h
    p.canvas.rrect(x, y, w, h, 14, fade(p.card, 0.95))
    cursor = y + 12
    for number, key in enumerate(("step1", "step2", "step3"), 1):
        p.canvas.circle(x + 24, cursor + 9, 9, fade(p.accent, 0.2))
        p.label(str(number), x + 15, cursor + 1, 18, 16, 10, p.accent, "center", True)
        cursor = p.paragraph(t[key], x + 40, cursor + 1, w - 52, 10.5, p.text_color,
                             "right" if rtl(t[key]) else "left", limit=2) + 7
    p.button("open_page", x + 12, cursor, w - 24, 30, t["open_page"], "open")
    cursor += 38
    p.ctx.notch.input_widget(p.canvas, Box(x + 12, cursor, w - 170, 30), COOKIE_FIELD,
                             t["cookie"], 10, on_submit=lambda _text: skill.link(p.ctx))
    p.button("paste_cookie", x + w - 152, cursor, 66, 30, t["paste"])
    p.button("link", x + w - 80, cursor, 68, 30, t["done"], kind="primary")
    if view["error"]:
        p.paragraph(view["error"], x + 16, cursor + 36, w - 32, 10, p.danger, limit=2)
    p.button("back", x + w / 2 - 40, y + h - 26, 80, 22, t["back"], kind="ghost", size=9.5)


# -- the conversation -------------------------------------------------------
def chat(p, skill, view, body):
    t, x, y, w = view["t"], body.x, body.y, body.w
    bottom = body.y + body.h
    bottom = composer(p, skill, view, x, bottom, w)
    bottom = tray(p, view, x, bottom, w)
    if view["error"]:
        bottom -= 20
        p.label(view["error"], x + 2, bottom + 2, w - 4, 16, 9.5, p.danger)
    area = bottom - y - 6
    messages(p, skill, view, x, y, w, max(0.0, area))


def composer(p, skill, view, x, bottom, w):
    t = view["t"]
    y = bottom - 36
    rec = view["recording"]
    if rec:
        p.button("voice_cancel", x, y, 36, 36, icon="trash")
        p.canvas.rrect(x + 42, y, w - 120, 36, 18, p.card_alt)
        p.canvas.circle(x + 60, y + 18, 4 + 3 * min(1.0, rec["level"] * 1.5), p.danger)
        label = t["mic_wait"] if rec["state"] == "starting" else clock(rec["seconds"] * 1000)
        p.label(label, x + 72, y + 10, 90, 16, 11, p.text_color, "left", True)
        if rec["levels"] and w > 300:
            values = [int(min(1.0, v * 1.6) * 255) for v in rec["levels"][-40:]]
            p.wave([0] * (40 - len(values)) + values, x + 168, y + 8, w - 262, 20, p.accent, 40)
        p.button("voice_send", x + w - 72, y, 72, 36, t["send"], kind="primary")
        return y - 8
    for index, (ident, glyph) in enumerate((("attach", "clip"), ("paste", "paste"),
                                            ("shot", "screen"))):
        p.button(ident, x + index * 33, y, 31, 36, icon=glyph, kind="ghost")
    p.ctx.notch.input_widget(p.canvas, Box(x + 103, y, w - 103 - 86, 36), FIELD,
                             t["write"].format(name=view["name"]), 12,
                             on_submit=lambda _text: skill.submit(p.ctx))
    p.button("mic", x + w - 80, y, 36, 36, icon="mic")
    p.button("send", x + w - 38, y, 38, 36, icon="up", kind="primary")
    return y - 8


def tray(p, view, x, bottom, w):
    """What will go with the next message: the answered message and the files."""
    if view["reply"]:
        y = bottom - 24
        p.canvas.rrect(x, y, w, 22, 7, p.card)
        p.canvas.rrect(x + 6, y + 4, 2.5, 14, 1.2, p.accent)
        p.label(view["reply"]["text"], x + 15, y + 3, w - 44, 16, 9.5, p.muted)
        p.button("reply_off", x + w - 24, y + 1, 22, 20, icon="close", kind="ghost")
        bottom = y - 5
    files = view["tray"]
    if files:
        y = bottom - 28
        each = min(180.0, (w - 5 * (len(files) - 1)) / len(files))
        for index, item in enumerate(files):
            cx = x + index * (each + 5)
            p.canvas.rrect(cx, y, each, 26, 8, p.card_alt)
            glyph = {"image": "image", "video": "video", "audio": "mic"}.get(
                item["mime"].split("/")[0], "file")
            p.icon(glyph, cx + 13, y + 13, 13, p.accent)
            if each > 70:
                p.label(item["name"], cx + 24, y + 5, each - 46, 16, 9.5)
            p.button(f"unattach:{index}", cx + each - 22, y + 3, 20, 20, icon="close", kind="ghost")
        bottom = y - 5
    return bottom


AUDIO_ROW = 46


def voice_row(p, skill, m, index, item, left, y, width, visible):
    """Play or pause, the waveform with its knob, and the time under it."""
    key = f"{m['id']}:{index}"
    player = skill.player
    current = player.key == key
    dragged = skill.drag[1] if skill.drag and skill.drag[0] == key else None
    done = dragged if dragged is not None else player.progress(key)
    cx, cy = left + 26, y + 20
    p.canvas.circle(cx, cy, 15 if p.hot(f"play:{key}") else 14, p.accent)
    if player.loading == key:
        for dot in range(3):
            lift = max(0.0, 1.0 - abs(((p.ctx.now * 3.0) % 4.0) - dot))
            p.canvas.circle(cx - 6 + dot * 6, cy, 1.6 + lift, p.on_accent)
    else:
        playing = current and player.playing
        p.icon("pause" if playing else "play", cx + (0 if playing else 1), cy, 13, p.on_accent)

    x0, span, bars = left + 50, max(60.0, width - 70), 40
    skill.bars[key] = (x0, span)
    try:
        values = list(base64.b64decode(item.get("waveform") or ""))
    except (ValueError, TypeError):
        values = []
    values = values or (player.levels if current else []) or [50] * bars
    step = span / bars
    for i in range(bars):
        tall = max(3.0, 22.0 * values[int(i * len(values) / bars)] / 255.0)
        played = (i + 0.5) / bars <= done
        p.canvas.rrect(x0 + i * step, y + 16 - tall / 2, max(1.5, step - 2.0), tall, 1.2,
                       p.accent if played else fade(p.text_color, 0.38))
    p.canvas.circle(x0 + span * done, y + 16, 6.5 if dragged is not None else 4.5, p.accent)

    total = player.duration_ms if current and player.pcm else item.get("duration", 0)
    moved = done > 0 and total
    p.label(clock(total * done if moved else total), x0, y + 30, 60, 13, 8.5, p.muted)
    if visible(y, AUDIO_ROW - 2):
        p.canvas.hit(f"play:{key}", cx - 17, cy - 17, 34, 34)
        p.canvas.hit(f"seek:{key}", x0 - 4, y + 2, span + 8, 30)


def layout(skill, p, message, width):
    """Lines and height of one bubble; cached, because measuring is not free."""
    preview = tuple(f.get("local", "") for f in message["files"])
    key = (message["id"], message["text"], len(message["files"]), preview, round(width),
           message.get("state", ""), message["reply"], message["link"], len(message["options"]),
           message.get("origin", ""), message.get("time", ""), message.get("read", False))
    cached = skill.layouts.get(key)
    if cached:
        return cached
    inner = width - 24
    lines = wrap(message["text"], inner, 11.5) if message["text"] else []
    widest = max([text_width(line, 11.5) * 1.05 for line in lines] or [0])
    height = 8.0
    if message.get("origin") == "echo" or (message["who"] and message["kind"] == "draft"):
        height, widest = height + 15, max(widest, 120)
    if message["reply"]:
        height, widest = height + 18, max(widest, 160)
    height += len(lines) * 16
    for item in message["files"]:
        if item["kind"] == "image" and item.get("local"):
            height, widest = height + 96, max(widest, 150)
        elif item["kind"] == "audio":
            height, widest = height + AUDIO_ROW, max(widest, 250)
        else:
            height, widest = height + 34, max(widest, 210)
    if message["link"]:
        height, widest = height + 22, max(widest, 190)
    if message["options"]:
        height, widest = height + 28 * len(message["options"]), max(widest, 220)
    height += 14                                   # the time line
    # The time line sits under the words, so a short message still has to be
    # wide enough for it: otherwise "01/01 02:00" comes out cut.
    mark = time_mark(message)
    widest = max(widest, text_width(mark, 8.5) + 26)
    value = (lines, min(inner, max(widest, 56)) + 24, height + 2)
    if len(skill.layouts) > 400:
        skill.layouts.clear()
    skill.layouts[key] = value
    return value


def time_mark(message) -> str:
    """What the line under a bubble says: the time, then how far it got."""
    mark = str(message.get("time") or "")
    if message.get("role") == "user" and not message.get("state") and message.get("read"):
        mark += " \u2713\u2713"
    if message.get("theirs") or message.get("mine"):
        mark += f"  {message.get('theirs', '')}{message.get('mine', '')}"
    return mark


def messages(p, skill, view, x, y, w, h):
    t, items = view["t"], view["messages"]
    if not items and not view["waiting"]:
        p.canvas.rrect(x, y, w, h, 14, fade(p.card, 0.7))
        p.label(t["empty"].format(name=view["name"]), x + 10, y + h / 2 - 30, w - 20, 20, 13,
                p.text_color, "center", True)
        p.paragraph(t["empty_hint"], x + 24, y + h / 2 - 6, w - 48, limit=3)
        return
    widest = w * 0.82
    sizes = [layout(skill, p, m, widest) for m in items]
    total = sum(s[2] + 6 for s in sizes) + (32 if view["waiting"] else 0)
    skill.max_scroll = max(0.0, total - h)
    offset = min(skill.scroll, skill.max_scroll)
    p.canvas.clip(x, y, w, h)
    cursor = y + h + offset
    if view["waiting"]:
        cursor -= 26
        p.canvas.rrect(x, cursor, 52, 24, 12, p.card)
        for dot in range(3):
            lift = max(0.0, 1.0 - abs(((p.ctx.now * 3.0) % 4.0) - dot))
            p.canvas.circle(x + 16 + dot * 10, cursor + 12 - 3 * lift, 2.6,
                            fade(p.muted, 0.6 + 0.4 * lift))
        cursor -= 6
    for message, (lines, width, height) in zip(reversed(items), reversed(sizes)):
        cursor -= height
        if cursor < y + h and cursor + height > y:
            bubble(p, skill, view, message, lines, x, cursor, w, width, height, (y, y + h))
        cursor -= 6
    p.canvas.unclip()
    if offset > 24:
        p.button("latest", x + w / 2 - 50, y + h - 24, 100, 22, t["latest"], kind="primary", size=9.5)


def bubble(p, skill, view, m, lines, x, y, w, width, height, window):
    t = view["t"]
    agent = m.get("origin") == "echo"
    mine = m["role"] == "user" and not agent
    top, bottom = window
    left = x + w - width if mine else x
    visible = lambda cy, ch: cy >= top - 2 and cy + ch <= bottom + 2     # noqa: E731
    fill = fade(p.accent, 0.24) if mine else p.card
    p.canvas.rrect(left, y, width, height - 2, 13, fill)
    if agent:
        p.canvas.srect(left + 0.6, y + 0.6, width - 1.2, height - 3.2, 13,
                       fade(p.accent, 0.45), 1.0)
    # The bubble's own hit goes first: a later hit wins, so what is inside it
    # (files, options, play) stays clickable. It reaches over to the side
    # buttons so the pointer can travel to them, and never leaves the chat area.
    reach = 28 if mine else 30
    hit_left = max(x, left - reach) if mine else left
    hit_width = min(x + w, left + width + (0 if mine else reach)) - hit_left
    hit_top, hit_bottom = max(y, top), min(y + height - 2, bottom)
    if hit_bottom > hit_top:
        p.canvas.hit(f"pick:{m['id']}", hit_left, hit_top, hit_width, hit_bottom - hit_top)
    if m["kind"] in ("prompt", "error", "draft"):
        p.canvas.srect(left + 0.6, y + 0.6, width - 1.2, height - 3.2, 13,
                       p.danger if m["kind"] == "error" else fade(p.accent, 0.6), 1.0)
    inner, cursor = width - 24, y + 6
    if m.get("origin") == "echo":
        # Not his: echo wrote this line into the thread. Say so, quietly, and
        # never in the colour his own words get.
        p.icon("sparkle", left + 17, cursor + 7, 10, p.accent)
        p.label(t["via_echo"], left + 26, cursor, inner - 14, 13, 8.5, p.accent, "left", True)
        cursor += 15
    if m["who"] and m["kind"] == "draft":
        p.label(m["who"], left + 12, cursor, inner, 13, 9, p.accent, "left", True)
        cursor += 15
    if m["reply"]:
        p.canvas.rrect(left + 10, cursor + 1, 2.5, 13, 1.2, p.accent)
        p.label(m["reply"], left + 17, cursor, inner - 8, 15, 9, p.muted)
        cursor += 18
    for line in lines:
        p.canvas.text(line, left + 12, cursor, inner, 16, 11.5, p.text_color,
                      "right" if rtl(m["text"]) else "left")
        cursor += 16
    for index, item in enumerate(m["files"]):
        ident = f"file:{m['id']}:{index}"
        if item["kind"] == "image" and item.get("local"):
            p.canvas.image(item["local"], left + 10, cursor + 3, inner + 4, 90, 9)
            if visible(cursor, 96):
                p.canvas.hit(ident, left + 10, cursor + 3, inner + 4, 90)
            cursor += 96
            continue
        if item["kind"] == "audio":
            voice_row(p, skill, m, index, item, left, cursor + 2, width, visible)
            cursor += AUDIO_ROW
            continue
        p.canvas.rrect(left + 8, cursor + 2, width - 16, 30, 9,
                       p.card_alt if not p.hot(ident) else fade(p.accent, 0.3))
        glyph = {"image": "image", "video": "video"}.get(item["kind"], "file")
        p.canvas.circle(left + 23, cursor + 17, 10, fade(p.accent, 0.22))
        p.icon(glyph, left + 23, cursor + 17, 12, p.accent)
        p.label(item["name"], left + 39, cursor + 9, width - 112, 16, 10)
        p.label("⚠" if item.get("failed") else size_text(item.get("size", 0)),
                left + width - 70, cursor + 9, 58, 16, 9, p.muted, "right")
        if visible(cursor, 32):
            p.canvas.hit(ident, left + 8, cursor + 2, width - 16, 30)
        cursor += 34
    if m["link"]:
        ident = f"link_open:{m['id']}"
        p.icon("open", left + 18, cursor + 11, 11, p.accent)
        p.label(m["link"].split("://", 1)[-1], left + 28, cursor + 3, inner - 16, 16, 9.5, p.accent)
        if visible(cursor, 22):
            p.canvas.hit(ident, left + 8, cursor, width - 16, 22)
        cursor += 22
    for index, option in enumerate(m["options"]):
        if visible(cursor, 28):
            p.button(f"option:{m['id']}:{index}", left + 10, cursor + 3, width - 20, 24, option)
        cursor += 28
    # the time line, with what can be done to this message
    state = m.get("state", "")
    if state == "failed":
        if visible(cursor, 14):
            p.label(t["failed"], left + 12, cursor, width - 90, 13, 9, p.danger)
            p.button(f"retry:{m['id']}", left + width - 74, cursor - 3, 36, 18, icon="refresh", kind="ghost")
            p.button(f"discard:{m['id']}", left + width - 38, cursor - 3, 30, 18, icon="close", kind="ghost")
        return
    mark = t["sending"] if state == "sending" else time_mark(m)
    p.label(mark, left + 12, cursor, width - 24, 13, 8.5, p.muted, "left" if mine else "right")
    hover = getattr(p.ctx.notch, "hover", "")
    on_this = m["id"] in hover.split(":")[1:]
    if on_this and not state:
        side = left - 26 if mine else left + width + 4
        if 0 <= side - x <= w - 22:
            actions = [("copy", "copy"), ("answer", "reply")] + (
                [] if mine else [("say", "volume"), ("like", "heart")])
            for index, (ident, glyph) in enumerate(actions):
                p.button(f"{ident}:{m['id']}", side, y + index * 23, 22, 21, icon=glyph, kind="ghost")
