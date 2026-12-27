"""The view compiler.

A skill describes its notch UI as JSON (``view.json``). This module turns that
description into the drawing operations the C++ renderer understands:

    layout tree  ->  measured boxes  ->  canvas operations + hit regions

Supported nodes
---------------
column, row     flex container: gap, padding, align (start|center|end|stretch)
card            rounded container: fill, radius, padding, gap, children
badge           compact label with fill, color, radius
text            value, size, color, weight, align, grow, lines
icon            name, size, color
button          id, icon or label, size, radius, fill, color, grow
progress        value (0..1), height, color, track
meter           label, value (0..100), suffix, color
slider          id, value (0..1), height, track, color, thumb
input           id, value, placeholder, size, height - a real text field
divider         color, thickness
spacer          size (along the parent axis)
swatch          id, color, size, selected
repeat          repeat: "<data key>", item: <template node>, gap

Values are strings with bindings: "{{title}}", "{{item.name}}". A missing
binding renders as an empty string, never as an error.
"""
from __future__ import annotations

import math
import re

from .canvas import Canvas, fade, icon as draw_icon

BINDING = re.compile(r"\{\{\s*([a-zA-Z0-9_.\[\]]+)\s*\}\}")


def resolve(data, path: str, default=""):
    """Walk a dotted path through dicts and lists."""
    node = data
    for part in path.split("."):
        if not part:
            continue
        if isinstance(node, dict):
            node = node.get(part, default)
        elif isinstance(node, (list, tuple)):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return default
        else:
            return default
        if node is None:
            return default
    return node


def value_of(spec, data, default=""):
    """A literal, a number, or a '{{binding}}' string."""
    if isinstance(spec, str):
        whole = BINDING.fullmatch(spec.strip())
        if whole:
            return resolve(data, whole.group(1), default)
        return BINDING.sub(lambda m: str(resolve(data, m.group(1), "")), spec)
    return default if spec is None else spec


def _num(value, fallback=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


class Box:
    __slots__ = ("x", "y", "w", "h")

    def __init__(self, x=0.0, y=0.0, w=0.0, h=0.0):
        self.x, self.y, self.w, self.h = x, y, w, h

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    def inset(self, amount):
        return Box(self.x + amount, self.y + amount, max(0.0, self.w - amount * 2),
                   max(0.0, self.h - amount * 2))


class Placed:
    __slots__ = ("node", "box", "data", "children", "delay")

    def __init__(self, node, box, data, children=None, delay=0.0):
        self.node = node
        self.box = box
        self.data = data
        self.children = children or []
        self.delay = delay


def measure(node, width: float, data) -> float:
    """Height a node wants when it is `width` wide."""
    if not isinstance(node, dict):
        return 0.0
    kind = node.get("type", "text")
    if kind == "text":
        size = _num(value_of(node.get("size", 13), data, 13), 13)
        spec = node.get("lines", 1)
        if str(value_of(spec, data, spec)) == "auto":
            # A paragraph that wraps: as tall as its own text needs, so short
            # messages stay tight and long ones are not cut off.
            text = str(value_of(node.get("value", node.get("text", "")), data, ""))
            from .canvas import text_width
            need = text_width(text, size)
            lines = max(1, int(math.ceil(need / max(1.0, width - 2))))
        else:
            lines = max(1, int(_num(value_of(spec, data, 1), 1)))
        return size * 1.45 * lines + _num(node.get("pad_y", 0))
    if kind == "badge":
        size = _num(value_of(node.get("size", 9), data, 9), 9)
        return max(_num(node.get("height", 18), 18), size * 1.45 + 4)
    if kind == "card":
        padding = _num(node.get("padding", 8))
        gap = _num(node.get("gap", 6))
        children = [c for c in (node.get("children") or []) if isinstance(c, dict)]
        inner = width - padding * 2
        total = padding * 2
        for index, child in enumerate(children):
            total += measure(child, inner, data)
            if index:
                total += gap
        return total
    if kind in ("icon", "image"):
        return _num(value_of(node.get("size", 18), data, 18), 18)
    if kind == "button":
        return _num(value_of(node.get("size", 34), data, 34), 34)
    if kind == "progress":
        return _num(node.get("height", 4), 4)
    if kind == "meter":
        return _num(node.get("height", 64), 64)
    if kind == "slider":
        return _num(node.get("height", 6), 6)
    if kind == "input":
        return _num(node.get("height", 30), 30)
    if kind == "divider":
        return _num(node.get("thickness", 1), 1)
    if kind == "spacer":
        return _num(value_of(node.get("size", 0), data, 0), 0)
    if kind == "swatch":
        return _num(value_of(node.get("size", 28), data, 28), 28)
    if kind in ("column", "row"):
        padding = _num(node.get("padding", 0))
        gap = _num(node.get("gap", 0))
        repeat_key = node.get("repeat")
        if repeat_key:
            items = resolve(data, repeat_key, []) or []
            template = node.get("item") or {}
            inner = width - padding * 2
            heights = []
            for index, item in enumerate(items):
                scope = dict(data) if isinstance(data, dict) else {"data": data}
                scope["item"] = item
                scope["index"] = index
                heights.append(measure(template, inner, scope))
            if kind in ("column", "card"):
                return padding * 2 + sum(heights) + gap * max(0, len(items) - 1)
            return padding * 2 + (max(heights) if heights else 0.0)
        children = [c for c in (node.get("children") or []) if isinstance(c, dict)]
        if kind in ("column", "card"):
            inner = width - padding * 2
            total = padding * 2
            for index, child in enumerate(children):
                total += measure(child, inner, data)
                if index:
                    total += gap
            return total
        inner = width - padding * 2
        tallest = 0.0
        for child in children:
            tallest = max(tallest, measure(child, inner, data))
        return padding * 2 + tallest
    return 0.0


def layout(node, box: Box, data) -> Placed:
    if not isinstance(node, dict):
        return Placed({"type": "spacer"}, box, data)
    kind = node.get("type", "text")
    if kind not in ("column", "row", "card"):
        return Placed(node, box, data)

    padding = _num(node.get("padding", 0))
    gap = _num(node.get("gap", 0))
    inner = box.inset(padding)
    placed = Placed(node, box, data)

    repeat_key = node.get("repeat")
    if repeat_key:
        items = resolve(data, repeat_key, []) or []
        template = node.get("item") or {}
        built = []
        for index, item in enumerate(items):
            scope = dict(data) if isinstance(data, dict) else {"data": data}
            scope["item"] = item
            scope["index"] = index
            built.append((template, scope))
    else:
        built = [(child, data) for child in (node.get("children") or []) if isinstance(child, dict)]

    if not built:
        return placed

    if kind in ("column", "card"):
        heights = [measure(child, inner.w, scope) for child, scope in built]
        grows = [_num(value_of(child.get("grow", 0), scope, 0), 0) for child, scope in built]
        grow_total = sum(grows)
        fixed = sum(heights) + gap * (len(built) - 1)
        spare = max(0.0, inner.h - fixed)
        y = inner.y
        for index, ((child, scope), height, grow) in enumerate(zip(built, heights, grows)):
            extra = spare * grow / grow_total if grow_total else 0.0
            placed_child = layout(child, Box(inner.x, y, inner.w, height + extra), scope)
            placed_child.delay = _num(child.get("delay", min(0.55, index * 0.09)), 0.0)
            placed.children.append(placed_child)
            y += height + extra + gap
    else:
        grows = [_num(value_of(child.get("grow", 0), scope, 0), 0) for child, scope in built]
        grow_total = sum(grows)
        natural = []
        for (child, scope), grow in zip(built, grows):
            if grow:
                natural.append(0.0)
                continue
            child_kind = child.get("type", "text")
            if child_kind in ("icon", "image", "swatch"):
                natural.append(_num(value_of(child.get("size", 18), scope, 18), 18))
            elif child_kind == "badge":
                explicit = _num(value_of(child.get("width", 72), scope, 72), 72)
                natural.append(explicit)
            elif child_kind == "button":
                explicit = _num(value_of(child.get("width", 0), scope, 0), 0)
                natural.append(explicit if explicit else
                               _num(value_of(child.get("size", 34), scope, 34), 34))
            elif child_kind == "text":
                width = _num(value_of(child.get("width", 0), scope, 0), 0)
                natural.append(min(inner.w, width) if width else inner.w * 0.45)
            else:
                natural.append(inner.w * 0.45)
        fixed = sum(natural) + gap * (len(built) - 1)
        spare = max(0.0, inner.w - fixed)
        x = inner.x
        for index, ((child, scope), grow, base) in enumerate(zip(built, grows, natural)):
            width = base + (spare * grow / grow_total if grow_total else 0.0)
            top, height = inner.y, inner.h
            if child.get("type") in ("button", "badge", "input"):
                # A control keeps its own height: stretching it to the row turned
                # round stepper buttons into tall capsules.
                own = measure(child, width, scope)
                height = min(inner.h, own) if inner.h > 0 else own
                top = inner.y + max(0.0, inner.h - height) / 2.0
            placed_child = layout(child, Box(x, top, width, height), scope)
            placed_child.delay = _num(child.get("delay", min(0.4, index * 0.05)), 0.0)
            placed.children.append(placed_child)
            x += width + gap
    return placed


def draw(placed: Placed, canvas: Canvas, theme, opacity: float = 1.0, prefix: str = "",
         progress: float = 1.0, notch=None) -> None:
    node, box, data = placed.node, placed.box, placed.data
    kind = node.get("type", "text")

    # Stagger: each group arrives a little after the one above it, fading in and
    # lifting into place instead of popping in at full size.
    span = max(0.001, 1.0 - placed.delay)
    reveal = (progress - placed.delay) / span
    reveal = 0.0 if reveal < 0 else 1.0 if reveal > 1 else reveal
    box = Box(box.x, box.y + (1.0 - reveal) * 10.0, box.w, box.h)
    alpha = opacity * reveal * _num(value_of(node.get("alpha", 1), data, 1), 1)
    if alpha <= 0.001:
        return

    def colour(token_spec, fallback="text"):
        raw = value_of(token_spec, data, "")
        if isinstance(raw, str) and raw.startswith("#"):
            return fade(raw, alpha)
        return fade(theme.color(str(raw or fallback), fallback), alpha)

    if kind in ("column", "row"):
        for child in placed.children:
            draw(child, canvas, theme, opacity, prefix, progress, notch)
        return
    if kind == "card":
        radius = _num(value_of(node.get("radius", 10), data, 10), 10)
        canvas.rrect(box.x, box.y, box.w, box.h, radius, colour(node.get("fill", "card"), "card"))
        border = node.get("border")
        if border:
            canvas.srect(box.x + 0.5, box.y + 0.5, box.w - 1, box.h - 1,
                         radius, colour(border, "line"), _num(node.get("border_width", 1), 1))
        for child in placed.children:
            draw(child, canvas, theme, opacity, prefix, progress, notch)
        return
    if kind == "badge":
        radius = _num(value_of(node.get("radius", 9), data, 9), 9)
        canvas.rrect(box.x, box.y, box.w, box.h, radius, colour(node.get("fill", "card_alt"), "card_alt"))
        canvas.text(str(value_of(node.get("value", node.get("text", "")), data, "")),
                    box.x, box.y, box.w, box.h,
                    _num(value_of(node.get("size", 9), data, 9), 9),
                    colour(node.get("color", "muted"), "muted"),
                    str(value_of(node.get("align", "center"), data, "center")),
                    str(value_of(node.get("weight", ""), data, "")) == "bold")

    if kind == "text":
        size = _num(value_of(node.get("size", 13), data, 13), 13)
        text = value_of(node.get("value", node.get("text", "")), data, "")
        weight = str(value_of(node.get("weight", ""), data, ""))
        canvas.text(text, box.x, box.y, box.w, box.h, size, colour(node.get("color", "text")),
                    str(value_of(node.get("align", "left"), data, "left")), weight == "bold",
                    bool(value_of(node.get("wrap", False), data, False)))
    elif kind in ("icon", "image"):
        size = _num(value_of(node.get("size", 18), data, 18), 18)
        name = str(value_of(node.get("name", "circle"), data, "circle"))
        draw_icon(canvas, name, box.x + box.w / 2, box.y + box.h / 2, size,
                  colour(node.get("color", "muted")))
    elif kind == "button":
        ident = str(value_of(node.get("id", ""), data, ""))
        radius = _num(node.get("radius", 10), 10)
        fill_spec = value_of(node.get("fill", ""), data, "")
        if fill_spec:
            canvas.rrect(box.x, box.y, box.w, box.h, radius, colour(fill_spec, "card"))
        icon_name = str(value_of(node.get("icon", ""), data, ""))
        label = str(value_of(node.get("label", ""), data, ""))
        tint = colour(node.get("color", "text"))
        if str(fill_spec) == "accent" and str(value_of(node.get("color", ""), data, "")) in ("", "bg"):
            tint = colour("on_accent")
        if icon_name:
            draw_icon(canvas, icon_name, box.x + box.w / 2, box.y + box.h / 2,
                      min(box.w, box.h) * 0.56, tint)
        elif label:
            # A button can hold a left-aligned line, which is what a list row
            # wants; centred is still the default.
            pad = _num(value_of(node.get("pad", 0), data, 0), 0)
            canvas.text(label, box.x + pad, box.y, box.w - pad * 2, box.h,
                        _num(node.get("size_text", 12), 12), tint,
                        str(value_of(node.get("align", "center"), data, "center")),
                        str(value_of(node.get("weight", ""), data, "")) == "bold")
        if ident:
            canvas.hit(prefix + ident, box.x, box.y, box.w, box.h)
    elif kind == "progress":
        value = _num(value_of(node.get("value", 0), data, 0), 0.0)
        value = 0.0 if value < 0 else 1.0 if value > 1 else value
        radius = _num(node.get("height", 4), 4) / 2
        canvas.rrect(box.x, box.y, box.w, box.h, radius, colour(node.get("track", "line")))
        if value > 0:
            canvas.rrect(box.x, box.y, max(2.0, box.w * value), box.h, radius,
                         colour(node.get("color", "accent")))
    elif kind == "meter":
        value = value_of(node.get("value"), data, None)
        label = str(value_of(node.get("label", ""), data, ""))
        suffix = str(value_of(node.get("suffix", "%"), data, "%"))
        known = isinstance(value, (int, float))
        canvas.rrect(box.x, box.y, box.w, box.h, 14, colour(node.get("fill", "card")))
        canvas.text(label, box.x + 12, box.y + 8, box.w - 24, 14, 10.5, colour("muted", "muted"))
        shown = f"{int(round(value))}{suffix}" if known else "--"
        if known and notch is not None:
            value = notch.glide(prefix + label, float(value))
        canvas.text(shown, box.x + 12, box.y + 22, box.w - 24, 22, 19, colour("text"), "left", True)
        bar_y = box.bottom - 12
        canvas.rrect(box.x + 12, bar_y, box.w - 24, 4, 2, colour("line"))
        if known and value > 0:
            width = (box.w - 24) * min(100.0, float(value)) / 100.0
            canvas.rrect(box.x + 12, bar_y, max(2.0, width), 4, 2, colour("accent"))
    elif kind == "slider":
        value = _clamp(_num(value_of(node.get("value", 0), data, 0), 0.0))
        track = max(2.0, box.h)
        cy = box.y + box.h / 2
        radius = min(track / 2, _num(node.get("radius", track / 2), track / 2))
        canvas.rrect(box.x, cy - track / 2, box.w, track, radius,
                     colour(node.get("track", "line")))
        if value > 0:
            canvas.rrect(box.x, cy - track / 2, max(radius * 2, box.w * value), track,
                         radius, colour(node.get("color", "accent")))
        thumb = _num(value_of(node.get("thumb", 6), data, 6), 6)
        thumb_x = box.x + max(thumb / 2, min(box.w - thumb / 2, box.w * value))
        canvas.circle(thumb_x, cy, thumb / 2, colour(node.get("thumb_color", "text")))
        ident = str(value_of(node.get("id", ""), data, ""))
        if ident:
            canvas.hit(prefix + ident, box.x, box.y - 8, box.w, box.h + 16)
    elif kind == "input":
        ident = "input:" + prefix + str(node.get("id") or "field")
        placeholder = str(value_of(node.get("placeholder", ""), data, "") or "")
        size = _num(value_of(node.get("size", 12), data, 12), 12)
        bound = str(value_of(node.get("value", ""), data, "") or "")
        if notch is not None:
            if ident not in notch.field_values and bound:
                notch.field_values[ident] = bound
            notch.input_widget(canvas, box, ident, placeholder, size)
        else:
            canvas.rrect(box.x, box.y, box.w, box.h, min(9.0, box.h / 2),
                         fade(theme.color("card_alt"), alpha))
            canvas.text(bound or placeholder, box.x + 9, box.y, box.w - 18, box.h, size,
                        fade(theme.color("text" if bound else "muted"), alpha))
    elif kind == "divider":
        canvas.rect(box.x, box.y, box.w, max(1.0, box.h), colour(node.get("color", "line")))
    elif kind == "swatch":
        ident = str(value_of(node.get("id", ""), data, ""))
        selected = bool(value_of(node.get("selected", False), data, False))
        radius = box.w / 2
        canvas.circle(box.x + box.w / 2, box.y + box.h / 2, radius,
                      colour(node.get("color", "accent")))
        if selected:
            canvas.ring(box.x + box.w / 2, box.y + box.h / 2, radius + 3, colour("text"), 2)
        if ident:
            canvas.hit(prefix + ident, box.x, box.y, box.w, box.h)


def render(view: dict, data: dict, theme, box: Box, canvas: Canvas, opacity: float = 1.0,
           prefix: str = "", progress: float = 1.0, notch=None) -> None:
    """Compile and draw one view into the canvas."""
    if not isinstance(view, dict):
        return
    placed = layout(view, box, data or {})
    draw(placed, canvas, theme, opacity, prefix, progress, notch)
