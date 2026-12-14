"""A round letter badge with a colour made from the app's name: the same app always looks the same."""
from __future__ import annotations

import zlib

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter


def badge_colors(name: str) -> tuple[QColor, QColor]:
    hue = zlib.crc32((name or "?").lower().encode("utf-8")) % 360
    return QColor.fromHsl(hue, 190, 118), QColor.fromHsl((hue + 38) % 360, 200, 82)


def draw_badge(painter: QPainter, rect: QRectF, name: str, font, opacity: float = 1.0) -> None:
    first, second = badge_colors(name)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0, first)
    gradient.setColorAt(1, second)
    painter.save()
    painter.setOpacity(opacity)
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, rect.width() * 0.32, rect.height() * 0.32)
    painter.setPen(QColor(255, 255, 255, 235))
    painter.setFont(font)
    letter = (name or "?").strip()[:1].upper() or "?"
    painter.drawText(rect, Qt.AlignCenter, letter)
    painter.restore()
