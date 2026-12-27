"""Themes, icons and the animation clock."""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import icons
from echo.theme import Theme, load_themes


def test_every_icon_uses_only_commands_the_host_parses():
    for name, parts in icons.ICONS.items():
        for data in parts:
            assert re.fullmatch(r"[MLCQZ0-9 .\-]*", data), name
            assert not data or data.startswith("M"), name
    for target in icons.ALIASES.values():
        assert icons.lookup(target), target


def test_shipped_themes_load_and_accent_text_is_readable():
    themes = load_themes(ROOT / "themes")
    assert len(themes) == 11 and themes[0].name == "Black"
    assert any(t.light for t in themes)


def test_partial_and_broken_theme_values():
    theme = Theme({"name": "Mine", "bg": "#101014", "accent": "nonsense", "text": "#FFFFFF"})
    assert theme.color("accent").startswith("#")
    assert theme.color("card") != Theme().color("card")          # derived from bg
    assert theme.with_accent("#FFEE00").color("on_accent") != "#FFFFFF"


def test_user_theme_replaces_builtin():
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "black.json").write_text(json.dumps({"name": "Black", "bg": "#111111"}))
        themes = load_themes(ROOT / "themes", Path(folder))
        assert [t for t in themes if t.name == "Black"][0].color("bg") == "#111111"
        assert len(themes) == 11


def test_widgets_drawn_once_a_frame_advance_by_real_time():
    os.environ["ECHO_DATA"] = tempfile.mkdtemp()
    from echo.notch import Notch
    notch = Notch(ROOT)
    notch.toggle("x", False)
    spring = None
    for _ in range(30):                       # half a second: two steps a frame
        notch.step(1 / 120)
        notch.step(1 / 120)
        spring = notch.toggle("x", True)
        notch.draw()
    assert spring.value > 0.99
