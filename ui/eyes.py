"""
The eyes: echo's face when the notch is closed, and a small badge when it is open.

They are painted, not widgets, so the island can put them anywhere at any size.
What they do:

  blink           every few seconds, sometimes twice
  follow          look toward the mouse cursor, smoothly
  react           read how the person sounds (the brain announces a mood for every
                  sentence) and change shape for a few seconds: happy arcs, hearts,
                  droopy, narrowed, wide and jittery, sleepy, curious
  state           thinking (eyes wander up), speaking (they pulse), alert (wide, red),
                  listening (a little bigger)
  sleep           closed curves that breathe, after a while or late at night
  poke            surprised, wide for a moment
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient

from ui.idlelife import IdleLife
from ui.motion import clamp, smooth
from ui.theme import mix, qcolor

# the brain's dimension name -> how the eyes look
MOOD_STYLE = {
    "joy": "happy", "pride": "happy", "hope": "happy", "energy": "happy", "social": "happy",
    "love": "love",
    "sadness": "sad", "despair": "sad", "loneliness": "sad", "shame": "sad",
    "anger": "angry",
    "fear": "worried", "anxiety": "worried", "stress": "worried",
    "fatigue": "sleepy", "boredom": "sleepy",
    "curiosity": "curious", "learning": "curious", "focus": "curious",
    "calm": "calm",
}

# what the header says while a mood lasts
MOOD_TEXT = {
    "happy": "فرحان معاك", "love": "وأنا كمان", "sad": "حاسس بيك", "angry": "خد نفس",
    "worried": "متقلقش، أنا هنا", "sleepy": "ارتاح شوية", "curious": "فضولي", "calm": "رايق",
}

STATE_TEXT = {
    "THINKING": "بفكر…", "SPEAKING": "بتكلم", "LISTENING": "بسمعك", "ALERT": "في مشكلة",
    "ATTENTION": "أنا هنا",
}


class Eyes:
    def __init__(self, cfg: dict) -> None:
        self.width = float(cfg.get("width", 9))
        self.height = float(cfg.get("height", 17))
        self.gap = float(cfg.get("gap", 12))
        self.blink_min = float(cfg.get("blink_min_s", 2.8))
        self.blink_max = float(cfg.get("blink_max_s", 6.5))
        self.follow = bool(cfg.get("follow_cursor", True))
        self.show_mood = bool(cfg.get("show_mood", True))

        self.state = "IDLE"
        self.sleeping = False
        self.style = "neutral"
        self.mood_name = ""
        self._mood_left = 0.0
        self._poke_left = 0.0
        self._blink = 0.0              # 0 open .. 1 closed
        self._blink_phase = -1.0       # -1 idle, 0..1 in progress
        self._blink_in = random.uniform(self.blink_min, self.blink_max)
        self._double = False
        self.gaze = QPointF(0, 0)
        self._gaze_target = QPointF(0, 0)
        self._wander = 0.0
        self._glance_in = random.uniform(3.0, 8.0)
        self._glance_left = 0.0
        self._t = 0.0
        self._wake = 0.0               # eased 0..1, how awake (sleep fades eyes shut)
        self.hover = 0.0
        self._hover_target = 0.0
        self.sleep_after_leave = float(cfg.get("sleep_after_leave_s", 30))
        self.idle = IdleLife()
        self.alone_for: float | None = None      # seconds nobody was seen (camera on); None = someone is here
        self.roam_range = 0.0                    # px the eyes may travel sideways (the island sets it)
        self._since_touch = 0.0
        self._touch_drowsy = 0.0
        self._touch_asleep = False
        self.mimic: dict | None = None           # the user's face right now (see senses/face.py)
        self._mimic_age = 99.0
        self._m = {"bl": 0.0, "br": 0.0, "smile": 0.0, "frown": 0.0, "roll": 0.0, "yaw": 0.0, "jaw": 0.0}
        self._mimic_style = "neutral"
        self._welcome_left = 0.0
        self._forced_blinks: list[float] = []
        self._live_mimic = False

    # -- inputs ----------------------------------------------------------------
    def configure(self, cfg: dict) -> None:
        self.width = float(cfg.get("width", self.width))
        self.height = float(cfg.get("height", self.height))
        self.gap = float(cfg.get("gap", self.gap))
        self.blink_min = float(cfg.get("blink_min_s", self.blink_min))
        self.blink_max = float(cfg.get("blink_max_s", self.blink_max))
        self.follow = bool(cfg.get("follow_cursor", self.follow))
        self.show_mood = bool(cfg.get("show_mood", self.show_mood))
        self.sleep_after_leave = float(cfg.get("sleep_after_leave_s", self.sleep_after_leave))

    @property
    def is_asleep(self) -> bool:
        return bool(self.sleeping or self.idle.asleep or self._touch_asleep)

    @property
    def drowsiness(self) -> float:
        return clamp(max(self.idle.drowsy, self._touch_drowsy))

    def touch(self) -> None:
        """Any contact (hover, press, a message) wakes the eyes and restarts the drowsy countdown."""
        self._since_touch = 0.0
        self._touch_drowsy = 0.0
        self._touch_asleep = False

    def blink_now(self) -> None:
        """A press on the notch: one quick blink."""
        self.touch()
        self._blink_phase = 0.0
        self._double = False

    def set_alone(self, seconds: float | None) -> None:
        self.alone_for = seconds

    def set_mimic(self, expr: dict | None) -> None:
        """Copy the user's face: pass the dict from senses.face.features, or None to stop."""
        if expr is None:
            self.mimic = None
            return
        self.mimic, self._mimic_age = expr, 0.0
        self.touch()

    def welcome(self) -> None:
        """Someone came back: wake up fast, blink twice, wave."""
        self.touch()
        self.idle.reset()
        self.sleeping = False
        self._wake = max(self._wake, 0.35)
        self._welcome_left = 1.9
        self._forced_blinks = [0.55, 1.05]
        self.set_mood("joy", 1.0, 2.6)

    def set_state(self, state: str) -> None:
        self.state = state or "IDLE"

    def set_hover(self, hovering: bool) -> None:
        self._hover_target = 1.0 if hovering else 0.0
        if hovering:
            self.touch()

    def set_mood(self, dimension: str, strength: float = 1.0, seconds: float = 4.5) -> None:
        if not self.show_mood:
            return
        style = MOOD_STYLE.get(dimension)
        if style is None:
            return
        self.style = style
        self.mood_name = dimension
        self._mood_left = seconds * (0.7 + 0.5 * clamp(strength))

    def poke(self) -> None:
        self.touch()
        self._poke_left = 1.1
        self._blink_phase = -1.0

    def look_at(self, dx: float, dy: float) -> None:
        """Where to look, each in -1..1 (the island passes the cursor direction)."""
        if self.follow:
            self._gaze_target = QPointF(clamp(dx, -1, 1), clamp(dy, -1, 1))
        else:
            self._gaze_target = QPointF(0, 0)

    @property
    def status_text(self) -> str:
        if self.is_asleep:
            return "نايم…"
        if self.mimic is not None and self._mimic_age < 0.7:
            return "بقلّدك 😄"
        if self.state in STATE_TEXT and self.state not in ("IDLE",):
            return STATE_TEXT[self.state]
        if self._mood_left > 0 and self.show_mood:
            return MOOD_TEXT.get(self.style, "")
        return ""

    # -- time ------------------------------------------------------------------
    def tick(self, dt: float) -> None:
        self._t += dt
        self.hover = smooth(self.hover, self._hover_target, dt, 12)

        # nobody here: the idle life decides how the eyes roam, droop and sleep
        self.idle.update(dt, self.alone_for if self.mimic is None else None)
        # left alone at the notch: drowsy for the last ten seconds, then asleep
        if self._hover_target < 0.5:
            self._since_touch += dt
        limit = self.sleep_after_leave
        if limit > 0:
            self._touch_drowsy = clamp((self._since_touch - (limit - 10.0)) / 10.0)
            self._touch_asleep = self._since_touch >= limit
        else:
            self._touch_drowsy, self._touch_asleep = 0.0, False
        asleep = self.is_asleep
        self._wake = smooth(self._wake, 0.0 if asleep else 1.0, dt, 9 if self._welcome_left > 0 else 5)

        if self._mood_left > 0:
            self._mood_left -= dt
            if self._mood_left <= 0:
                self.style, self.mood_name = "neutral", ""
        if self._poke_left > 0:
            self._poke_left -= dt

        # mimic: ease towards the user's face; a stale face (no frame for 0.7 s) lets go
        self._mimic_age += dt
        live = self.mimic is not None and self._mimic_age < 0.7
        if live:
            expr = self.mimic
            speed = 28
            self._m["bl"] = smooth(self._m["bl"], expr.get("blink_l", 0.0), dt, speed)
            self._m["br"] = smooth(self._m["br"], expr.get("blink_r", 0.0), dt, speed)
            for key, name in (("smile", "smile"), ("frown", "frown"), ("jaw", "jaw")):
                self._m[key] = smooth(self._m[key], expr.get(name, 0.0), dt, 14)
            self._m["roll"] = smooth(self._m["roll"], clamp(expr.get("roll", 0.0), -0.45, 0.45), dt, 12)
            self._m["yaw"] = smooth(self._m["yaw"], expr.get("yaw", 0.0), dt, 10)
            # hysteresis so the face does not flicker between smile and neutral
            if self._mimic_style != "happy" and self._m["smile"] > 0.55:
                self._mimic_style = "happy"
            elif self._mimic_style == "happy" and self._m["smile"] < 0.35:
                self._mimic_style = "neutral"
            if self._mimic_style != "angry" and self._m["frown"] > 0.55 and self._m["smile"] < 0.3:
                self._mimic_style = "angry"
            elif self._mimic_style == "angry" and self._m["frown"] < 0.35:
                self._mimic_style = "neutral"
        else:
            self.mimic = None
            for key in self._m:
                self._m[key] = smooth(self._m[key], 0.0, dt, 8)
            self._mimic_style = "neutral"
        self._live_mimic = live

        # welcome timeline
        if self._welcome_left > 0:
            self._welcome_left -= dt
            elapsed = 1.9 - self._welcome_left
            while self._forced_blinks and elapsed >= self._forced_blinks[0]:
                self._forced_blinks.pop(0)
                self._blink_phase, self._double = 0.0, False

        # blink (the user's own blinks replace ours while mimicking)
        if not asleep and not live:
            if self._blink_phase < 0:
                self._blink_in -= dt * (1.0 - 0.6 * self.drowsiness)
                if self._blink_in <= 0:
                    self._blink_phase = 0.0
                    self._double = random.random() < 0.18
            else:
                self._blink_phase += dt / (0.20 + 0.25 * self.drowsiness)
                if self._blink_phase >= 1.0:
                    if self._double:
                        self._double = False
                        self._blink_phase = 0.0
                    else:
                        self._blink_phase = -1.0
                        self._blink_in = random.uniform(self.blink_min, self.blink_max)
            self._blink = 0.0 if self._blink_phase < 0 else math.sin(math.pi * self._blink_phase) ** 0.7
        else:
            self._blink = 0.0

        # gaze
        target = QPointF(self._gaze_target)
        if live:
            target = QPointF(clamp(self._m["yaw"] * 1.1, -1, 1), clamp(self.mimic.get("pitch", 0.0), -1, 1) * 0.8)
        elif self.idle.phase in ("explore", "drowsy", "stretch"):
            target = QPointF(*self.idle.gaze)
        elif self.state == "THINKING":
            self._wander += dt * 2.2
            target = QPointF(0.7 * math.cos(self._wander) + 0.2, -0.75 + 0.2 * math.sin(self._wander * 1.7))
        elif self.style == "worried":
            self._wander += dt * 9
            target = QPointF(math.sin(self._wander * 1.3) * 0.9, 0.1 * math.sin(self._wander))
        elif self.style == "curious":
            target = QPointF(target.x() * 0.6 + 0.25 * math.sin(self._t * 1.3), -0.35 + target.y() * 0.4)
        elif self.style == "sad" or self.style == "sleepy":
            target = QPointF(target.x() * 0.4, 0.55)
        elif not self.follow:
            self._glance_in -= dt
            if self._glance_in <= 0:
                self._glance_left = 0.9
                self._glance_in = random.uniform(3.0, 9.0)
                self._glance_target = QPointF(random.choice((-1, 1)) * random.uniform(0.5, 1.0),
                                              random.uniform(-0.3, 0.3))
            if self._glance_left > 0:
                self._glance_left -= dt
                target = self._glance_target
            else:
                target = QPointF(0, 0)
        self.gaze = QPointF(smooth(self.gaze.x(), target.x(), dt, 9), smooth(self.gaze.y(), target.y(), dt, 9))

    _glance_target = QPointF(0, 0)

    # -- paint -----------------------------------------------------------------
    def _tint(self, theme) -> QColor:
        base = qcolor(theme.state(self.state if self.state in theme.states else "IDLE"))
        if self.state == "IDLE" and self._mood_left > 0 and self.show_mood:
            if self.style == "love":
                return mix(base, QColor("#FF6FA5"), 0.85)
            if self.style == "angry":
                return mix(base, qcolor(theme.bad), 0.8)
            if self.style == "worried":
                return mix(base, qcolor(theme.warn), 0.6)
            if self.style == "sad":
                return mix(base, QColor("#7C93B8"), 0.6)
            if self.style == "happy":
                return mix(base, qcolor(theme.good), 0.25)
        return base

    def paint(self, painter: QPainter, cx: float, cy: float, scale: float, theme, opacity: float = 1.0) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        colour = self._tint(theme)
        colour.setAlphaF(clamp(opacity))

        style = self.style if (self._mood_left > 0 and self.state in ("IDLE", "ATTENTION")) else "neutral"
        if self._live_mimic and self._mimic_style != "neutral":
            style = self._mimic_style                          # your smile / frown wins over echo's own mood
        ew, eh = self.width * scale, self.height * scale
        bump = 1.0 + 0.10 * self.hover
        if self.state == "LISTENING":
            bump *= 1.12
        if self.state == "ALERT":
            bump *= 1.18
        if self.state == "SPEAKING":
            bump *= 1.0 + 0.08 * math.sin(self._t * 14)
        if self._poke_left > 0:
            bump *= 1.0 + 0.30 * clamp(self._poke_left * 3)
        if self._live_mimic:
            bump *= 1.0 + 0.22 * self._m["jaw"]                 # mouth open: wide-eyed
        ew *= bump
        eh *= bump
        gap = self.gap * scale
        if self._live_mimic and abs(self._m["roll"]) > 0.01:     # tilt your head, the eyes tilt with it
            painter.translate(cx, cy)
            painter.rotate(math.degrees(self._m["roll"]))
            painter.translate(-cx, -cy)

        shift_x = self.gaze.x() * 3.2 * scale
        if self.roam_range > 0 and not self._live_mimic:
            shift_x += self.idle.roam * self.roam_range         # wandering across the notch
        shift_y = self.gaze.y() * 2.0 * scale
        breathe = 0.0
        if self.is_asleep or self._wake < 0.98:
            breathe = math.sin(self._t * 1.6) * 0.8 * scale

        centres = (QPointF(cx - gap / 2 - ew / 2 + shift_x, cy + shift_y),
                   QPointF(cx + gap / 2 + ew / 2 + shift_x, cy + shift_y))

        # ambient glow behind both eyes
        glow = 0.30 * theme.glow * (0.5 + 0.5 * self._wake) * opacity
        if glow > 0.01:
            radius = max(ew, eh) * 2.4
            for centre in centres:
                gradient = QRadialGradient(centre, radius)
                tinted = QColor(colour)
                tinted.setAlphaF(clamp(glow))
                gradient.setColorAt(0, tinted)
                tinted.setAlphaF(0)
                gradient.setColorAt(1, tinted)
                painter.setPen(Qt.NoPen)
                painter.setBrush(gradient)
                painter.drawEllipse(centre, radius, radius)

        sleeping_amount = 1.0 - self._wake
        for index, centre in enumerate(centres):
            outer = -1 if index == 0 else 1          # which side is the outer corner
            blink = self._blink
            width = ew
            if self._live_mimic:
                blink = self._m["bl"] if index == 0 else self._m["br"]
                side = 1 if index == 1 else -1
                width = ew * (1.0 - 0.18 * max(0.0, side * self._m["yaw"]))   # the far eye shrinks when you turn
            self._eye(painter, centre, width, eh, colour, style, outer, scale, sleeping_amount, breathe, blink)
        if self._welcome_left > 0:
            self._wave(painter, centres[1], ew, eh, colour)
        painter.restore()

    def _wave(self, painter, c, ew, eh, colour) -> None:
        """A small waving hand beside the right eye."""
        t = 1.9 - self._welcome_left
        fade = clamp(min(t / 0.25, self._welcome_left / 0.35))
        swing = math.sin(t * 13.0) * 22.0
        painter.save()
        painter.translate(c.x() + ew * 2.6, c.y() + eh * 0.35)
        painter.rotate(swing)
        hand = QColor(colour)
        hand.setAlphaF(clamp(colour.alphaF() * fade))
        painter.setPen(Qt.NoPen)
        painter.setBrush(hand)
        unit = max(2.0, ew * 0.42)
        painter.drawRoundedRect(QRectF(-unit * 1.6, -unit * 0.2, unit * 3.2, unit * 2.2), unit * 0.9, unit * 0.9)
        for i in range(4):
            painter.drawRoundedRect(QRectF(-unit * 1.55 + i * unit * 0.88, -unit * 2.4 - (0.3 if i in (1, 2) else 0) * unit,
                                           unit * 0.62, unit * 2.4), unit * 0.31, unit * 0.31)
        painter.restore()

    def _eye(self, painter, c, ew, eh, colour, style, outer, scale, sleeping, breathe, blink=0.0) -> None:
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        stroke = max(1.4, ew * 0.42)

        if sleeping > 0.55:                                   # asleep: a calm downward curve
            path = QPainterPath()
            half = ew * 0.85
            path.moveTo(c.x() - half, c.y() - eh * 0.05 + breathe)
            path.quadTo(c.x(), c.y() + eh * 0.28 + breathe, c.x() + half, c.y() - eh * 0.05 + breathe)
            painter.setBrush(Qt.NoBrush)
            pen = QPen(colour, stroke * 0.8)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.drawPath(path)
            return

        if style == "happy":
            path = QPainterPath()
            half = ew * 0.95
            path.moveTo(c.x() - half, c.y() + eh * 0.20)
            path.quadTo(c.x(), c.y() - eh * 0.50, c.x() + half, c.y() + eh * 0.20)
            painter.setBrush(Qt.NoBrush)
            pen = QPen(colour, stroke)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.drawPath(path)
            return

        if style == "love":
            beat = 1.0 + 0.10 * math.sin(self._t * 7)
            size = eh * 0.62 * beat
            heart = QPainterPath()
            heart.moveTo(c.x(), c.y() + size * 0.95)
            heart.cubicTo(c.x() - size * 1.5, c.y() - size * 0.1, c.x() - size * 0.55, c.y() - size * 1.2,
                          c.x(), c.y() - size * 0.35)
            heart.cubicTo(c.x() + size * 0.55, c.y() - size * 1.2, c.x() + size * 1.5, c.y() - size * 0.1,
                          c.x(), c.y() + size * 0.95)
            painter.drawPath(heart)
            return

        open_amount = 1.0 - 0.92 * blink - 0.55 * sleeping - 0.45 * self.drowsiness * (1.0 - sleeping)
        height = max(1.6 * scale, eh * open_amount)
        rect = QRectF(c.x() - ew / 2, c.y() - height / 2, ew, height)
        eye = QPainterPath()
        eye.addRoundedRect(rect, ew / 2, min(ew / 2, height / 2))

        if style in ("sad", "angry", "sleepy") and height > eh * 0.5:
            top, mid = rect.top(), rect.center().y()
            inner = -outer
            xo = c.x() + outer * (ew / 2 + 1)
            xi = c.x() + inner * (ew / 2 + 1)
            lid = QPainterPath()
            if style == "sad":              # outer corner droops
                lid.addPolygon(_poly([(xo, top - 2), (xi, top - 2), (xi, top), (xo, mid + eh * 0.05)]))
            elif style == "angry":          # inner corner pulled down
                lid.addPolygon(_poly([(xo, top - 2), (xi, top - 2), (xi, mid + eh * 0.05), (xo, top)]))
            else:                           # sleepy: a heavy lid
                lid.addPolygon(_poly([(xo, top - 2), (xi, top - 2), (xi, mid - eh * 0.02), (xo, mid - eh * 0.02)]))
            lid.closeSubpath()
            eye = eye.subtracted(lid)
        painter.drawPath(eye)


def _poly(points):
    from PySide6.QtGui import QPolygonF
    return QPolygonF([QPointF(x, y) for x, y in points])
