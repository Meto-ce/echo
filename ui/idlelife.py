"""
What the eyes do when nobody is there.

    0 - 6 s       nothing special
    6 - 40 s      explore: wander across the notch, glance around
    40 - 70 s     drowsy: slower and slower, a yawn now and then, lids sinking
    70 s on       asleep, but every half minute or so it wakes by itself for a few seconds,
                  looks around, and drifts off again

`alone_for` is the number of seconds nobody has been seen (camera) or touched the notch;
None means "someone is here", which resets everything. Pure logic, no Qt, so it is tested.
"""
from __future__ import annotations

import math
import random

EXPLORE_FROM = 6.0
DROWSY_FROM = 40.0
ASLEEP_FROM = 70.0
STRETCH_LENGTH = 6.5


def _ease(current: float, target: float, dt: float, speed: float) -> float:
    return current + (target - current) * (1.0 - math.exp(-speed * dt))


class IdleLife:
    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()
        self.phase = "none"            # none | explore | drowsy | asleep | stretch
        self.roam = 0.0                # -1..1 across the pill
        self.gaze = (0.0, 0.0)
        self.drowsy = 0.0              # 0..1 lids sinking
        self.yawn = 0.0                # 0..1 pulse
        self.asleep = False
        self._roam_to, self._gaze_to = 0.0, (0.0, 0.0)
        self._next_move = 0.0
        self._next_yawn = 0.0
        self._yawn_left = 0.0
        self._nap_in = 0.0
        self._stretch_left = 0.0

    def reset(self) -> None:
        self.phase, self.asleep = "none", False
        self._stretch_left = 0.0

    def update(self, dt: float, alone_for: float | None) -> "IdleLife":
        if alone_for is None or alone_for < EXPLORE_FROM:
            self.reset()
            self.drowsy = _ease(self.drowsy, 0.0, dt, 4.0)
            self.roam = _ease(self.roam, 0.0, dt, 3.0)
            self.gaze = (_ease(self.gaze[0], 0.0, dt, 4.0), _ease(self.gaze[1], 0.0, dt, 4.0))
            self.yawn = max(0.0, self.yawn - dt * 2)
            return self

        if alone_for >= ASLEEP_FROM:
            if self.phase not in ("asleep", "stretch"):
                self.phase, self.asleep = "asleep", True
                self._nap_in = self.rng.uniform(28.0, 70.0)
            if self.phase == "asleep":
                self._nap_in -= dt
                if self._nap_in <= 0:                                    # wakes by itself
                    self.phase, self.asleep = "stretch", False
                    self._stretch_left = STRETCH_LENGTH
                    self._yawn_left, self._next_move = 1.2, 0.8
            else:
                self._stretch_left -= dt
                self._wander(dt, slow=True)
                if self._stretch_left <= 0:
                    self.phase, self.asleep = "asleep", True
                    self._nap_in = self.rng.uniform(28.0, 70.0)
            target_drowsy = 1.0 if self.phase == "asleep" else 0.55
        elif alone_for >= DROWSY_FROM:
            self.phase, self.asleep = "drowsy", False
            span = ASLEEP_FROM - DROWSY_FROM
            target_drowsy = (alone_for - DROWSY_FROM) / span
            self._wander(dt, slow=True)
        else:
            self.phase, self.asleep = "explore", False
            target_drowsy = 0.0
            self._wander(dt, slow=False)

        self.drowsy = _ease(self.drowsy, target_drowsy, dt, 2.5)
        self.roam = _ease(self.roam, self._roam_to if self.phase != "asleep" else 0.0, dt, 2.2)
        self.gaze = (_ease(self.gaze[0], self._gaze_to[0], dt, 4.0), _ease(self.gaze[1], self._gaze_to[1], dt, 4.0))
        if self._yawn_left > 0:
            self._yawn_left -= dt
            self.yawn = math.sin(math.pi * max(0.0, min(1.0, 1.0 - self._yawn_left / 1.2)))
        else:
            self.yawn = max(0.0, self.yawn - dt * 3)
        return self

    def _wander(self, dt: float, slow: bool) -> None:
        self._next_move -= dt
        if self._next_move <= 0:
            lo, hi = (2.5, 5.0) if slow else (1.0, 2.6)
            self._next_move = self.rng.uniform(lo, hi)
            far = self.rng.choice((-1, 1)) * self.rng.uniform(0.4, 1.0)
            self._roam_to = far * (0.5 if slow else 1.0)
            self._gaze_to = (far, self.rng.uniform(-0.5, 0.4))
        if self.phase == "drowsy":
            self._next_yawn -= dt
            if self._next_yawn <= 0:
                self._next_yawn = self.rng.uniform(7.0, 14.0)
                self._yawn_left = 1.2
