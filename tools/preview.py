"""Render a frame JSON to a PNG, so a layout can be checked without Windows.

    python python/main.py --frame frame.json
    python tools/preview.py frame.json out.png

A development aid: close enough to the Direct2D output to catch layout
mistakes, not meant to match it pixel for pixel.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

SCALE = 2
FONT_REGULAR = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)
FONT_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
)


def colour(value):
    text = value.lstrip("#")
    if len(text) == 6:
        text += "ff"
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4, 6))


def font_for(size, bold):
    for path in (FONT_BOLD if bold else FONT_REGULAR):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, int(round(size * SCALE)))
            except OSError:
                continue
    return ImageFont.load_default()


def rounded(draw, box, radius, fill=None, outline=None, width=1):
    x0, y0, x1, y1 = [v * SCALE for v in box]
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return
    radius = max(0, min(radius * SCALE, (x1 - x0) / 2, (y1 - y0) / 2))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=outline,
                           width=max(1, int(width * SCALE)))


def notch_shape(draw, box, radius, ear, fill):
    x, y, w, h = box
    left, right, bottom = x, x + w, y + h
    steps = 14
    points = [(left - ear, y), (left, y + ear), (left, bottom - radius)]
    for i in range(steps + 1):
        angle = math.pi - (math.pi / 2) * (i / steps)
        points.append((left + radius + radius * math.cos(angle),
                       bottom - radius + radius * math.sin(angle)))
    for i in range(steps + 1):
        angle = (math.pi / 2) - (math.pi / 2) * (i / steps)
        points.append((right - radius + radius * math.cos(angle),
                       bottom - radius + radius * math.sin(angle)))
    points += [(right, bottom - radius), (right, y + ear), (right + ear, y)]
    draw.polygon([(px * SCALE, py * SCALE) for px, py in points], fill=fill)


def _flatten(data):
    """Absolute M/L/C/Q/Z path data as polylines."""
    figures, current, at = [], [], (0.0, 0.0)
    for command, body in re.findall(r"([MLCQZ])([^MLCQZ]*)", data):
        v = [float(n) for n in body.replace(",", " ").split()]
        if command == "M":
            current = [(v[0], v[1])]
            figures.append(current)
        elif command == "L":
            current.append((v[0], v[1]))
        elif command == "Z":
            current.append(current[0])
        else:
            pts = [at] + list(zip(v[0::2], v[1::2]))
            for i in range(1, 9):
                level = pts
                while len(level) > 1:
                    level = [(a[0] + (b[0] - a[0]) * i / 8, a[1] + (b[1] - a[1]) * i / 8)
                             for a, b in zip(level, level[1:])]
                current.append(level[0])
        at = current[-1]
    return figures


def draw_ops(image, ops):
    clips = []
    for op in ops:
        if op[0] == "clip":
            clips.append((image, [int(v * SCALE) for v in (op[1], op[2], op[1] + op[3], op[2] + op[4])]))
            image = Image.new("RGBA", image.size, (0, 0, 0, 0))
            continue
        if op[0] == "clipoff":
            below, box = clips.pop()
            below.alpha_composite(image.crop(box), (box[0], box[1]))
            image = below
            continue
        if op[0] == "image":
            _, path, x, y, w, h, r, alpha = op
            if Path(path).is_file():
                art = ImageOps.fit(Image.open(path).convert("RGBA"), (int(w * SCALE), int(h * SCALE)))
                mask = Image.new("L", art.size, 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, art.width - 1, art.height - 1],
                                                       radius=int(r * SCALE), fill=int(alpha * 255))
                image.paste(art, (int(x * SCALE), int(y * SCALE)), mask)
            continue
        # Alpha must be composited, not written over: draw onto a clear layer first.
        alpha = _op_alpha(op)
        if alpha is not None and alpha < 255:
            layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
            _draw_one(ImageDraw.Draw(layer, "RGBA"), op, image, layer)
            image.alpha_composite(layer)
        else:
            _draw_one(ImageDraw.Draw(image, "RGBA"), op, image, None)
    return image


def _op_alpha(op):
    for index in ({"path": (5,), "shape": (9,)}.get(op[0]) or (6, 5, 4, 7)):
        if index < len(op) and isinstance(op[index], str) and op[index].startswith("#"):
            value = op[index].lstrip("#")
            return int(value[6:8], 16) if len(value) == 8 else 255
    return None


def _draw_one(draw, op, image, layer):
    if True:
        kind = op[0]
        if kind == "shape":
            _, x, y, w, h, top, bottom, ear, _smooth, fill, _low, border, _width = op[:13]
            if ear > 0:
                notch_shape(draw, (x, y, w, h), min(bottom, w / 2, h), ear, colour(fill))
            else:
                rounded(draw, (x, y, x + w, y + h), bottom, fill=colour(fill),
                        outline=colour(border) if border else None, width=1)
        elif kind == "path":
            _, data, x, y, scale, c, width = op[:7]
            for points in _flatten(data):
                scaled = [((x + px * scale) * SCALE, (y + py * scale) * SCALE) for px, py in points]
                if width:
                    draw.line(scaled, fill=colour(c), joint="curve",
                              width=max(1, int(round(width * scale * SCALE))))
                elif len(scaled) > 2:
                    draw.polygon(scaled, fill=colour(c))
        elif kind == "rect":
            _, x, y, w, h, c = op[:6]
            draw.rectangle([x * SCALE, y * SCALE, (x + w) * SCALE, (y + h) * SCALE], fill=colour(c))
        elif kind == "rrect":
            _, x, y, w, h, r, c = op[:7]
            rounded(draw, (x, y, x + w, y + h), r, fill=colour(c))
        elif kind == "srect":
            _, x, y, w, h, r, c, width = op[:8]
            rounded(draw, (x, y, x + w, y + h), r, outline=colour(c), width=width)
        elif kind == "circle":
            _, cx, cy, r, c = op[:5]
            draw.ellipse([(cx - r) * SCALE, (cy - r) * SCALE, (cx + r) * SCALE, (cy + r) * SCALE],
                         fill=colour(c))
        elif kind == "ring":
            _, cx, cy, r, c, width = op[:6]
            draw.ellipse([(cx - r) * SCALE, (cy - r) * SCALE, (cx + r) * SCALE, (cy + r) * SCALE],
                         outline=colour(c), width=max(1, int(width * SCALE)))
        elif kind == "line":
            _, x1, y1, x2, y2, c, width = op[:7]
            draw.line([x1 * SCALE, y1 * SCALE, x2 * SCALE, y2 * SCALE], fill=colour(c),
                      width=max(1, int(width * SCALE)))
        elif kind == "tri":
            _, x1, y1, x2, y2, x3, y3, c = op[:8]
            draw.polygon([(x1 * SCALE, y1 * SCALE), (x2 * SCALE, y2 * SCALE),
                          (x3 * SCALE, y3 * SCALE)], fill=colour(c))
        elif kind == "notch":
            _, x, y, w, h, r, ear, c = op[:8]
            notch_shape(draw, (x, y, w, h), min(r, w / 2, h / 2), ear, colour(c))
        elif kind == "grad":
            _, x, y, w, h, r, c1, c2, angle = op[:9]
            a, b = colour(c1), colour(c2)
            layer = Image.new("RGBA", (max(1, int(w * SCALE)), max(1, int(h * SCALE))))
            pixels = layer.load()
            # The op carries an angle: 0 runs left to right, 90 top to bottom,
            # the same way the host's gradient brush reads it.
            radians = math.radians(angle)
            dx, dy = math.cos(radians), math.sin(radians)
            corners = [(0, 0), (layer.width, 0), (0, layer.height),
                       (layer.width, layer.height)]
            along = [cx * dx + cy * dy for cx, cy in corners]
            low, span = min(along), (max(along) - min(along)) or 1.0
            for row in range(layer.height):
                for col in range(layer.width):
                    t = ((col + 0.5) * dx + (row + 0.5) * dy - low) / span
                    t = 0.0 if t < 0 else 1.0 if t > 1 else t
                    pixels[col, row] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(4))
            mask = Image.new("L", layer.size, 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, layer.width - 1, layer.height - 1],
                                                   radius=int(r * SCALE), fill=255)
            # A gradient can fade out by going transparent, not by turning
            # black: fold the layer's own alpha into the paste mask.
            alpha = layer.getchannel("A")
            if alpha.getextrema()[0] < 255:
                mask = ImageChops.multiply(mask, alpha)
            image.paste(layer, (int(x * SCALE), int(y * SCALE)), mask)
        elif kind == "shadow":
            return
        elif kind == "field":
            _, x, y, w, h, r, size, value, caret, bg, border, c, muted, placeholder = op[:14]
            rounded(draw, (x, y, x + w, y + h), r, fill=colour(bg))
            rounded(draw, (x, y, x + w, y + h), r, outline=colour(border), width=max(1, int(SCALE)))
            font = font_for(size, False)
            shown = value or placeholder
            bbox = draw.textbbox((0, 0), shown, font=font)
            py = (y + h / 2) * SCALE - (bbox[3] - bbox[1]) / 2 - bbox[1]
            px = (x + 9) * SCALE
            if caret and caret > 0 and value:
                px -= max(0.0, (draw.textbbox((0, 0), value[:caret], font=font)[2]) * SCALE
                          + 9 * SCALE - (w - 9) * SCALE)
            draw.text((px, py), shown, font=font, fill=colour(c if value else muted))
            if caret is not None and caret >= 0:
                cx = px + draw.textbbox((0, 0), value[:caret], font=font)[2] * SCALE
                draw.rectangle([cx, (y + 5) * SCALE, cx + 1.6 * SCALE, (y + h - 5) * SCALE],
                               fill=colour(c))
        elif kind == "text":
            _, value, x, y, w, h, size, c, align, bold = op[:10]
            wrap = bool(op[10]) if len(op) > 10 else False
            if wrap and value:
                font = font_for(size, bold)
                words = value.split(" ")
                lines, current = [], ""
                for word in words:
                    trial = (current + " " + word).strip()
                    if draw.textlength(trial, font=font) <= (w - 2) * SCALE or not current:
                        current = trial
                    else:
                        lines.append(current)
                        current = word
                lines.append(current)
                limit = max(1, int(h * SCALE // (size * 1.45 * SCALE)))
                for index, line in enumerate(lines[:limit]):
                    draw.text((x * SCALE, (y + index * size * 1.45) * SCALE), line,
                              font=font, fill=colour(c))
                return
            if not value:
                return
            font = font_for(size, bold)
            bbox = draw.textbbox((0, 0), value, font=font)
            text_w = bbox[2] - bbox[0]
            text_h = bbox[3] - bbox[1]
            px = x * SCALE
            if align == "center":
                px = (x + w / 2) * SCALE - text_w / 2
            elif align == "right":
                px = (x + w) * SCALE - text_w
            py = (y + h / 2) * SCALE - text_h / 2 - bbox[1]
            draw.text((px, py), value, font=font, fill=colour(c))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    frame = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    width, height = frame.get("w", 900), frame.get("h", 560)
    image = Image.new("RGBA", (width * SCALE, height * SCALE), (26, 28, 34, 255))
    draw = ImageDraw.Draw(image)
    for y in range(0, height * SCALE, 36 * SCALE):
        draw.line([(0, y), (width * SCALE, y)], fill=(32, 35, 42, 255))
    draw_ops(image, frame.get("ops", []))
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "frame.png")
    image.convert("RGB").save(out)
    print(f"wrote {out} ({width}x{height}, {len(frame.get('ops', []))} ops)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
