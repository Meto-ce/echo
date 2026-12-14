"""Tray icon: the only reliable way to quit a notch that has no window frame."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ui.theme import qcolor


def make_icon(theme) -> QIcon:
    """Two oval eyes on a rounded square, in the current theme."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(qcolor(theme.surface))
    painter.drawRoundedRect(QRectF(2, 8, 60, 48), 18, 18)
    painter.setBrush(qcolor(theme.accent))
    painter.drawRoundedRect(QRectF(18, 22, 10, 20), 5, 5)
    painter.drawRoundedRect(QRectF(36, 22, 10, 20), 5, 5)
    painter.end()
    return QIcon(pix)


class Tray:
    def __init__(self, island, app) -> None:
        self.island = island
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.icon = QSystemTrayIcon(make_icon(island.theme), app)
        self.icon.setToolTip("echo")
        self.menu = QMenu()
        self.menu.addAction("افتح / اقفل", island.toggle)
        self.menu.addAction("الإعدادات", island.open_settings)
        self.menu.addAction("الشات الكبير", island.open_chat_bubble)
        self.menu.addSeparator()
        self.menu.addAction("اقفل echo", app.quit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._clicked)

    def _clicked(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.island.toggle()

    def show(self) -> None:
        if self.available:
            self.icon.show()
