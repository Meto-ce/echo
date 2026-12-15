"""
What is playing, from any app or browser tab, with controls.

Windows publishes every media session in one place, so Spotify, a YouTube tab
and a video player all show up as chips you can switch between. The panel
interpolates the progress between polls so the bar moves smoothly instead of
jumping every two seconds.
"""
from __future__ import annotations

import colorsys
import hashlib
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui import icons
from ui.controls import GlassSlider, IconButton
from ui.motion import clamp
from ui.theme import mix, qcolor
from ui.waveform import Waveform


def fmt(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def art_colours(seed: str, dark: bool) -> tuple[QColor, QColor]:
    """Two colours picked from the track, so each song has its own cover."""
    digest = hashlib.md5(seed.encode("utf-8")).digest()
    hue = digest[0] / 255.0
    second = (hue + 0.08 + digest[1] / 255.0 * 0.12) % 1.0
    sat = 0.55 + digest[2] / 255.0 * 0.25
    value = 0.78 if dark else 0.92
    a = QColor.fromHsvF(hue, sat, value)
    b = QColor.fromHsvF(second, min(1.0, sat + 0.1), value * 0.62)
    return a, b


class ArtTile(QWidget):
    """A generated cover: gradient, initial, and a soft pulse while playing."""

    def __init__(self, theme, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.seed = ""
        self.letter = ""
        self.playing = False
        self.empty = True
        self.phase = 0.0
        self.setFixedSize(132, 132)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_track(self, title: str, artist: str, playing: bool, empty: bool) -> None:
        self.seed = f"{title}|{artist}"
        self.letter = (title.strip()[:1] or "").upper()
        self.playing = playing
        self.empty = empty
        self._sync_timer()
        self.update()

    def _tick(self) -> None:
        self.phase += 0.05
        self.update()

    def _sync_timer(self) -> None:
        if self.isVisible() and self.playing:
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        pulse = 0.5 + 0.5 * math.sin(self.phase * 2) if self.playing else 0.0
        if self.playing and self.theme.glow > 0:
            a, _ = art_colours(self.seed, self.theme.dark)
            glow = QRadialGradient(rect.center(), rect.width() * 0.78)
            a.setAlphaF(0.34 * self.theme.glow * (0.6 + 0.4 * pulse))
            glow.setColorAt(0.55, a)
            a.setAlphaF(0.0)
            glow.setColorAt(1.0, a)
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(rect.center(), rect.width() * 0.78, rect.width() * 0.78)

        path = QPainterPath()
        path.addRoundedRect(rect, 22, 22)
        if self.empty:
            painter.setPen(QPen(self.theme.tint(40), 1.2, Qt.DashLine))
            painter.setBrush(self.theme.tint(10))
            painter.drawPath(path)
            icons.draw(painter, "media", QRectF(rect.center().x() - 20, rect.center().y() - 20, 40, 40),
                       self.theme.tint(110), weight=2.0)
            painter.end()
            return
        a, b = art_colours(self.seed, self.theme.dark)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0, a)
        gradient.setColorAt(1, b)
        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawPath(path)
        painter.setClipPath(path)
        for index, radius in enumerate((0.55, 0.85, 1.15)):
            ring = QColor(255, 255, 255, int(26 - index * 7))
            painter.setPen(QPen(ring, 1.2))
            painter.setBrush(Qt.NoBrush)
            r = rect.width() * radius * (1.0 + 0.04 * pulse * (index + 1))
            painter.drawEllipse(QPointF(rect.right() - 10, rect.bottom() - 10), r, r)
        painter.setClipping(False)
        painter.setPen(QColor(255, 255, 255, 235))
        painter.setFont(self.theme.qfont(34, 800))
        painter.drawText(rect, Qt.AlignCenter, self.letter or "♪")
        painter.end()


class Marquee(QWidget):
    """One line of text that slides to and fro when it does not fit."""

    def __init__(self, theme, size: float, weight: int, muted: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.theme, self.size, self.weight, self.muted = theme, size, weight, muted
        self.text = ""
        self._offset = 0.0
        self._wait = 0.0
        self._dir = 1
        self.setFixedHeight(int(size * 2.1))
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_text(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self._offset, self._wait, self._dir = 0.0, 1.2, 1
            self._sync_timer()
            self.update()

    def _text_width(self) -> int:
        return QFontMetrics(self.theme.qfont(self.size, self.weight)).horizontalAdvance(self.text)

    def _tick(self) -> None:
        overflow = self._text_width() - self.width()
        if overflow <= 0:
            if self._offset:
                self._offset = 0.0
                self.update()
            return
        if self._wait > 0:
            self._wait -= 0.033
            return
        self._offset += self._dir * 0.9
        if self._offset >= overflow + 6:
            self._dir, self._wait = -1, 1.0
        elif self._offset <= 0:
            self._dir, self._wait, self._offset = 1, 1.4, 0.0
        self.update()

    def _sync_timer(self) -> None:
        if self.isVisible() and self._text_width() > self.width():
            self._timer.start()
        else:
            self._timer.stop()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_timer()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setFont(self.theme.qfont(self.size, self.weight))
        painter.setPen(qcolor(self.theme.muted if self.muted else self.theme.text))
        width = self._text_width()
        if width <= self.width():
            align = Qt.AlignLeft
            painter.drawText(self.rect(), align | Qt.AlignVCenter, self.text)
        else:
            painter.drawText(QRectF(-self._offset, 0, width + 4, self.height()), Qt.AlignLeft | Qt.AlignVCenter, self.text)
            edge = qcolor(self.theme.surface)
            edge.setAlpha(0)
            fade = QLinearGradient(self.width() - 18, 0, self.width(), 0)
            fade.setColorAt(0, edge)
            edge.setAlpha(255)
            fade.setColorAt(1, edge)
            painter.setPen(Qt.NoPen)
            painter.setBrush(fade)
            painter.drawRect(QRectF(self.width() - 18, 0, 18, self.height()))
        painter.end()


class SessionBar(QWidget):
    """Chips for every open session. The playing one has a live dot."""

    picked = Signal(str)

    def __init__(self, theme, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.sessions: list[dict] = []
        self.current = ""
        self._rects: list[tuple[QRectF, str]] = []
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self.update)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_sessions(self, sessions: list[dict], current: str) -> None:
        self.sessions, self.current = sessions, current
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        if self.isVisible() and any(session.get("playing") for session in self.sessions):
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        for rect, key in self._rects:
            if rect.contains(event.position()):
                self.picked.emit(key)
                return

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setFont(self.theme.qfont(9, 600))
        metrics = painter.fontMetrics()
        x = 0.0
        self._rects = []
        for session in self.sessions[:5]:
            name = (session.get("app") or "؟")[:18]
            width = metrics.horizontalAdvance(name) + 40
            if x + width > self.width():
                break
            rect = QRectF(x, 2, width, 26)
            active = session.get("id") == self.current
            painter.setPen(QPen(self.theme.tint(30 if not active else 0), 1))
            painter.setBrush(qcolor(self.theme.accent, 46) if active else self.theme.tint(12))
            painter.drawRoundedRect(rect, 13, 13)
            dot = QPointF(rect.left() + 15, rect.center().y())
            if session.get("playing"):
                pulse = 0.5 + 0.5 * math.sin(time.time() * 6)
                painter.setPen(Qt.NoPen)
                painter.setBrush(qcolor(self.theme.good, int(70 + 80 * pulse)))
                painter.drawEllipse(dot, 6.5, 6.5)
                painter.setBrush(qcolor(self.theme.good))
            else:
                painter.setPen(Qt.NoPen)
                painter.setBrush(self.theme.tint(80))
            painter.drawEllipse(dot, 3.2, 3.2)
            painter.setPen(qcolor(self.theme.text if active else self.theme.muted))
            painter.drawText(QRectF(rect.left() + 26, rect.top(), width - 30, rect.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, name)
            self._rects.append((rect, session.get("id", "")))
            x += width + 6
        painter.end()


class MediaPanel(QWidget):
    def __init__(self, host, parent=None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.sessions: list[dict] = []
        self.current = ""
        self.selected = ""              # the chip the person picked
        self._base_pos = 0.0
        self._base_at = time.time()
        self._duration = 0.0
        self._playing = False
        self._seeking = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 2, 6, 4)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(18)
        self.art = ArtTile(self.theme)
        top.addWidget(self.art, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(2)
        info.addSpacing(6)
        self.title = Marquee(self.theme, 14, 700)
        self.artist = Marquee(self.theme, 10, 400, muted=True)
        info.addWidget(self.title)
        info.addWidget(self.artist)
        info.addSpacing(6)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.elapsed = QLabel("0:00")
        self.total = QLabel("0:00")
        for label in (self.elapsed, self.total):
            label.setFixedWidth(34)
        self.elapsed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = GlassSlider(self.theme, height=10)
        self.seek.moved.connect(self._on_seek_move)
        self.seek.released.connect(self._on_seek_end)
        seek_row.addWidget(self.elapsed)
        seek_row.addWidget(self.seek, 1)
        seek_row.addWidget(self.total)
        info.addLayout(seek_row)

        controls = QHBoxLayout()
        controls.setSpacing(14)
        controls.addStretch(1)
        self.prev_button = IconButton("prev", self.theme, size=40, tip="السابق", glyph=0.5)
        self.play_button = IconButton("play", self.theme, size=54, accent=True, tip="تشغيل / إيقاف", glyph=0.44)
        self.next_button = IconButton("next", self.theme, size=40, tip="التالي", glyph=0.5)
        for button in (self.prev_button, self.play_button, self.next_button):
            controls.addWidget(button)
        controls.addStretch(1)
        info.addLayout(controls)
        top.addLayout(info, 1)
        root.addLayout(top)

        self.wave = Waveform(self.theme, bars=56, meter=getattr(host, "meter", None))
        self.wave.setFixedHeight(52)
        root.addWidget(self.wave)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        self.sessions_bar = SessionBar(self.theme)
        self.sessions_bar.picked.connect(self._pick)
        bottom.addWidget(self.sessions_bar, 1)
        self.volume = GlassSlider(self.theme, icon="volume", height=26)
        self.volume.setFixedWidth(150)
        self.volume.released.connect(self._set_volume)
        self.volume.moved.connect(self._set_volume_live)
        bottom.addWidget(self.volume)
        root.addLayout(bottom)

        self.prev_button.clicked.connect(lambda: self._act("prev"))
        self.next_button.clicked.connect(lambda: self._act("next"))
        self.play_button.clicked.connect(lambda: self._act("toggle"))

        self._ticker = QTimer(self)
        self._ticker.setInterval(200)
        self._ticker.timeout.connect(self._advance)
        self._idle_waveform = True

        host.bridge.media.connect(self.on_media)
        self.set_theme(self.theme)
        self.on_media({"sessions": [], "current": "", "playing": False})

    # -- theme -----------------------------------------------------------------
    def set_theme(self, theme) -> None:
        self.theme = theme
        for part in (self.art, self.title, self.artist, self.seek, self.wave, self.sessions_bar, self.volume,
                     self.prev_button, self.play_button, self.next_button):
            part.set_theme(theme)
        small = theme.qfont(8.5)
        for label in (self.elapsed, self.total):
            label.setFont(small)
            label.setStyleSheet(f"color: {theme.muted};")

    def set_idle_waveform(self, enabled: bool) -> None:
        self._idle_waveform = bool(enabled)
        self.wave.set_idle_visible(self._idle_waveform)
        self.wave.setVisible(self._playing or self._idle_waveform)

    # -- data ------------------------------------------------------------------
    def on_media(self, payload: dict) -> None:
        self.sessions = list(payload.get("sessions") or [])
        ids = {s.get("id") for s in self.sessions}
        if self.selected not in ids:
            self.selected = ""
        self.current = self.selected or payload.get("current") or (self.sessions[0]["id"] if self.sessions else "")
        session = next((s for s in self.sessions if s.get("id") == self.current), None)
        self.sessions_bar.set_sessions(self.sessions, self.current)
        empty = session is None
        self.art.set_track(session.get("title", "") if session else "", session.get("artist", "") if session else "",
                           bool(session and session.get("playing")), empty)
        if empty:
            self.title.set_text("مفيش ميديا شغالة")
            self.artist.set_text("شغّل أي حاجة في تطبيق أو تاب في المتصفح وهتظهر هنا")
            self._playing, self._duration, self._base_pos = False, 0.0, 0.0
        else:
            self.title.set_text(session.get("title") or session.get("app") or "")
            self.artist.set_text(session.get("artist") or session.get("app") or "")
            self._playing = bool(session.get("playing"))
            self._duration = float(session.get("duration") or 0.0)
            if not self._seeking:
                self._base_pos = float(session.get("position") or 0.0)
                self._base_at = time.time()
        self.play_button.set_kind("pause" if self._playing else "play")
        self.wave.set_playing(self._playing)
        self.wave.setVisible(self._playing or self._idle_waveform)
        for button in (self.prev_button, self.play_button, self.next_button):
            button.setEnabled(not empty)
        self.seek.setEnabled(not empty and self._duration > 0)
        self._advance()

    def _position(self) -> float:
        if not self._playing:
            return self._base_pos
        return min(self._duration or 1e9, self._base_pos + (time.time() - self._base_at))

    def _advance(self) -> None:
        if self._seeking or not self.isVisible():
            return
        position = self._position()
        self.elapsed.setText(fmt(position))
        self.total.setText(fmt(self._duration) if self._duration else "--:--")
        self.seek.set_value(position / self._duration if self._duration else 0.0, animate=False)

    # -- actions ---------------------------------------------------------------
    def _act(self, action: str) -> None:
        sid = self.current

        def work() -> str:
            if action == "next":
                return self.host.controller.skip("next", sid)
            if action == "prev":
                return self.host.controller.skip("prev", sid)
            return self.host.controller.toggle(sid)

        if action == "toggle":                      # answer instantly, confirm on the next poll
            self._playing = not self._playing
            self._base_at = time.time()
            self.play_button.set_kind("pause" if self._playing else "play")
            self.wave.set_playing(self._playing)
        self.host.run_async(work, then=self.host.poll_media)
        QTimer.singleShot(900, self.host.poll_media)      # players report the new state a beat late

    def _pick(self, sid: str) -> None:
        self.selected = sid
        self.on_media({"sessions": self.sessions, "current": sid})

    def _on_seek_move(self, value: float) -> None:
        self._seeking = True
        self.elapsed.setText(fmt(value * self._duration))

    def _on_seek_end(self, value: float) -> None:
        self._base_pos = value * self._duration
        self._base_at = time.time()
        sid = self.current
        self.host.run_async(lambda: self.host.controller.seek(value, sid), then=self.host.poll_media)
        QTimer.singleShot(400, lambda: setattr(self, "_seeking", False))

    def refresh_volume(self) -> None:
        level = self.host.sense.get_volume()
        self.volume.setVisible(level is not None)
        if level is not None:
            self.volume.set_value(level, animate=False)

    def _set_volume_live(self, value: float) -> None:
        self.host.sense.set_volume(value)

    def _set_volume(self, value: float) -> None:
        self.host.sense.set_volume(value)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._ticker.start()
        self.refresh_volume()

    def hideEvent(self, event) -> None:
        self._ticker.stop()
        super().hideEvent(event)
