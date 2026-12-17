"""The living line that says something is playing, in the notch and in the panel."""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


def draw_wave(painter: QPainter, rect: QRectF, phase: float, color, bars: int = 22,
              gap_ratio: float = 0.52, amp: float = 1.0, seed: float = 0.0) -> None:
    """A symmetric bar waveform that moves with `phase` and breathes in the middle."""
    if bars < 2 or rect.width() <= 0 or rect.height() <= 0:
        return
    colour = QColor(color) if not isinstance(color, QColor) else color
    slot = rect.width() / bars
    bar_w = max(1.2, slot * (1.0 - gap_ratio))
    mid = rect.center().y()
    painter.setPen(Qt.NoPen)
    for index in range(bars):
        t = index / (bars - 1)
        envelope = 0.45 + 0.55 * math.sin(math.pi * t) ** 0.8
        wobble = (
            0.55 * abs(math.sin(phase * 2.4 + index * 0.62 + seed))
            + 0.45 * abs(math.sin(phase * 1.1 + index * 1.37 + seed * 2.0))
        )
        height = max(1.5, rect.height() * envelope * wobble * amp)
        x = rect.left() + index * slot + (slot - bar_w) / 2.0
        painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), colour.alpha()))
        painter.drawRoundedRect(QRectF(x, mid - height / 2.0, bar_w, height), bar_w / 2.0, bar_w / 2.0)


class Bars:
    """Bar heights that chase real levels: quick attack, slow fall, a little peak-hold cap."""

    def __init__(self, count: int) -> None:
        self.count = count
        self.value = [0.0] * count
        self.cap = [0.0] * count

    def step(self, targets: list[float], dt: float) -> None:
        for i in range(self.count):
            goal = targets[i] if i < len(targets) else 0.0
            rate = 22.0 if goal > self.value[i] else 6.0
            self.value[i] += (goal - self.value[i]) * min(1.0, rate * dt)
            self.cap[i] = max(self.value[i], self.cap[i] - 0.55 * dt)


def draw_levels(painter: QPainter, rect: QRectF, bars: Bars, color, gap_ratio: float = 0.45,
                mirror: bool = True, caps: bool = True, min_width: float = 1.4) -> None:
    """Draw `bars` as rounded columns centred on the rect's midline (or standing on its bottom).

    `min_width` is what makes the same shape readable at two sizes: the panel strip is wide
    and the pill is tiny, and the pill needs a thicker stroke to look like the same element.
    """
    colour = QColor(color)
    slot = rect.width() / bars.count
    bar_w = max(min_width, slot * (1.0 - gap_ratio))
    painter.setPen(Qt.NoPen)
    for i in range(bars.count):
        level = max(0.06, min(1.0, bars.value[i]))
        height = max(bar_w, rect.height() * level)
        x = rect.left() + i * slot + (slot - bar_w) / 2.0
        y = rect.center().y() - height / 2.0 if mirror else rect.bottom() - height
        painter.setBrush(colour)
        painter.drawRoundedRect(QRectF(x, y, bar_w, height), bar_w / 2.0, bar_w / 2.0)
        if caps and not mirror and bars.cap[i] > level + 0.04:
            cap = QColor(colour)
            cap.setAlpha(int(colour.alpha() * 0.55))
            painter.setBrush(cap)
            painter.drawRoundedRect(QRectF(x, rect.bottom() - rect.height() * bars.cap[i] - 3, bar_w, 2.0), 1, 1)


class Waveform(QWidget):
    """Animated waveform for the media panel. Idle and flat when nothing plays."""

    def __init__(self, theme, bars: int = 40, parent=None, meter=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.bars = bars
        self.meter = meter
        self.state = Bars(bars)
        self.playing = False
        self.idle_visible = True
        self.phase = 0.0
        self.setMinimumHeight(46)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_playing(self, playing: bool) -> None:
        if bool(playing) != self.playing:
            self.playing = bool(playing)
            self._sync_timer()
            self.update()

    def set_idle_visible(self, enabled: bool) -> None:
        self.idle_visible = bool(enabled)
        self._sync_timer()

    def _sync_timer(self) -> None:
        if self.isVisible() and (self.playing or self.idle_visible):
            self._timer.start(40)
        else:
            self._timer.stop()

    def _tick(self) -> None:
        if self.playing:
            self.phase += 0.06
            if self.meter is not None:
                self.state.step(self.meter.levels(self.bars), 0.04)
        else:
            # paused: the bars fall to the floor and stay there. Movement while paused is a bug,
            # so nothing here advances the phase or the levels.
            self.state.step([0.0] * self.bars, 0.04)
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(2, 4, self.width() - 4, self.height() - 8)
        colour = QColor(self.theme.accent if self.playing else self.theme.muted)
        if self.meter is not None:
            if not self.playing:
                colour.setAlpha(90)                   # paused: the same bars, dimmed, and still
            draw_levels(painter, rect, self.state, colour, gap_ratio=0.42, min_width=2.2)
        elif not self.playing:
            colour.setAlpha(70)
            draw_wave(painter, rect, self.phase, colour, self.bars, amp=0.16)
        else:
            draw_wave(painter, rect, self.phase, colour, self.bars, amp=1.0)
        painter.end()
