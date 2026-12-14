"""
Two ways for the notch to sit on the screen.

attached  flat along the top edge, round along the bottom: a notch.
floating  rounded on every corner, lifted off the edge: a dynamic island.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath

ATTACHED = "attached"
FLOATING = "floating"
MODES = (ATTACHED, FLOATING)
FLOAT_GAP = 10          # how far a floating island sits below the screen edge


def attached_path(width: int, height: int, radius: int) -> QPainterPath:
    """Flat top, round bottom."""
    r = max(2.0, min(float(radius), height / 2.0))
    w, h = float(width), float(height)
    path = QPainterPath()
    path.moveTo(0.0, 0.0)
    path.lineTo(w, 0.0)
    path.lineTo(w, h - r)
    path.arcTo(QRectF(w - 2 * r, h - 2 * r, 2 * r, 2 * r), 0.0, -90.0)
    path.lineTo(r, h)
    path.arcTo(QRectF(0.0, h - 2 * r, 2 * r, 2 * r), 270.0, -90.0)
    path.lineTo(0.0, 0.0)
    path.closeSubpath()
    return path


def floating_path(width: int, height: int, radius: int) -> QPainterPath:
    """Round on all four corners."""
    r = max(2.0, min(float(radius), min(width, height) / 2.0))
    path = QPainterPath()
    path.addRoundedRect(QRectF(0.0, 0.0, float(width), float(height)), r, r)
    return path


def island_path(width: int, height: int, radius: int, mode: str = ATTACHED) -> QPainterPath:
    if mode == FLOATING:
        return floating_path(width, height, radius)
    return attached_path(width, height, radius)


def top_offset(mode: str) -> int:
    """Where the window's top edge sits relative to the screen top."""
    return FLOAT_GAP if mode == FLOATING else 0
