"""
Motion: springs instead of fixed-time tweens.

A tween has to be told how long to take and cannot be interrupted gracefully.
A spring just chases its target, so hovering, opening and closing can be mashed
in any order and the notch always flows from where it currently is, with a
small, satisfying overshoot.
"""
from __future__ import annotations

import math


class Spring:
    """value chases target. stiffness = speed of the pull, damping = how fast it settles."""

    def __init__(self, value: float = 0.0, stiffness: float = 320.0, damping: float = 24.0,
                 precision: float = 0.02) -> None:
        self.value = float(value)
        self.target = float(value)
        self.velocity = 0.0
        self.stiffness = stiffness
        self.damping = damping
        self.precision = precision

    def snap(self, value: float | None = None) -> None:
        if value is not None:
            self.target = float(value)
        self.value = self.target
        self.velocity = 0.0

    @property
    def settled(self) -> bool:
        return abs(self.value - self.target) < self.precision and abs(self.velocity) < self.precision * 4

    def step(self, dt: float) -> bool:
        """Advance by dt seconds. Returns True while still moving."""
        if self.settled:
            self.value = self.target
            self.velocity = 0.0
            return False
        dt = min(dt, 0.05)
        steps = max(1, int(math.ceil(dt / 0.008)))          # small sub-steps keep stiff springs stable
        h = dt / steps
        for _ in range(steps):
            force = -self.stiffness * (self.value - self.target) - self.damping * self.velocity
            self.velocity += force * h
            self.value += self.velocity * h
        return True


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 3


def smooth(current: float, target: float, dt: float, speed: float = 10.0) -> float:
    """Exponential smoothing: frame-rate independent 'move a fraction of the way'."""
    return current + (target - current) * (1.0 - math.exp(-speed * dt))
