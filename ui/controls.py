"""
The painted controls every panel is built from.

Nothing here is a stock Qt widget: each control draws itself from the theme and
moves on springs (see motion.py), so a hover, a toggle or a drag feels alive and
never snaps. They are direction-aware: in a right-to-left window they mirror.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from ui import icons
from ui.motion import Spring, clamp
from ui.theme import mix, qcolor


class Animated:
    """Mixin: named springs that repaint the widget until they settle."""

    def _init_anim(self) -> None:
        self._springs: dict[str, Spring] = {}
        self._clock = QElapsedTimer()
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._anim_tick)

    def spring(self, name: str, value: float = 0.0, stiffness: float = 380.0, damping: float = 26.0) -> Spring:
        spring = self._springs.get(name)
        if spring is None:
            spring = self._springs[name] = Spring(value, stiffness, damping)
        return spring

    def go(self, name: str, target: float, snap: bool = False) -> None:
        spring = self.spring(name, target)
        if snap:
            spring.snap(target)
            self.update()
            return
        spring.target = float(target)
        if not self._anim_timer.isActive():
            self._clock.start()
            self._anim_timer.start()

    def val(self, name: str) -> float:
        return self.spring(name).value

    def _anim_tick(self) -> None:
        dt = max(0.001, self._clock.restart() / 1000.0)
        moving = False
        for spring in self._springs.values():
            moving = spring.step(dt) or moving
        self.update()
        if not moving:
            self._anim_timer.stop()


def lead(widget: QWidget) -> Qt.AlignmentFlag:
    """The side text starts on: left in a left-to-right window, right in a right-to-left one."""
    return Qt.AlignRight if widget.isRightToLeft() else Qt.AlignLeft


class IconButton(QAbstractButton, Animated):
    """A painted glyph with a soft hover halo. `accent=True` draws it as a filled circle."""

    def __init__(self, kind: str, theme, size: int = 30, tip: str = "", accent: bool = False,
                 glyph: float = 0.52, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.kind, self.theme, self.accent, self.glyph = kind, theme, accent, glyph
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        if tip:
            self.setToolTip(tip)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.update()

    def enterEvent(self, event) -> None:
        self.go("hover", 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.go("hover", 0.0)
        self.go("press", 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self.go("press", 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self.go("press", 0.0)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        hover, press = clamp(self.val("hover")), clamp(self.val("press"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        scale = 1.0 - 0.08 * press
        painter.translate(rect.center())
        painter.scale(scale, scale)
        painter.translate(-rect.center())
        if self.accent:
            top = qcolor(self.theme.gradient[0])
            bottom = qcolor(self.theme.gradient[-1])
            fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
            fill.setColorAt(0, mix(top, QColor("white"), 0.12 * hover))
            fill.setColorAt(1, mix(bottom, QColor("white"), 0.12 * hover))
            painter.setBrush(QBrush(fill))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(rect)
            colour = qcolor(self.theme.on_accent)
        else:
            if hover > 0.01:
                painter.setBrush(self.theme.tint(int(34 * hover)))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(rect)
            colour = mix(qcolor(self.theme.muted), qcolor(self.theme.text), 0.35 + 0.65 * hover)
            if self.isChecked():
                colour = qcolor(self.theme.accent)
        if not self.isEnabled():
            colour.setAlpha(90)
        side = min(rect.width(), rect.height()) * self.glyph
        icons.draw(painter, self.kind, QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side),
                   colour, weight=1.7)
        painter.end()


class TabBar(QWidget, Animated):
    """Icon tabs with a pill that glides to the active one."""

    changed = Signal(str)

    def __init__(self, items: list[tuple[str, str, str]], theme, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.items = items            # (key, icon, tooltip)
        self.theme = theme
        self.active = items[0][0] if items else ""
        self._hover = -1
        self.cell = 46
        self.setFixedHeight(34)
        self.setFixedWidth(self.cell * len(items) + 8)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.go("pill", self._index(), snap=True)

    def _index(self) -> int:
        for i, (key, _, _) in enumerate(self.items):
            if key == self.active:
                return i
        return 0

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_active(self, key: str, animate: bool = True) -> None:
        if key == self.active:
            return
        self.active = key
        self.go("pill", self._index(), snap=not animate)

    def _cell_at(self, x: float) -> int:
        i = int((x - 4) // self.cell)
        return i if 0 <= i < len(self.items) else -1

    def mouseMoveEvent(self, event) -> None:
        i = self._cell_at(event.position().x())
        if i != self._hover:
            self._hover = i
            self.setToolTip(self.items[i][2] if i >= 0 else "")
            self.update()

    def leaveEvent(self, event) -> None:
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        i = self._cell_at(event.position().x())
        if i >= 0 and event.button() == Qt.LeftButton:
            key = self.items[i][0]
            self.set_active(key)
            self.changed.emit(key)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        track = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(14))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)

        x = 4 + self.val("pill") * self.cell
        pill = QRectF(x, 3, self.cell, self.height() - 6)
        fill = QLinearGradient(pill.topLeft(), pill.bottomRight())
        fill.setColorAt(0, qcolor(self.theme.gradient[0], 255))
        fill.setColorAt(1, qcolor(self.theme.gradient[-1], 255))
        glow = int(70 * self.theme.glow)
        if glow:
            painter.setBrush(qcolor(self.theme.accent, glow))
            painter.drawRoundedRect(pill.adjusted(-3, -2, 3, 3), pill.height() / 2 + 3, pill.height() / 2 + 3)
        painter.setBrush(QBrush(fill))
        painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)

        for i, (key, kind, _) in enumerate(self.items):
            cell = QRectF(4 + i * self.cell, 3, self.cell, self.height() - 6)
            reach = clamp(1.0 - abs(self.val("pill") - i))
            colour = mix(qcolor(self.theme.muted), qcolor(self.theme.on_accent), reach)
            if i == self._hover and reach < 0.5:
                colour = mix(colour, qcolor(self.theme.text), 0.7)
            side = 17
            icons.draw(painter, kind, QRectF(cell.center().x() - side / 2, cell.center().y() - side / 2, side, side),
                       colour, weight=1.7)
        painter.end()


class Toggle(QAbstractButton, Animated):
    """An iOS-style switch. Mirrors in a right-to-left window."""

    def __init__(self, theme, checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.theme = theme
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.go("on", 1.0 if checked else 0.0, snap=True)
        self.toggled.connect(lambda on: self.go("on", 1.0 if on else 0.0))

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        on = clamp(self.val("on"))
        track = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        off_colour = self.theme.tint(40)
        accent = qcolor(self.theme.accent)
        painter.setPen(Qt.NoPen)
        painter.setBrush(mix(off_colour, accent, on))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        knob = track.height() - 6
        travel = track.width() - knob - 6
        progress = (1.0 - on) if self.isRightToLeft() else on
        x = track.left() + 3 + travel * progress
        painter.setBrush(QColor("#FFFFFF") if self.theme.dark or on > 0.5 else QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(x, track.top() + 3, knob, knob))
        if not self.isEnabled():
            painter.fillRect(self.rect(), Qt.transparent)
        painter.end()


class GlassSlider(QWidget, Animated):
    """A fat, rounded slider: the fill is the value, the knob appears on hover or drag.

    value is 0..1. `moved(float)` fires continuously while dragging and
    `released(float)` once when the finger lifts, so callers can apply a heavy
    change (brightness, seeking) only at the end.
    """

    moved = Signal(float)
    released = Signal(float)

    def __init__(self, theme, icon: str = "", height: int = 30, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.theme = theme
        self.icon = icon
        self._value = 0.0
        self._drag = False
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.go("fill", 0.0, snap=True)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def value(self) -> float:
        return self._value

    def set_value(self, value: float, animate: bool = True) -> None:
        if self._drag:
            return
        self._value = clamp(value)
        self.go("fill", self._value, snap=not animate)

    def setEnabled(self, enabled: bool) -> None:
        super().setEnabled(enabled)
        self.update()

    def _from_x(self, x: float) -> float:
        inner = self._inner()
        ratio = clamp((x - inner.left()) / max(1.0, inner.width()))
        return 1.0 - ratio if self.isRightToLeft() else ratio

    def _inner(self) -> QRectF:
        pad = self.height() / 2
        left = pad + (self.height() * 0.55 if self.icon else 0)
        return QRectF(left, 0, max(10.0, self.width() - left - pad), self.height())

    def enterEvent(self, event) -> None:
        self.go("hover", 1.0)

    def leaveEvent(self, event) -> None:
        if not self._drag:
            self.go("hover", 0.0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.isEnabled():
            self._drag = True
            self._value = self._from_x(event.position().x())
            self.go("fill", self._value, snap=True)
            self.go("hover", 1.0)
            self.moved.emit(self._value)

    def mouseMoveEvent(self, event) -> None:
        if self._drag:
            self._value = self._from_x(event.position().x())
            self.go("fill", self._value, snap=True)
            self.moved.emit(self._value)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag:
            self._drag = False
            self.released.emit(self._value)
            if not self.underMouse():
                self.go("hover", 0.0)

    def wheelEvent(self, event) -> None:
        if not self.isEnabled():
            return
        step = 0.04 if event.angleDelta().y() > 0 else -0.04
        self._value = clamp(self._value + step)
        self.go("fill", self._value)
        self.moved.emit(self._value)
        self.released.emit(self._value)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        h = float(self.height())
        body = QRectF(0, 1, self.width(), h - 2)
        hover = clamp(self.val("hover"))
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(int(20 + 8 * hover)))
        painter.drawRoundedRect(body, body.height() / 2, body.height() / 2)

        fill = clamp(self.val("fill"))
        clip = QPainterPath()
        clip.addRoundedRect(body, body.height() / 2, body.height() / 2)
        painter.setClipPath(clip)
        width = max(body.height(), body.width() * fill) if fill > 0.001 else 0.0
        if width:
            rect = QRectF(body.right() - width, body.top(), width, body.height()) if self.isRightToLeft() \
                else QRectF(body.left(), body.top(), width, body.height())
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0, qcolor(self.theme.gradient[0]))
            gradient.setColorAt(1, qcolor(self.theme.gradient[-1]))
            painter.setBrush(QBrush(gradient))
            painter.setOpacity(1.0 if self.isEnabled() else 0.4)
            painter.drawRoundedRect(rect, body.height() / 2, body.height() / 2)
            painter.setOpacity(1.0)
        painter.setClipping(False)

        if self.icon:
            side = h * 0.46
            on_fill = width > h * 0.9
            colour = qcolor(self.theme.on_accent) if on_fill else qcolor(self.theme.muted)
            x = body.right() - h * 0.5 - side / 2 if self.isRightToLeft() else body.left() + h * 0.5 - side / 2
            icons.draw(painter, self.icon, QRectF(x, body.center().y() - side / 2, side, side), colour, weight=1.6)
        painter.end()


class Tile(QAbstractButton, Animated):
    """A big toggle: icon, title, a line of detail. Glows with the theme gradient when on."""

    def __init__(self, kind: str, title: str, theme, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.kind, self.title, self.theme = kind, title, theme
        self.detail = ""
        self.on = False
        self.available = True
        self.busy = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMinimumHeight(64)
        self.go("on", 0.0, snap=True)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_state(self, on: bool, detail: str = "", available: bool = True) -> None:
        self.detail = detail
        self.available = available
        self.on = bool(on) and available
        self.setEnabled(available)
        self.go("on", 1.0 if self.on else 0.0)
        self.update()

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        if busy:
            self.go("busy", 1.0)
        else:
            self.go("busy", 0.0)

    def enterEvent(self, event) -> None:
        self.go("hover", 1.0)

    def leaveEvent(self, event) -> None:
        self.go("hover", 0.0)
        self.go("press", 0.0)

    def mousePressEvent(self, event) -> None:
        self.go("press", 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self.go("press", 0.0)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        on, hover, press = clamp(self.val("on")), clamp(self.val("hover")), clamp(self.val("press"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        scale = 1.0 - 0.03 * press + 0.008 * hover
        painter.translate(rect.center())
        painter.scale(scale, scale)
        painter.translate(-rect.center())
        radius = 16.0

        painter.setPen(Qt.NoPen)
        base = self.theme.tint(int(16 + 8 * hover))
        painter.setBrush(base)
        painter.drawRoundedRect(rect, radius, radius)
        if on > 0.01:
            if self.theme.glow > 0:
                painter.setBrush(qcolor(self.theme.accent, int(60 * on * self.theme.glow)))
                painter.drawRoundedRect(rect.adjusted(-2, 0, 2, 4), radius + 2, radius + 2)
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            gradient.setColorAt(0, qcolor(self.theme.gradient[0], int(255 * on)))
            gradient.setColorAt(1, qcolor(self.theme.gradient[-1], int(255 * on)))
            painter.setBrush(QBrush(gradient))
            painter.drawRoundedRect(rect, radius, radius)

        fg = mix(qcolor(self.theme.text), qcolor(self.theme.on_accent), on)
        sub = mix(qcolor(self.theme.muted), qcolor(self.theme.on_accent), on * 0.85)
        if not self.available:
            fg.setAlpha(110)
            sub.setAlpha(100)

        pad = 14.0
        badge = QRectF(rect.left() + pad, rect.top() + pad, 30, 30) if not self.isRightToLeft() \
            else QRectF(rect.right() - pad - 30, rect.top() + pad, 30, 30)
        painter.setBrush(mix(self.theme.tint(26), QColor(255, 255, 255, 56), on))
        painter.drawEllipse(badge)
        icons.draw(painter, self.kind, badge.adjusted(7, 7, -7, -7), fg, weight=1.7)

        if self.busy:                                   # a ring that turns while the change is applied
            painter.setPen(QPen(fg, 1.6))
            painter.setBrush(Qt.NoBrush)
            spin = int(time.time() * 300) % 360
            painter.drawArc(badge.adjusted(-3, -3, 3, 3), -spin * 16, 100 * 16)
            QTimer.singleShot(30, self.update)

        flags = (Qt.AlignRight if self.isRightToLeft() else Qt.AlignLeft) | Qt.AlignVCenter
        text_rect = QRectF(rect.left() + pad, rect.top() + pad + 36, rect.width() - 2 * pad, rect.height() - pad - 40)
        painter.setPen(fg)
        painter.setFont(self.theme.qfont(10.5, 600))
        title_rect = QRectF(text_rect.left(), badge.bottom() + 6, text_rect.width(), 20)
        painter.drawText(title_rect, flags, self.title)
        painter.setPen(sub)
        painter.setFont(self.theme.qfont(8.5))
        painter.drawText(QRectF(text_rect.left(), title_rect.bottom() - 1, text_rect.width(), 18), flags,
                         painter.fontMetrics().elidedText(self.detail, Qt.ElideRight, int(text_rect.width())))
        painter.end()

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(150, 104)


class Pill(QAbstractButton, Animated):
    """A small text button. `primary` fills with the accent gradient, otherwise a quiet outline."""

    def __init__(self, text: str, theme, kind: str = "", primary: bool = False, height: int = 32, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.theme, self.kind, self.primary = theme, kind, primary
        self.setText(text)
        self.setFixedHeight(height)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)       # a pill is as wide as its text, never stretched

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()

    def sizeHint(self):
        from PySide6.QtCore import QSize
        metrics = QFontMetrics(self.theme.qfont(9.5, 600))
        width = metrics.horizontalAdvance(self.text()) + 28 + (22 if self.kind else 0)
        return QSize(max(64, width), self.height())

    def enterEvent(self, event) -> None:
        self.go("hover", 1.0)

    def leaveEvent(self, event) -> None:
        self.go("hover", 0.0)
        self.go("press", 0.0)

    def mousePressEvent(self, event) -> None:
        self.go("press", 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self.go("press", 0.0)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        hover, press = clamp(self.val("hover")), clamp(self.val("press"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = rect.height() / 2
        painter.translate(rect.center())
        painter.scale(1.0 - 0.04 * press, 1.0 - 0.04 * press)
        painter.translate(-rect.center())
        if self.primary:
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0, mix(qcolor(self.theme.gradient[0]), QColor("white"), 0.14 * hover))
            gradient.setColorAt(1, mix(qcolor(self.theme.gradient[-1]), QColor("white"), 0.14 * hover))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(gradient))
            fg = qcolor(self.theme.on_accent)
        else:
            painter.setPen(QPen(self.theme.tint(int(40 + 40 * hover)), 1.0))
            painter.setBrush(self.theme.tint(int(10 + 16 * hover)))
            fg = qcolor(self.theme.text)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(fg)
        painter.setFont(self.theme.qfont(9.5, 600))
        content = rect
        if self.kind:
            side = 15
            metrics = painter.fontMetrics()
            total = side + 7 + metrics.horizontalAdvance(self.text())
            x = rect.center().x() - total / 2
            icons.draw(painter, self.kind, QRectF(x, rect.center().y() - side / 2, side, side), fg, weight=1.6)
            content = QRectF(x + side + 7, rect.top(), total - side - 7 + 2, rect.height())
            painter.drawText(content, Qt.AlignLeft | Qt.AlignVCenter, self.text())
        else:
            painter.drawText(content, Qt.AlignCenter, self.text())
        painter.end()
