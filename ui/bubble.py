"""
Bubble: the frameless floating window that holds the full chat or the settings.

The notch stays small on purpose; anything that needs room opens in one of
these. It fades and rises in, drags by its header, and closes on Esc.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui import localize
from ui.controls import IconButton
from ui.theme import qcolor


class Bubble(QWidget):
    closed = Signal()
    HEADER = 48

    def __init__(self, theme, title: str = "", size: tuple[int, int] = (480, 600), parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self._drag: QPoint | None = None
        self._anim: QVariantAnimation | None = None
        self._source: QRect | None = None
        self._final = QRect()
        self._closing = False
        self._localized = False
        self._radius = float(theme.radius + 6)
        self._normal_min = self.minimumSize()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(*size)
        self._design_size = QSize(*size)
        self.setMinimumSize(380, 420)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        self.header = QWidget(self)
        self.header.setFixedHeight(self.HEADER)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(18, 8, 12, 4)
        head.setSpacing(8)
        self.title_label = QLabel(title, self.header)
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.close_button = IconButton("close", theme, size=28, tip="إغلاق (Esc)", parent=self.header)
        self.close_button.clicked.connect(self.close_bubble)
        head.addWidget(self.close_button)
        outer.addWidget(self.header)

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(14, 2, 14, 14)
        self.body_layout.setSpacing(0)
        outer.addWidget(self.body, 1)

        self.set_theme(theme)
        self.setWindowTitle(title)

    # -- content -----------------------------------------------------------------
    def set_content(self, widget: QWidget) -> None:
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().setParent(None)
        self.body_layout.addWidget(widget)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)
        self.setWindowTitle(title)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.setStyleSheet(theme.qss())
        self.title_label.setFont(theme.qfont(11, 600))
        self.title_label.setStyleSheet(f"color:{theme.text}; background:transparent;")
        self.header.setStyleSheet("background:transparent;")
        self.body.setStyleSheet("background:transparent;")
        self.close_button.set_theme(theme)
        self.update()

    # -- showing -----------------------------------------------------------------
    def _target_rect(self) -> QRect:
        screen = QApplication.primaryScreen().availableGeometry()
        size = self._design_size
        return QRect(screen.center().x() - size.width() // 2,
                     screen.top() + max(36, (screen.height() - size.height()) // 2),
                     size.width(), size.height())

    def show_centered(self, source: QRect | None = None) -> None:
        """Open centred on screen. With `source` (the notch), the bubble grows out of it.

        Asking again while it is already open (or opening) only brings it forward: restarting the
        animation of a visible window is what made it flash open and shut.
        """
        if self.isVisible() and not self._closing:
            self.raise_()
            self.activateWindow()
            return
        if not self._localized:                  # translating every label is done once, not on every open
            localize.apply(self)
            self._localized = True
        self._stop_anim()
        self.setMinimumSize(self._normal_min)
        self._closing = False
        self._final = QRect(self._target_rect())
        self._source = QRect(source) if source is not None else None
        if self._source is None:
            self.setGeometry(self._final.translated(0, 18))
            self._animate(0.0, 1.0, grow=False)
        else:
            self._remember_min()
            self.setMinimumSize(0, 0)
            self._set_content(False)
            self.setGeometry(self._source)
            self._radius = 14.0
            self.setWindowOpacity(0.0)
            self._animate(0.0, 1.0, grow=True)
        self.show()
        self.raise_()
        self.activateWindow()

    def close_bubble(self) -> None:
        if not self.isVisible() or self._closing:
            return
        if self._source is None:
            self.hide()
            self.closed.emit()
            return
        self._closing = True
        self._stop_anim()
        self._remember_min()
        self.setMinimumSize(0, 0)
        self._set_content(False)
        self._animate(1.0, 0.0, grow=True, duration=200)

    def _remember_min(self) -> None:
        if self.minimumSize().width() > 0:           # 0 means an animation already shrank it
            self._normal_min = self.minimumSize()

    def _stop_anim(self) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None

    def _animate(self, start: float, end: float, grow: bool, duration: int = 300) -> None:
        anim = QVariantAnimation(self)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.setDuration(duration)
        anim.setEasingCurve(QEasingCurve.OutCubic if end > start else QEasingCurve.InCubic)
        if grow:
            anim.valueChanged.connect(self._frame)
        else:
            anim.valueChanged.connect(self._slide)
        anim.finished.connect(lambda: self._finished(end))
        self._anim = anim
        anim.start()

    @staticmethod
    def _mix(a: QRect, b: QRect, t: float) -> QRect:
        return QRect(round(a.x() + (b.x() - a.x()) * t), round(a.y() + (b.y() - a.y()) * t),
                     max(1, round(a.width() + (b.width() - a.width()) * t)),
                     max(1, round(a.height() + (b.height() - a.height()) * t)))

    def _frame(self, t: float) -> None:
        """Grow from the notch: the shell stretches first, the content fades in once there is room."""
        # Only the empty shell changes size while it grows: the content is hidden, so nothing inside
        # is laid out or repainted per frame. It is shown once, when the shell has arrived.
        t = max(0.0, min(1.0, t))
        self.setGeometry(self._mix(self._source, self._final, t))
        self._radius = 14.0 + (self.theme.radius + 6 - 14.0) * t
        self.setWindowOpacity(max(0.0, min(1.0, t * 4.0)))

    def _slide(self, t: float) -> None:
        self.setGeometry(self._final.translated(0, round(18 * (1.0 - t))))
        self.setWindowOpacity(max(0.0, min(1.0, t)))

    def _finished(self, end: float) -> None:
        self._anim = None
        if end == 0.0 and self._closing:
            self._closing = False
            self.hide()
            self.setMinimumSize(self._normal_min)
            self.closed.emit()
            return
        if self._source is not None:
            self.setGeometry(self._final)
            self.setMinimumSize(self._normal_min)
            self._set_content(True, 1.0)
        self.setWindowOpacity(1.0)
        self._radius = self.theme.radius + 6

    def _set_content(self, visible: bool, amount: float = 1.0) -> None:
        for part in (self.header, self.body):
            if visible:
                if part.isHidden():
                    part.show()
                effect = part.graphicsEffect()
                if amount >= 1.0:
                    if effect is not None:
                        part.setGraphicsEffect(None)
                else:
                    if not isinstance(effect, QGraphicsOpacityEffect):
                        effect = QGraphicsOpacityEffect(part)
                        part.setGraphicsEffect(effect)
                    effect.setOpacity(amount)
            else:
                part.hide()

    # -- window behaviour --------------------------------------------------------
    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_bubble()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and event.position().y() <= self.HEADER:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self._radius
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(self.theme.panel, 252))
        painter.drawRoundedRect(rect, radius, radius)
        glow = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        glow.setColorAt(0.0, self.theme.q("accent", 26))
        glow.setColorAt(0.35, self.theme.q("accent", 0))
        painter.setBrush(glow)
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(QPen(self.theme.q("accent", 70), 1.2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()
