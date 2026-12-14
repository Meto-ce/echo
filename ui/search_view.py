"""Search results in their own bubble: opens from the notch, click a card to open the page."""
from __future__ import annotations

import webbrowser

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from ui import icons
from ui.badge import draw_badge
from ui.bubble import Bubble
from ui.controls import IconButton
from ui.motion import clamp
from ui.theme import qcolor


class ResultCard(QWidget):
    def __init__(self, result: dict, theme) -> None:
        super().__init__()
        self.result, self.theme, self.hover = result, theme, False
        self.setMinimumHeight(96)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(result.get("url", ""))

    def enterEvent(self, event) -> None:
        self.hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        url = self.result.get("url", "")
        if event.button() == Qt.LeftButton and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 3, -1, -3)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(30 if self.hover else 16))
        painter.drawRoundedRect(rect, 14, 14)
        host = self.result.get("host", "")
        draw_badge(painter, QRectF(rect.right() - 40, rect.top() + 12, 28, 28), host, self.theme.qfont(10, 700))
        left, width = rect.left() + 14, rect.width() - 64
        painter.setPen(qcolor(self.theme.accent))
        painter.setFont(self.theme.qfont(10.5, 600))
        painter.drawText(QRectF(left, rect.top() + 8, width, 22), Qt.AlignVCenter | Qt.AlignRight,
                         painter.fontMetrics().elidedText(self.result.get("title", ""), Qt.ElideRight, int(width)))
        painter.setPen(qcolor(self.theme.muted))
        painter.setFont(self.theme.qfont(8.5))
        painter.drawText(QRectF(left, rect.top() + 30, width, 16), Qt.AlignVCenter | Qt.AlignRight, host)
        painter.setPen(qcolor(self.theme.text, 215))
        painter.setFont(self.theme.qfont(9.5))
        painter.drawText(QRectF(left, rect.top() + 48, width, rect.height() - 52),
                         Qt.AlignTop | Qt.AlignRight | Qt.TextWordWrap, self.result.get("snippet", ""))
        painter.end()


class SearchView(Bubble):
    submitted = Signal(str)

    def __init__(self, theme) -> None:
        super().__init__(theme, "بحث", (560, 640))
        self.setLayoutDirection(Qt.RightToLeft)
        shell = QWidget()
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("دوّر على حاجة تانية…")
        self.input.setMinimumHeight(38)
        self.input.returnPressed.connect(lambda: self.submitted.emit(self.input.text().strip()))
        row.addWidget(self.input, 1)
        self.go_button = IconButton("search", theme, size=38, accent=True, glyph=0.46, tip="ابحث")
        self.go_button.clicked.connect(lambda: self.submitted.emit(self.input.text().strip()))
        row.addWidget(self.go_button)
        layout.addLayout(row)
        self.status = QLabel("")
        layout.addWidget(self.status)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.rows = QVBoxLayout(self.holder)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(2)
        self.scroll.setWidget(self.holder)
        layout.addWidget(self.scroll, 1)
        self.set_content(shell)
        self.set_theme(theme)

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        if hasattr(self, "status"):
            self.status.setFont(theme.qfont(9.5))
            self.status.setStyleSheet(f"color:{theme.muted}; background:transparent;")
            self.holder.setStyleSheet("background:transparent;")
            self.go_button.set_theme(theme)
            for i in range(self.rows.count()):
                card = self.rows.itemAt(i).widget()
                if isinstance(card, ResultCard):
                    card.theme = theme
                    card.update()

    def _clear(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

    def show_busy(self, query: str) -> None:
        self.set_title(f"بحث: {query}")
        self.input.setText(query)
        self._clear()
        self.status.setText("بدوّر…")

    def show_results(self, query: str, results: list[dict], error: str = "") -> None:
        self.set_title(f"بحث: {query}")
        self.input.setText(query)
        self._clear()
        if error:
            self.status.setText(error)
        else:
            self.status.setText(f"{len(results)} نتيجة" if results else "ملقيتش حاجة")
        for result in results:
            self.rows.addWidget(ResultCard(result, self.theme))
        self.rows.addStretch(1)
