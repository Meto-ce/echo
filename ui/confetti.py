"""A small silent celebration: confetti that bursts inside the notch and falls out of sight."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter

PALETTE = ("#FF6FA5", "#FFC857", "#6EE7B7", "#7DB8FF", "#C79BFF", "#FF8A5B")


@dataclass
class Piece:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    spin: float
    angle: float
    life: float
    colour: str


class Confetti:
    GRAVITY = 520.0
    DRAG = 1.6

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()
        self.pieces: list[Piece] = []

    @property
    def alive(self) -> bool:
        return bool(self.pieces)

    def burst(self, x: float, y: float, count: int = 34, power: float = 1.0) -> None:
        for _ in range(count):
            angle = self.rng.uniform(-math.pi, 0)                 # upwards fan
            speed = self.rng.uniform(120, 340) * power
            self.pieces.append(Piece(
                x, y, math.cos(angle) * speed, math.sin(angle) * speed,
                self.rng.uniform(2.4, 5.0), self.rng.uniform(-9, 9), self.rng.uniform(0, math.tau),
                self.rng.uniform(0.9, 1.7), self.rng.choice(PALETTE)))

    def step(self, dt: float, floor: float) -> None:
        """Move every piece; pieces past `floor` or out of life are removed."""
        keep = []
        for p in self.pieces:
            p.life -= dt
            p.vy += self.GRAVITY * dt
            drag = max(0.0, 1.0 - self.DRAG * dt)
            p.vx *= drag
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.angle += p.spin * dt
            if p.life > 0 and p.y < floor + 20:
                keep.append(p)
        self.pieces = keep

    def paint(self, painter: QPainter) -> None:
        painter.save()
        painter.setPen(0)
        for p in self.pieces:
            colour = QColor(p.colour)
            colour.setAlphaF(max(0.0, min(1.0, p.life * 1.6)))
            painter.setBrush(colour)
            painter.save()
            painter.translate(p.x, p.y)
            painter.rotate(math.degrees(p.angle))
            painter.drawRect(QRectF(-p.size, -p.size * 0.5, p.size * 2, p.size))
            painter.restore()
        painter.restore()
