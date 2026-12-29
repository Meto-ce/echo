"""The screen: a screenshot, the displays, finding things on it and clicking them.

Finding is ``echo.vision``: the accessibility tree first, Windows' own OCR
second. A click happens only above the confidence threshold, never when two
places look the same, and is followed by a check that the screen changed.
"""
from __future__ import annotations

import time

from echo import desktop, vision

_eyes = vision.Eyes()


def _threshold(ctx) -> float:
    settings = getattr(getattr(ctx, "notch", None), "settings", None)
    try:
        value = float(settings.get("screen_confidence", vision.THRESHOLD))
    except (AttributeError, TypeError, ValueError):
        value = vision.THRESHOLD
    return max(0.6, min(1.0, value))                 # a setting cannot switch the check off


def _int(value, fallback=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def shot(ctx, guard, folder=""):
    """One PNG of every monitor, into ``data/screenshots`` unless told where."""
    from echo import screen
    target = guard.resolve(folder) if folder else guard.data / "screenshots"
    if not guard.inside(target):
        return {"ok": False, "out": f"برة المشروع: {target}"}
    path = screen.save(target)
    if path is None:
        return {"ok": False, "out": "مقدرتش آخد سكرين شوت على النظام ده"}
    return {"ok": True, "out": str(path), "path": str(path)}


def info(ctx, guard):
    """How many displays, and where each one is."""
    screens = desktop.current.monitors()
    if not screens:
        return {"ok": False, "out": "قراءة الشاشة مش متاحة على النظام ده"}
    lines = [f"{n}. {m['width']}×{m['height']} من ({m['left']}, {m['top']})"
             + (" — الأساسية" if m["primary"] else "") for n, m in enumerate(screens, 1)]
    primary = next((m for m in screens if m["primary"]), screens[0])
    return {"ok": True, "out": "\n".join(lines), "width": primary["width"],
            "height": primary["height"], "monitors": len(screens)}


def find(ctx, guard, text, window=""):
    """Where some words are on the screen, with how sure echo is."""
    trace = vision.Trace(guard.data, f"بحث عن «{text}»")
    try:
        found = _eyes.find(str(text), str(window), trace)
    except vision.VisionError as exc:
        return {"ok": False, "out": str(exc), "trace": str(trace.folder)}
    lines = [f"«{c['text'][:60]}» عند {vision.center(c)} ثقة {c['confidence']:.2f} ({c['source']})"
             for c in found]
    good = bool(found) and found[0]["confidence"] >= _threshold(ctx)
    return {"ok": good, "out": "\n".join(lines) or f"مش لاقي «{text}»", "count": len(found),
            "trace": str(trace.folder)}


def wait_text(ctx, guard, text, timeout=10, window=""):
    """Wait until some words show up."""
    end = time.monotonic() + max(1, min(60, _int(timeout, 10)))
    last = ""
    while not guard.stopped():
        try:
            found = _eyes.find(str(text), str(window))
            if found and found[0]["confidence"] >= _threshold(ctx):
                return {"ok": True, "out": f"ظهر «{text}» عند {vision.center(found[0])}"}
        except vision.VisionError as exc:
            last = str(exc)
        if time.monotonic() >= end:
            return {"ok": False, "out": f"«{text}» ما ظهرش" + (f" — {last}" if last else "")}
        desktop.current.sleep(0.5)
    return {"ok": False, "out": "⛔ وقفت"}


def _act(ctx, guard, trace, locate, **how):
    try:
        said = vision.click(_eyes, trace, locate, stopped=guard.stopped, **how)
    except vision.VisionError as exc:
        trace.say(f"وقفت: {exc}")
        return {"ok": False, "out": str(exc), "trace": str(trace.folder)}
    return {"ok": True, "out": said, "trace": str(trace.folder)}


def click_text(ctx, guard, text, expect="", window="", button="left", double=False, occurrence=0,
               retry=False):
    """Find words on the screen, click them, and check the screen changed."""
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "الكليك على الشاشة محتاج تأكيدك"}
    if window:
        if not desktop.current.focus(str(window)):
            return {"ok": False, "out": f"مفيش نافذة مفتوحة بالاسم ده: {window}"}
        if not desktop.matches_window(desktop.current.foreground(), str(window)):
            return {"ok": False, "out": f"ويندوز مخلاش {window} يبقى قدام — دوس عليه بإيدك وجرب تاني"}
    trace = vision.Trace(guard.data, f"كليك على «{text}»")

    def locate(trace):
        return vision.choose(_eyes.find(str(text), str(window), trace), _threshold(ctx),
                             _int(occurrence))

    return _act(ctx, guard, trace, locate, expect=str(expect), window=str(window),
                button="right" if str(button).lower().startswith("r") else "left",
                double=str(double).lower() in ("true", "1", "yes"),
                retries=1 if str(retry).lower() in ("true", "1", "yes") else 0)


def _click_text_preview(ctx, guard, text, expect="", window="", button="left", double=False,
                        occurrence=0, retry=False):
    """Look without touching: what would be clicked."""
    try:
        item = vision.choose(_eyes.find(str(text), str(window)), _threshold(ctx), _int(occurrence))
    except vision.VisionError as exc:
        return f"مش هقدر أدوس: {exc}"
    return f"هدوس على «{item['text']}» عند {vision.center(item)} (ثقة {item['confidence']:.2f})"


def click_image(ctx, guard, path, expect=""):
    """Find a small picture (an icon) on the screen and click it."""
    if not guard.confirmed:
        return {"ok": False, "held": True, "out": "الكليك على الشاشة محتاج تأكيدك"}
    picture = guard.resolve(path)
    if not picture.is_file():
        return {"ok": False, "out": f"مفيش صورة بالمسار ده: {picture}"}
    try:
        import numpy, PIL                                    # noqa: F401,E401
    except ImportError:
        done = guard.spawn(argv=guard.python() + ["-m", "pip", "install", "--quiet", "numpy",
                                                  "Pillow"], timeout=600)
        if not done.get("ok"):
            return {"ok": False, "out": "مقدرتش أسطّب numpy و Pillow — محتاج نت أول مرة"}
    trace = vision.Trace(guard.data, f"كليك على صورة {picture.name}")

    def locate(trace):
        item = vision.match_template(_eyes.grab(), picture)
        return vision.choose([item], _threshold(ctx))

    return _act(ctx, guard, trace, locate, expect=str(expect))
