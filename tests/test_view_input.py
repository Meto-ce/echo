"""The view.json `input` node: a skill declares a field, the notch owns it."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from echo import view  # noqa: E402


class Canvas:
    def __init__(self):
        self.texts = []
        self.hits = []

    def __getattr__(self, name):
        # Any drawing primitive the view uses: record nothing, draw nothing.
        return lambda *args, **kwargs: self

    def text(self, *args, **kwargs):
        self.texts.append(args)

    def rrect(self, *args, **kwargs):
        pass

    def rect(self, *args, **kwargs):
        pass

    def circle(self, *args, **kwargs):
        pass

    def hit(self, ident, *args):
        self.hits.append(ident)


class Theme:
    def color(self, name, fallback="text"):
        return "#FFFFFF"


class Notch:
    def __init__(self):
        self.field_values = {}
        self.calls = []

    def input_widget(self, canvas, box, ident, placeholder="", size=12.0, on_submit=None):
        self.calls.append((ident, placeholder))
        return self.field_values.get(ident, "")


NODE = {
    "type": "column",
    "padding": 10,
    "children": [
        {"type": "text", "value": "{{title}}"},
        {"type": "row", "gap": 6, "children": [
            {"type": "input", "id": "say", "grow": 1, "placeholder": "Type here"},
            {"type": "button", "id": "send", "label": "Send"},
        ]},
    ],
}


def test_input_node_draws_a_field_and_keeps_its_text():
    notch = Notch()
    notch.field_values["input:test.say"] = "hello"
    canvas = Canvas()
    placed = view.layout(NODE, view.Box(0, 0, 300, 80), {"title": "Chat"})
    view.draw(placed, canvas, Theme(), 1.0, "test.", 1.0, notch)

    assert [call[0] for call in notch.calls] == ["input:test.say"]
    assert notch.calls[0][1] == "Type here"
    assert "test.send" in canvas.hits


def test_input_takes_the_spare_width_in_a_row():
    placed = view.layout(NODE, view.Box(0, 0, 300, 80), {"title": "Chat"})
    row = placed.children[1]
    field = row.children[0]
    button = row.children[1]
    assert field.box.w > button.box.w
    assert field.box.w > 150


def test_input_value_binding_seeds_the_field():
    notch = Notch()
    node = {"type": "input", "id": "name", "value": "{{saved}}"}
    placed = view.layout(node, view.Box(0, 0, 200, 30), {"saved": "Omar"})
    view.draw(placed, Canvas(), Theme(), 1.0, "note.", 1.0, notch)
    assert notch.field_values["input:note.name"] == "Omar"


def test_card_and_badge_nodes_draw_as_ui_containers():
    node = {
        "type": "card",
        "padding": 8,
        "gap": 4,
        "fill": "card_alt",
        "children": [
            {"type": "badge", "value": "Ready", "width": 72, "height": 18},
            {"type": "text", "value": "Hello", "size": 11},
        ],
    }
    canvas = Canvas()
    placed = view.layout(node, view.Box(10, 20, 200, 80), {})
    view.draw(placed, canvas, Theme(), 1.0, "chat.", 1.0, None)

    assert placed.children


def test_chat_view_repeat_renders_each_message():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    view_spec = json.loads((root / "skills" / "chat" / "view.json").read_text(encoding="utf-8"))
    data = {
        "status": "Ready",
        "empty": "",
        "messages": [
            {"who": "You", "accent": "muted", "text": "hello"},
            {"who": "Echo", "accent": "accent", "text": "hi there"},
        ],
    }
    canvas = Canvas()
    placed = view.layout(view_spec, view.Box(10, 20, 528, 220), data)
    view.draw(placed, canvas, Theme(), 1.0, "chat.", 1.0, None)

    text = [args[0] for args in canvas.texts]
    assert "You" in text
    assert "hello" in text
    assert "Echo" in text
    assert "hi there" in text
