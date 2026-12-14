"""
Vector glyphs, drawn by hand.

Nothing here depends on a font having the character, so the notch looks the
same on every Windows install. Every glyph is drawn inside the unit square of
the rect it is given, so one call works at any size.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

KINDS = (
    "chat", "media", "system", "settings", "play", "pause", "next", "prev",
    "close", "expand", "send", "wifi", "bluetooth", "volume", "brightness", "mute",
    "battery", "check", "thumb_up", "thumb_down", "copy", "plus", "trash", "lock", "camera",
    "mic", "fingerprint", "sparkle", "palette", "screenshot", "info", "moon", "shield",
    "pulse", "bolt", "cloud", "chevron", "refresh", "shuffle", "sensor", "cursor", "text",
    "bell", "search", "clock", "link", "eye", "globe", "mic_off",
)


def draw(painter: QPainter, kind: str, rect: QRectF, color, weight: float = 1.6) -> None:
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    colour = QColor(color) if not isinstance(color, QColor) else color
    pen = QPen(colour, weight)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    side = max(1.0, min(rect.width(), rect.height()))
    stroke = max(0.8, float(weight)) / side    # a stroke of `weight` device pixels
    pen.setWidthF(stroke)
    painter.setPen(pen)
    painter.translate(rect.center())
    painter.scale(side, side)              # now everything is in [-0.5, 0.5]

    def path(points, close=False, fill=False):
        p = QPainterPath()
        p.moveTo(QPointF(*points[0]))
        for point in points[1:]:
            p.lineTo(QPointF(*point))
        if close:
            p.closeSubpath()
        if fill:
            painter.setBrush(colour)
            painter.setPen(Qt.NoPen)
        painter.drawPath(p)
        if fill:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(pen)

    if kind == "chat":
        painter.drawRoundedRect(QRectF(-0.40, -0.34, 0.80, 0.56), 0.15, 0.15)
        path([(-0.12, 0.22), (-0.12, 0.44), (0.10, 0.22)])
    elif kind == "media":
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(-0.34, 0.10, 0.26, 0.26))
        painter.drawEllipse(QRectF(0.12, 0.02, 0.26, 0.26))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
        painter.drawLine(QPointF(-0.22, 0.22), QPointF(-0.22, -0.34))
        painter.drawLine(QPointF(0.24, 0.14), QPointF(0.24, -0.42))
        path([(-0.22, -0.34), (0.24, -0.42), (0.24, -0.16), (-0.22, -0.08)])
    elif kind == "system":
        for y, knob in ((-0.26, -0.12), (0.0, 0.16), (0.26, -0.20)):
            painter.drawLine(QPointF(-0.42, y), QPointF(0.42, y))
            painter.setBrush(colour)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QRectF(knob - 0.07, y - 0.07, 0.14, 0.14))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(pen)
    elif kind == "settings":
        # a filled ring with eight teeth: reads as a cog even at 16 px
        ring = QPainterPath()
        ring.addEllipse(QRectF(-0.29, -0.29, 0.58, 0.58))
        hole = QPainterPath()
        hole.addEllipse(QRectF(-0.14, -0.14, 0.28, 0.28))
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        painter.drawPath(ring.subtracted(hole))
        for step in range(8):
            painter.save()
            painter.rotate(step * 45.0)
            painter.drawRoundedRect(QRectF(-0.065, -0.46, 0.13, 0.17), 0.025, 0.025)
            painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "play":
        path([(-0.24, -0.34), (0.34, 0.0), (-0.24, 0.34)], close=True, fill=True)
    elif kind == "pause":
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(-0.24, -0.32, 0.16, 0.64), 0.04, 0.04)
        painter.drawRoundedRect(QRectF(0.08, -0.32, 0.16, 0.64), 0.04, 0.04)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "next":
        path([(-0.34, -0.30), (0.12, 0.0), (-0.34, 0.30)], close=True, fill=True)
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(0.18, -0.30, 0.14, 0.60), 0.04, 0.04)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "prev":
        path([(0.34, -0.30), (-0.12, 0.0), (0.34, 0.30)], close=True, fill=True)
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(-0.32, -0.30, 0.14, 0.60), 0.04, 0.04)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "close":
        painter.setPen(QPen(colour, stroke * 1.2))
        painter.drawLine(QPointF(-0.24, -0.24), QPointF(0.24, 0.24))
        painter.drawLine(QPointF(0.24, -0.24), QPointF(-0.24, 0.24))
    elif kind == "expand":
        for sx, sy in ((1, 1), (-1, -1)):
            painter.drawLine(QPointF(0.02 * sx, 0.02 * sy), QPointF(0.34 * sx, 0.34 * sy))
            painter.drawLine(QPointF(0.34 * sx, 0.34 * sy), QPointF(0.34 * sx, 0.08 * sy))
            painter.drawLine(QPointF(0.34 * sx, 0.34 * sy), QPointF(0.08 * sx, 0.34 * sy))
    elif kind == "wifi":
        painter.setPen(QPen(colour, stroke))
        for radius in (0.20, 0.36, 0.52):
            box = QRectF(-radius, 0.30 - radius, radius * 2, radius * 2)
            painter.drawArc(box, 40 * 16, 100 * 16)
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(-0.055, 0.20, 0.11, 0.11))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "bluetooth":
        painter.drawLine(QPointF(0.0, -0.42), QPointF(0.0, 0.42))
        path([(0.0, -0.42), (0.28, -0.16), (-0.28, 0.16), (0.0, 0.42)])
    elif kind == "volume":
        path([(-0.40, -0.14), (-0.18, -0.14), (0.06, -0.40), (0.06, 0.40), (-0.18, 0.14), (-0.40, 0.14)],
             close=True, fill=True)
        for radius in (0.26, 0.44):
            painter.drawArc(QRectF(-radius, -radius, radius * 2, radius * 2), -55 * 16, 110 * 16)
    elif kind == "mute":
        path([(-0.40, -0.14), (-0.18, -0.14), (0.06, -0.40), (0.06, 0.40), (-0.18, 0.14), (-0.40, 0.14)],
             close=True, fill=True)
        painter.drawLine(QPointF(0.22, -0.20), QPointF(0.46, 0.06))
        painter.drawLine(QPointF(0.46, -0.20), QPointF(0.22, 0.06))
    elif kind == "send":
        path([(-0.36, -0.30), (0.42, 0.0), (-0.36, 0.30), (-0.16, 0.0)], close=True, fill=True)
    elif kind == "battery":
        painter.drawRoundedRect(QRectF(-0.46, -0.20, 0.82, 0.40), 0.10, 0.10)
        painter.drawLine(QPointF(0.43, -0.07), QPointF(0.43, 0.07))
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(-0.38, -0.12, 0.46, 0.24), 0.05, 0.05)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "brightness":
        painter.drawEllipse(QRectF(-0.17, -0.17, 0.34, 0.34))
        for step in range(8):
            angle = math.radians(step * 45.0)
            inner, outer = 0.28, 0.45
            painter.drawLine(
                QPointF(math.cos(angle) * inner, math.sin(angle) * inner),
                QPointF(math.cos(angle) * outer, math.sin(angle) * outer),
            )
    elif kind == "check":
        path([(-0.30, 0.02), (-0.09, 0.24), (0.31, -0.22)])
    elif kind in ("thumb_up", "thumb_down"):
        if kind == "thumb_down":
            painter.scale(1.0, -1.0)
        painter.drawRoundedRect(QRectF(-0.42, -0.04, 0.16, 0.42), 0.04, 0.04)
        path([(-0.20, 0.36), (-0.20, 0.0), (0.02, -0.36), (0.14, -0.32), (0.10, -0.08),
              (0.36, -0.08), (0.36, 0.36)], close=True)
    elif kind == "copy":
        painter.drawRoundedRect(QRectF(-0.10, -0.34, 0.44, 0.52), 0.07, 0.07)
        path([(-0.20, -0.22), (-0.34, -0.22), (-0.34, 0.38), (0.10, 0.38), (0.10, 0.30)])
    elif kind == "plus":
        painter.drawLine(QPointF(0.0, -0.30), QPointF(0.0, 0.30))
        painter.drawLine(QPointF(-0.30, 0.0), QPointF(0.30, 0.0))
    elif kind == "trash":
        painter.drawLine(QPointF(-0.34, -0.22), QPointF(0.34, -0.22))
        path([(-0.12, -0.22), (-0.12, -0.36), (0.12, -0.36), (0.12, -0.22)])
        path([(-0.26, -0.16), (-0.20, 0.38), (0.20, 0.38), (0.26, -0.16)])
    elif kind == "lock":
        painter.drawRoundedRect(QRectF(-0.30, -0.02, 0.60, 0.44), 0.08, 0.08)
        painter.drawArc(QRectF(-0.19, -0.40, 0.38, 0.76), 0, 180 * 16)
    elif kind == "camera":
        painter.drawRoundedRect(QRectF(-0.44, -0.22, 0.88, 0.58), 0.10, 0.10)
        painter.drawEllipse(QRectF(-0.17, -0.10, 0.34, 0.34))
        path([(-0.18, -0.22), (-0.10, -0.34), (0.10, -0.34), (0.18, -0.22)])
    elif kind == "mic":
        painter.drawRoundedRect(QRectF(-0.13, -0.42, 0.26, 0.50), 0.13, 0.13)
        painter.drawArc(QRectF(-0.26, -0.18, 0.52, 0.50), 180 * 16, 180 * 16)
        painter.drawLine(QPointF(0.0, 0.32), QPointF(0.0, 0.44))
        painter.drawLine(QPointF(-0.12, 0.44), QPointF(0.12, 0.44))
    elif kind == "fingerprint":
        for radius, start, span in ((0.12, 20, 320), (0.22, 40, 250), (0.32, 70, 210), (0.42, 100, 160)):
            painter.drawArc(QRectF(-radius, -radius - 0.02, radius * 2, radius * 2), start * 16, span * 16)
        painter.drawLine(QPointF(0.0, -0.02), QPointF(0.0, 0.36))
    elif kind == "sparkle":
        star = QPainterPath()
        star.moveTo(0.0, -0.44)
        star.quadTo(0.04, -0.04, 0.44, 0.0)
        star.quadTo(0.04, 0.04, 0.0, 0.44)
        star.quadTo(-0.04, 0.04, -0.44, 0.0)
        star.quadTo(-0.04, -0.04, 0.0, -0.44)
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawPath(star)
        painter.drawEllipse(QRectF(0.22, -0.40, 0.12, 0.12))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "palette":
        painter.drawEllipse(QRectF(-0.44, -0.40, 0.88, 0.80))
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        for dx, dy in ((-0.20, -0.16), (0.02, -0.24), (0.22, -0.10), (-0.26, 0.08)):
            painter.drawEllipse(QRectF(dx - 0.055, dy - 0.055, 0.11, 0.11))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "screenshot":
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            painter.drawLine(QPointF(0.38 * sx, 0.38 * sy), QPointF(0.38 * sx, 0.16 * sy))
            painter.drawLine(QPointF(0.38 * sx, 0.38 * sy), QPointF(0.16 * sx, 0.38 * sy))
        painter.drawEllipse(QRectF(-0.09, -0.09, 0.18, 0.18))
    elif kind == "info":
        painter.drawEllipse(QRectF(-0.42, -0.42, 0.84, 0.84))
        painter.drawLine(QPointF(0.0, -0.02), QPointF(0.0, 0.20))
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(-0.04, -0.22, 0.08, 0.08))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "moon":
        moon = QPainterPath()
        moon.addEllipse(QRectF(-0.36, -0.36, 0.72, 0.72))
        bite = QPainterPath()
        bite.addEllipse(QRectF(-0.12, -0.46, 0.66, 0.66))
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawPath(moon.subtracted(bite))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "shield":
        path([(0.0, -0.44), (0.36, -0.30), (0.34, 0.08), (0.0, 0.44), (-0.34, 0.08), (-0.36, -0.30)], close=True)
        path([(-0.14, 0.0), (-0.03, 0.12), (0.17, -0.12)])
    elif kind == "pulse":
        path([(-0.46, 0.04), (-0.24, 0.04), (-0.14, -0.30), (0.02, 0.32), (0.14, -0.06), (0.22, 0.04), (0.46, 0.04)])
    elif kind == "bolt":
        path([(0.10, -0.46), (-0.26, 0.06), (-0.02, 0.06), (-0.10, 0.46), (0.26, -0.10), (0.02, -0.10)],
             close=True, fill=True)
    elif kind == "cloud":
        cloud = QPainterPath()
        cloud.addEllipse(QRectF(-0.40, -0.04, 0.34, 0.34))
        cloud.addEllipse(QRectF(-0.20, -0.28, 0.46, 0.46))
        cloud.addEllipse(QRectF(0.08, -0.12, 0.34, 0.34))
        cloud.addRect(QRectF(-0.24, 0.04, 0.50, 0.26))
        painter.setBrush(colour)
        painter.setPen(Qt.NoPen)
        painter.drawPath(cloud.simplified())
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
    elif kind == "chevron":
        path([(-0.14, -0.28), (0.16, 0.0), (-0.14, 0.28)])
    elif kind == "refresh":
        painter.drawArc(QRectF(-0.34, -0.34, 0.68, 0.68), 40 * 16, 270 * 16)
        path([(0.30, -0.36), (0.32, -0.12), (0.08, -0.14)])
    elif kind == "shuffle":
        path([(-0.42, -0.20), (-0.10, -0.20), (0.18, 0.20), (0.40, 0.20)])
        path([(-0.42, 0.20), (-0.10, 0.20), (0.18, -0.20), (0.40, -0.20)])
        path([(0.26, 0.30), (0.40, 0.20), (0.26, 0.10)])
        path([(0.26, -0.10), (0.40, -0.20), (0.26, -0.30)])
    elif kind == "sensor":
        painter.drawEllipse(QRectF(-0.10, -0.10, 0.20, 0.20))
        painter.drawArc(QRectF(-0.28, -0.28, 0.56, 0.56), -50 * 16, 100 * 16)
        painter.drawArc(QRectF(-0.28, -0.28, 0.56, 0.56), 130 * 16, 100 * 16)
        painter.drawArc(QRectF(-0.44, -0.44, 0.88, 0.88), -50 * 16, 100 * 16)
        painter.drawArc(QRectF(-0.44, -0.44, 0.88, 0.88), 130 * 16, 100 * 16)
    elif kind == "cursor":
        path([(-0.26, -0.34), (-0.26, 0.30), (-0.08, 0.14), (0.04, 0.40), (0.14, 0.36), (0.02, 0.10), (0.26, 0.10)],
             close=True)
    elif kind == "text":
        painter.drawLine(QPointF(-0.34, -0.28), QPointF(0.34, -0.28))
        painter.drawLine(QPointF(0.0, -0.28), QPointF(0.0, 0.34))
        painter.drawLine(QPointF(-0.12, 0.34), QPointF(0.12, 0.34))
    elif kind == "bell":
        bell = QPainterPath()
        bell.moveTo(-0.30, 0.20)
        bell.cubicTo(-0.20, 0.10, -0.26, -0.06, -0.22, -0.16)
        bell.cubicTo(-0.16, -0.36, 0.16, -0.36, 0.22, -0.16)
        bell.cubicTo(0.26, -0.06, 0.20, 0.10, 0.30, 0.20)
        bell.closeSubpath()
        painter.drawPath(bell)
        painter.drawArc(QRectF(-0.09, 0.22, 0.18, 0.16), 180 * 16, 180 * 16)
    elif kind == "search":
        painter.drawEllipse(QRectF(-0.36, -0.36, 0.52, 0.52))
        painter.drawLine(QPointF(0.15, 0.15), QPointF(0.36, 0.36))
    elif kind == "clock":
        painter.drawEllipse(QRectF(-0.38, -0.38, 0.76, 0.76))
        path([(0.0, -0.20), (0.0, 0.0), (0.16, 0.10)])
    elif kind == "link":
        painter.drawLine(QPointF(-0.30, 0.30), QPointF(0.30, -0.30))
        path([(0.04, -0.32), (0.32, -0.32), (0.32, -0.04)])
    elif kind == "eye":
        eye = QPainterPath()
        eye.moveTo(-0.42, 0.0)
        eye.quadTo(0.0, -0.44, 0.42, 0.0)
        eye.quadTo(0.0, 0.44, -0.42, 0.0)
        painter.drawPath(eye)
        painter.drawEllipse(QRectF(-0.11, -0.11, 0.22, 0.22))
    elif kind == "globe":
        painter.drawEllipse(QRectF(-0.38, -0.38, 0.76, 0.76))
        painter.drawEllipse(QRectF(-0.16, -0.38, 0.32, 0.76))
        painter.drawLine(QPointF(-0.38, 0.0), QPointF(0.38, 0.0))
    elif kind == "mic_off":
        painter.drawRoundedRect(QRectF(-0.12, -0.38, 0.24, 0.46), 0.12, 0.12)
        painter.drawArc(QRectF(-0.26, -0.14, 0.52, 0.44), 200 * 16, 140 * 16)
        painter.drawLine(QPointF(0.0, 0.30), QPointF(0.0, 0.42))
        painter.drawLine(QPointF(-0.34, -0.40), QPointF(0.34, 0.40))
    painter.restore()
