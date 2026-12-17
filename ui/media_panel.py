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
from PySide6.QtGui import (QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from senses import media as media_module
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


REBASE_EPSILON = 0.01      # a reported position this close to the last one has not changed


def rebase_position(last_reported: float | None, reported: float) -> tuple[bool, float]:
    """(re-base?, the value to remember).

    A Windows session's position is a timeline property: it is written when the session
    reports a change, so while a track plays it stays put for seconds at a time. Re-basing
    on every poll therefore reset the wall clock to the same number and the bar froze; and
    a stale poll could also pull it backwards. The rule is now: re-base only when the
    reported position actually changes (a seek, a new timeline event, a new track), and
    between changes let the clock advance the display.
    """
    reported = float(reported)
    if last_reported is None or abs(reported - float(last_reported)) > REBASE_EPSILON:
        return True, reported
    return False, float(last_reported)


class StatusFilter:
    """Two agreeing polls before the play/pause button changes; a command's answer changes it at once.

    Windows reports a session's status a beat late and sometimes flips it for one poll
    (a new track, a tab switching). Repainting the button on every poll is what made the
    icon flicker, so a single disagreeing poll is ignored.
    """

    def __init__(self, playing: bool = False, needed: int = 2) -> None:
        self.playing = bool(playing)
        self.needed = max(1, int(needed))
        self._candidate = self.playing
        self._count = 0

    def push(self, playing: bool) -> bool | None:
        """The confirmed status when it just changed, else None."""
        playing = bool(playing)
        if playing == self.playing:
            self._candidate, self._count = playing, 0
            return None
        if playing == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = playing, 1
        if self._count >= self.needed:
            self.playing = playing
            self._candidate, self._count = playing, 0
            return self.playing
        return None

    def confirm(self, playing: bool) -> bool:
        """A play/pause command answered: believe it immediately."""
        self.playing = bool(playing)
        self._candidate, self._count = self.playing, 0
        return self.playing


def interpolated_position(base_pos: float, base_at: float, now: float, duration: float,
                          playing: bool, rate: float = 1.0) -> float:
    """Where the track is *now*: the last polled position plus the wall clock since that poll.

    Four polls a second plus this is what makes the progress bar glide instead of
    stepping once per poll, and it never runs past the end of the track.
    """
    if not playing:
        return max(0.0, float(base_pos))
    position = float(base_pos) + max(0.0, float(now) - float(base_at)) * float(rate or 1.0)
    return min(position, float(duration)) if duration else max(0.0, position)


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
        self.pixmap: QPixmap | None = None
        self._art_key = ""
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

    def set_art(self, key: str) -> None:
        """Show the real cover when Windows gave one (cached by key, decoded once), else the generated tile."""
        if key == self._art_key:
            return
        self._art_key = key
        pixmap = None
        data = media_module.art_bytes(key)
        if data:
            candidate = QPixmap()
            if candidate.loadFromData(data) and not candidate.isNull():
                pixmap = candidate.scaled(264, 264, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self.pixmap = pixmap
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
        if self.pixmap is not None:
            painter.setClipPath(path)
            side = max(self.pixmap.width(), self.pixmap.height())
            source = QRectF((self.pixmap.width() - min(self.pixmap.width(), self.pixmap.height())) / 2,
                            (self.pixmap.height() - min(self.pixmap.width(), self.pixmap.height())) / 2,
                            min(self.pixmap.width(), self.pixmap.height()),
                            min(self.pixmap.width(), self.pixmap.height()))
            painter.drawPixmap(rect, self.pixmap, source)
            painter.setClipping(False)
            painter.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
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
        self._moving = False                # what the progress bar believes: every poll, unfiltered
        self._seeking = False
        self._caps = {"can_toggle": True, "can_next": True, "can_prev": True, "can_seek": True}
        self._want_playing = False
        self._busy_until = 0.0              # an optimistic change is on screen: ignore stale polls briefly
        self.status = StatusFilter(False)   # the button follows confirmed polls, never a single flip
        self._reported: float | None = None  # the last position the session actually reported
        self._session = ""                   # which session that position belongs to
        self._track = (None, None)           # (title, artist): a change is a new timeline
        self._rate = 1.0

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
        self._ticker.setInterval(100)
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
        self.art.set_art(session.get("art_key", "") if session else "")
        fresh = time.time() >= self._busy_until          # right after a click the poll may still say the old state
        if empty:
            state = payload.get("state")
            self.title.set_text("مفيش ميديا شغالة" if state in (None, "ok", "starting") else "الميديا مش متاحة دلوقتي")
            self.artist.set_text("شغّل أي حاجة في تطبيق أو تاب في المتصفح وهتظهر هنا" if state in (None, "ok", "starting")
                                 else (str(payload.get("error") or "") or "ويندوز بس، ومحتاج winrt-Windows.Media.Control"))
            self._playing, self._duration, self._base_pos = False, 0.0, 0.0
            self._moving = False
            self._caps = {k: False for k in self._caps}
        else:
            self.title.set_text(session.get("title") or session.get("app") or "")
            self.artist.set_text(session.get("artist") or session.get("app") or "")
            self._caps = {k: bool(session.get(k, True)) for k in self._caps}
            self._duration = float(session.get("duration") or 0.0)
            playing_now = bool(session.get("playing"))
            if fresh:
                # the bar follows the player on every poll; only the icon waits for two agreeing
                # polls, because a single flip is what made it flicker
                confirmed = self.status.push(playing_now)
                if confirmed is not None:               # only a confirmed change repaints the button
                    self._playing = confirmed
                    self._want_playing = confirmed
                    self.play_button.set_kind("pause" if confirmed else "play")
                    self.wave.set_playing(confirmed)
            if not self._seeking and fresh:
                new_track = self.current != self._session or (session.get("title"), session.get("artist")) != self._track
                if new_track:                          # another track: its position is a new timeline
                    self._session, self._reported = self.current, None
                    self._track = (session.get("title"), session.get("artist"))
                stopped = self._moving and not playing_now
                stamp = session.get("stamp")
                if stamp:
                    # The sensor says when the position was true. Take it only when it disagrees with
                    # the clock already running by more than half a second (a seek, a new track), so a
                    # steady track glides and never twitches.
                    rate = float(session.get("rate") or 1.0)
                    reported = float(session.get("position") or 0.0)
                    if playing_now:
                        reported += max(0.0, time.time() - float(stamp)) * rate
                    if stopped:
                        # A pause: the player writes its timeline a moment before it actually stops,
                        # so re-basing on this poll pulled the bar backwards. Stop where the bar
                        # already is; the next poll or a seek moves it again.
                        self._base_pos, self._base_at = self._position(), time.time()
                    elif new_track or abs(reported - self._position()) > 0.5 or self._reported is None:
                        self._base_pos, self._base_at = reported, time.time()
                    self._reported = reported
                    self._rate = rate
                else:
                    reported = float(session.get("position") or 0.0)
                    if stopped:
                        self._base_pos, self._base_at = self._position(), time.time()
                        self._reported = reported
                    else:
                        changed, remembered = rebase_position(self._reported, reported)
                        self._reported = remembered
                        if changed:
                            self._base_pos = remembered
                            self._base_at = time.time()
                self._moving = playing_now
        self.play_button.set_kind("pause" if self._playing else "play")
        self.wave.set_playing(self._playing)
        self.wave.setVisible(self._playing or self._idle_waveform)
        self.play_button.setEnabled(not empty and self._caps["can_toggle"])
        self.next_button.setEnabled(not empty and self._caps["can_next"])
        self.prev_button.setEnabled(not empty and (self._caps["can_prev"] or self._caps["can_seek"]))
        self.seek.setEnabled(not empty and self._duration > 0 and self._caps["can_seek"])
        self._advance()

    def _position(self) -> float:
        return interpolated_position(self._base_pos, self._base_at, time.time(), self._duration,
                                     self._moving, self._rate)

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
        controller = self.host.controller
        if action == "prev" and self._position() > 3.0 and self._caps["can_seek"]:
            action = "restart"                         # like every player: a second press goes to the previous track

        result: list = []

        def work():
            if action == "next":
                result.append(controller.skip("next", sid))
            elif action == "prev":
                result.append(controller.skip("prev", sid))
            elif action == "restart":
                result.append(controller.seek(0.0, sid))
            else:
                result.append(controller.pause(sid) if not self._want_playing else controller.play(sid))

        def done() -> None:
            self._reconcile(result[0] if result else None)
            self.host.poll_media()

        if action == "toggle":                      # answer instantly, then believe the player
            self._base_pos = self._position()       # freeze the bar where it is (it used to jump back)
            self._playing = not self._playing
            self._moving = self._playing
            self._want_playing = self._playing
            self._base_at = time.time()
            self._busy_until = time.time() + 1.5
            self.play_button.set_kind("pause" if self._playing else "play")
            self.wave.set_playing(self._playing)
        elif action == "restart":
            self._base_pos, self._base_at = 0.0, time.time()
            self._busy_until = time.time() + 0.8
        self.host.run_async(work, then=done)
        QTimer.singleShot(900, self.host.poll_media)      # players report the new state a beat late

    def _reconcile(self, result) -> None:
        """Take the player's own playback status as the truth and put the button where it says.

        The click is optimistic so the button answers at once; this is the part that makes
        it dependable, because a player that refused the command puts the button back.
        """
        playing = None
        message = ""
        failed = False
        if isinstance(result, dict):
            playing = result.get("playing")
            message = str(result.get("message") or "")
            failed = not result.get("ok", False)
        elif isinstance(result, str):
            message = result
        self._busy_until = 0.0                      # the answer is in: stop ignoring polls
        if playing is not None:
            confirmed = self.status.confirm(bool(playing))
            self._playing = confirmed
            self._moving = confirmed
            self._want_playing = confirmed
            self._reported = None
            self._base_at = time.time()
            self.play_button.set_kind("pause" if self._playing else "play")
            self.wave.set_playing(self._playing)
        if failed and message:
            self.host.notify(message, 2600)

    def _pick(self, sid: str) -> None:
        self.selected = sid
        self.on_media({"sessions": self.sessions, "current": sid})

    def _on_seek_move(self, value: float) -> None:
        self._seeking = True
        self.elapsed.setText(fmt(value * self._duration))

    def _on_seek_end(self, value: float) -> None:
        self._base_pos = value * self._duration
        self._base_at = time.time()
        self._busy_until = time.time() + 1.0
        sid = self.current
        self.host.run_async(lambda: self.host.controller.seek(value, sid), then=self.host.poll_media)
        QTimer.singleShot(600, lambda: setattr(self, "_seeking", False))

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
