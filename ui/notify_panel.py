"""The Notifications tab: newest first, click one to dismiss it, 'clear all' at the top."""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from core.i18n import tr, tr_text
from ui.badge import draw_badge
from ui.controls import Pill
from ui.theme import qcolor


def ago(then: float) -> str:
    seconds = max(0, int(time.time() - then))
    if seconds < 60:
        return "دلوقتي"
    if seconds < 3600:
        return tr("من {n} د").format(n=seconds // 60)
    if seconds < 86400:
        return tr("من {n} س").format(n=seconds // 3600)
    return tr("من {n} يوم").format(n=seconds // 86400)


class NoteCard(QWidget):
    dismissed = Signal(int)

    def __init__(self, item: dict, theme) -> None:
        super().__init__()
        self.item, self.theme = item, theme
        self.setFixedHeight(62)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("اسحبها يمين أو شمال عشان تمسحها")
        self.offset, self._press = 0.0, None

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press = event.position().x()

    def mouseMoveEvent(self, event) -> None:
        if self._press is not None:
            self.offset = event.position().x() - self._press
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or self._press is None:
            return
        far = abs(self.offset) > self.width() * 0.28
        near_x = event.position().x() < 34                        # the little × at the left edge
        self._press, self.offset = None, 0.0
        if far or near_x:
            self.dismissed.emit(int(self.item.get("id", 0)))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 2, -1, -2).translated(self.offset, 0)
        painter.setOpacity(max(0.25, 1.0 - abs(self.offset) / max(1.0, self.width())))
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(18 if self.item.get("read") else 30))
        painter.drawRoundedRect(rect, 14, 14)
        draw_badge(painter, QRectF(rect.left() + 10, rect.top() + 9, 34, 34), self.item.get("app", "?"),
                   self.theme.qfont(12, 700))
        text_left = rect.left() + 54
        painter.setPen(qcolor(self.theme.text))
        painter.setFont(self.theme.qfont(10, 600))
        title = painter.fontMetrics().elidedText(self.item.get("title", ""), Qt.ElideRight, int(rect.width() - 200))
        painter.drawText(QRectF(text_left, rect.top() + 6, rect.width() - 200, 20), Qt.AlignVCenter | Qt.AlignLeft, title)
        painter.setPen(qcolor(self.theme.muted))
        painter.setFont(self.theme.qfont(8))
        painter.drawText(QRectF(rect.right() - 150, rect.top() + 6, 140, 20), Qt.AlignVCenter | Qt.AlignRight,
                         f"{self.item.get('app', '')} · {ago(self.item.get('time', 0))}")
        painter.setFont(self.theme.qfont(9))
        body = painter.fontMetrics().elidedText(self.item.get("body", ""), Qt.ElideRight, int(rect.width() - 66))
        painter.drawText(QRectF(text_left, rect.top() + 27, rect.width() - 66, 22), Qt.AlignVCenter | Qt.AlignLeft, body)
        painter.end()


class NotifyPanel(QWidget):
    def __init__(self, host, parent=None) -> None:
        super().__init__(parent)
        self.host, self.theme = host, host.theme
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 0, 4, 2)
        root.setSpacing(8)
        top = QHBoxLayout()
        self.caption = QLabel("")
        top.addWidget(self.caption, 1)
        self.test_button = Pill("جرّب إشعار", self.theme, kind="bell", height=30)
        self.test_button.clicked.connect(lambda: host.rt.notifications.post("echo", "إشعار تجريبي", "كده هتشوف الإشعارات في النوتش"))
        self.clear_button = Pill("امسح الكل", self.theme, kind="trash", height=30)
        self.clear_button.clicked.connect(self._clear)
        top.addWidget(self.test_button)
        top.addWidget(self.clear_button)
        root.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.rows = QVBoxLayout(self.holder)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(4)
        self.scroll.setWidget(self.holder)
        root.addWidget(self.scroll, 1)
        self.set_theme(self.theme)
        self.refresh()

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.caption.setFont(theme.qfont(9.5))
        self.caption.setStyleSheet(f"color:{theme.muted}; background:transparent;")
        self.holder.setStyleSheet("background:transparent;")
        self.test_button.set_theme(theme)
        self.clear_button.set_theme(theme)
        self.refresh()

    def refresh(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        items = self.host.rt.notifications.recent(40)
        notes = getattr(self.host, "win_notes", None)
        state = getattr(notes, "state", "") if notes is not None else ""
        if state in ("denied", "asking", "missing", "failed", "quiet"):      # "quiet" = allowed, nothing arrived
            self.caption.setText(tr_text(notes.status_line()))       # why nothing from Windows is arriving
        else:
            self.caption.setText(tr_text(f"{len(items)} إشعار") if items else "مفيش إشعارات")
        for entry in items:
            card = NoteCard(entry, self.theme)
            card.dismissed.connect(self._dismiss)
            self.rows.addWidget(card)
        if not items:
            empty = QLabel("كل حاجة هادية 🌙")
            empty.setAlignment(Qt.AlignCenter)
            empty.setFont(self.theme.qfont(11))
            empty.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
            self.rows.addWidget(empty)
        self.rows.addStretch(1)

    def _dismiss(self, item_id: int) -> None:
        self.host.rt.notifications.dismiss(item_id)
        self.refresh()

    def _clear(self) -> None:
        self.host.rt.notifications.clear()
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.host.rt.notifications.mark_read()
        self.refresh()
