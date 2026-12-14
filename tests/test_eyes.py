"""Eyes: mimic, idle sleep, touch and welcome, driven with fake time and a fake face."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from pathlib import Path

from ui.eyes import Eyes
from ui.theme import Themes

_app = QApplication.instance() or QApplication([])


ROOT = Path(__file__).resolve().parents[1]
_themes = Themes(ROOT)
_themes.load()
THEME = next(iter(_themes.items.values()))


def paint(eyes):
    image = QImage(200, 60, QImage.Format_ARGB32)
    painter = QPainter(image)
    try:
        eyes.paint(painter, 100, 30, 1.0, THEME)
    finally:
        painter.end()


def run(eyes, seconds, step=0.05):
    for _ in range(int(seconds / step)):
        eyes.tick(step)


def test_paint_before_tick():
    paint(Eyes({}))


def test_mimic_smile_and_wink():
    e = Eyes({})
    e.set_mimic({"blink_l": 1.0, "blink_r": 0.0, "smile": 0.9, "frown": 0, "roll": 0.2, "yaw": 0.3, "jaw": 0.1})
    for _ in range(30):
        e.set_mimic({"blink_l": 1.0, "blink_r": 0.0, "smile": 0.9, "frown": 0, "roll": 0.2, "yaw": 0.3, "jaw": 0.1})
        e.tick(0.05)
    assert e._mimic_style == "happy" and e._m["bl"] > 0.8 and e._m["br"] < 0.1
    paint(e)
    assert "بقلّدك" in e.status_text
    run(e, 1.0)                       # the face disappears: let go
    assert e.mimic is None and e._mimic_style == "neutral"


def test_frown():
    e = Eyes({})
    for _ in range(30):
        e.set_mimic({"frown": 0.9})
        e.tick(0.05)
    assert e._mimic_style == "angry"


def test_leave_makes_it_sleep_then_touch_wakes():
    e = Eyes({"sleep_after_leave_s": 12})
    run(e, 5)
    assert not e.is_asleep
    run(e, 9)
    assert e.is_asleep and e.drowsiness > 0.9
    paint(e)
    e.touch()
    run(e, 1)
    assert not e.is_asleep


def test_alone_roams_and_sleeps_by_itself():
    e = Eyes({"sleep_after_leave_s": 0})
    e.roam_range = 80
    e.set_alone(10.0)
    run(e, 120)
    seen_asleep = False
    for _ in range(2000):
        e.set_alone(200.0)
        e.tick(0.1)
        seen_asleep |= e.is_asleep
    assert seen_asleep
    e.set_alone(None)
    e.welcome()
    run(e, 0.3)
    assert not e.is_asleep


def test_welcome_blinks_twice_and_ends():
    e = Eyes({})
    e.welcome()
    peaks, prev = 0, 0.0
    for _ in range(60):
        e.tick(0.05)
        paint(e)
        if e._blink > 0.8 > prev:
            peaks += 1
        prev = e._blink
    assert peaks >= 2 and e._welcome_left <= 0
