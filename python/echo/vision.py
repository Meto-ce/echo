"""Seeing the screen: find a target, act on it, check that something changed.

Two ways of finding words, both already inside Windows, so nothing is
installed: UI Automation (the accessibility tree, exact rectangles) and the OCR
engine (for what draws its own text). A picture is found by template matching.

Every attempt leaves a folder in ``data/traces`` with what was seen, what was
chosen and why, in words, plus the screen before and after.
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from . import desktop, guard as guard_module, journal, screen, speech
from .commands import normalise

THRESHOLD = 0.75          # below this echo does not click
TIE = 0.05                # two matches this close are ambiguous
CHANGED = 0.002           # share of sampled pixels that counts as a change
NEAR = 220                # pixels around the target that are watched
KEEP_TRACES = 20


class VisionError(RuntimeError):
    """Said to him as it is."""


# -- the two readers, each a fixed script: words travel in the environment ---
_AWARE = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -Namespace Echo -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr v);'
try { [void][Echo.Dpi]::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch {}
"""

UIA_SCRIPT = _AWARE + r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$env:ECHO_HWND)
$all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                     [System.Windows.Automation.Condition]::TrueCondition)
$out = New-Object System.Collections.ArrayList
foreach ($e in $all) {
    if ($out.Count -ge 1500) { break }
    try {
        $c = $e.Current
        $r = $c.BoundingRectangle
        if ($c.IsOffscreen -or -not $c.Name -or $r.IsEmpty) { continue }
        [void]$out.Add(@{ text = $c.Name; x = [int]$r.X; y = [int]$r.Y;
                          w = [int]$r.Width; h = [int]$r.Height })
    } catch {}
}
ConvertTo-Json -Compress -InputObject @($out)
"""

OCR_SCRIPT = _AWARE + r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-For($op, [type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(); $task.Result }
$file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:ECHO_IMAGE)) ([Windows.Storage.StorageFile])
$stream = Wait-For ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-For ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$lines = New-Object System.Collections.ArrayList
$read = @()
foreach ($tag in 'ar', 'en') {
    $found = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
        Where-Object { $_.LanguageTag -like "$tag*" } | Select-Object -First 1
    if (-not $found) { continue }
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($found)
    $result = Wait-For ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $read += $tag
    foreach ($line in $result.Lines) {
        $words = @(foreach ($w in $line.Words) { @{ text = $w.Text;
            x = [int]$w.BoundingRect.X; y = [int]$w.BoundingRect.Y;
            w = [int]$w.BoundingRect.Width; h = [int]$w.BoundingRect.Height } })
        [void]$lines.Add(@{ words = $words })
    }
}
$stream.Dispose()
ConvertTo-Json -Compress -Depth 5 -InputObject @{ read = $read; lines = @($lines) }
"""


def _powershell(script: str, env: dict) -> object:
    result = guard_module.run(argv=speech.powershell(script), env={**os.environ, **env}, timeout=40)
    text = str(result.get("out") or "")
    if not result.get("ok"):
        raise VisionError("قراءة الشاشة وقعت: " + text.strip()[-300:])
    try:
        return json.loads(text.split("\n[stderr]")[0].strip() or "[]")
    except ValueError:
        raise VisionError("قراءة الشاشة رجعت كلام مش مفهوم") from None


def read_accessibility(window) -> list:
    """[{text, x, y, w, h}] from the window's accessibility tree."""
    if window is None:
        return []
    items = _powershell(UIA_SCRIPT, {"ECHO_HWND": str(int(window[0]))})
    items = items if isinstance(items, list) else [items]
    return [dict(item, source="uia") for item in items if isinstance(item, dict)]


def read_ocr(shot) -> list:
    """Words and word runs on the screen, in screen coordinates."""
    left, top, width, height, pixels = shot
    with tempfile.TemporaryDirectory() as folder:
        image = Path(folder) / "screen.png"
        image.write_bytes(screen.png(width, height, screen._rgb(pixels, width, height, 32, False)))
        data = _powershell(OCR_SCRIPT, {"ECHO_IMAGE": str(image)})
    if not isinstance(data, dict) or not data.get("read"):
        raise VisionError("مفيش لغة OCR في ويندوز — ضيف العربي من Settings > Time & language")
    return ocr_items(data.get("lines") or [], left, top)


def ocr_items(lines: list, left: int = 0, top: int = 0) -> list:
    """Every run of up to six neighbouring words, both reading directions."""
    items = []
    for line in lines:
        words = line.get("words") or []
        words = [words] if isinstance(words, dict) else words
        for start in range(len(words)):
            for end in range(start + 1, min(len(words), start + 6) + 1):
                run = words[start:end]
                x = min(w["x"] for w in run)
                y = min(w["y"] for w in run)
                right = max(w["x"] + w["w"] for w in run)
                bottom = max(w["y"] + w["h"] for w in run)
                box = {"x": x + left, "y": y + top, "w": right - x, "h": bottom - y, "source": "ocr"}
                items.append(dict(box, text=" ".join(w["text"] for w in run)))
                if len(run) > 1:                     # Arabic can come back visual-order
                    items.append(dict(box, text=" ".join(w["text"] for w in reversed(run))))
    return items


# -- choosing ----------------------------------------------------------------
def score(wanted: str, seen: str) -> float:
    want, have = normalise(wanted), normalise(str(seen).replace("&", ""))
    if not want or not have:
        return 0.0
    if want == have:
        return 1.0
    if f" {want} " in f" {have} ":
        return 0.6 + 0.3 * len(want) / len(have)
    return 0.9 * difflib.SequenceMatcher(None, want, have).ratio()


def rank(wanted: str, items: list) -> list:
    """The candidates for a phrase, best first, one per place on the screen."""
    scored = [dict(item, confidence=round(score(wanted, item.get("text")), 3)) for item in items]
    scored = [item for item in scored if item["confidence"] >= 0.5]
    # accessibility wins a tie: its rectangle is the control's own
    scored.sort(key=lambda i: (-i["confidence"], i["source"] != "uia", i["w"] * i["h"]))
    kept = []
    for item in scored:
        cx, cy = center(item)
        if not any(o["x"] <= cx <= o["x"] + o["w"] and o["y"] <= cy <= o["y"] + o["h"]
                   or item["x"] <= center(o)[0] <= item["x"] + item["w"]
                   and item["y"] <= center(o)[1] <= item["y"] + item["h"] for o in kept):
            kept.append(item)
    return kept[:8]


def center(item: dict) -> tuple:
    return item["x"] + item["w"] // 2, item["y"] + item["h"] // 2


def choose(candidates: list, threshold: float, occurrence: int = 0) -> dict:
    """The one to act on, or VisionError saying why there is none."""
    good = [c for c in candidates if c["confidence"] >= threshold]
    if not good:
        near = " · ".join(f"«{c['text'][:30]}» {c['confidence']:.2f}" for c in candidates[:4])
        raise VisionError(f"مش لاقيها بثقة {threshold:.2f} أو أكتر"
                          + (f" — أقرب حاجة: {near}" if near else ""))
    best = [c for c in good if good[0]["confidence"] - c["confidence"] <= TIE]
    best.sort(key=lambda c: (c["y"], c["x"]))
    if occurrence:
        if not 1 <= occurrence <= len(best):
            raise VisionError(f"فيه {len(best)} بس")
        return best[occurrence - 1]
    if len(best) > 1:
        where = " · ".join(f"{n}) «{c['text'][:30]}» عند {center(c)}" for n, c in enumerate(best, 1))
        raise VisionError(f"لقيت {len(best)} زي بعض — حدد occurrence: {where}")
    return best[0]


# -- the screen as it is -----------------------------------------------------
def target_window(name: str = ""):
    """The window being worked on: the one named, else the front one that is not echo."""
    desk = desktop.current
    windows = [w for w in desk.windows() if w[1].lower() != desktop.HOST_EXE]
    if name:
        found = next((w for w in windows if desktop.matches_window(w, name)), None)
        if found is None:
            raise VisionError(f"مفيش نافذة مفتوحة بالاسم ده: {name}")
        return found
    front = desk.foreground()
    if front is not None and front[1].lower() != desktop.HOST_EXE:
        return front
    return next((w for w in windows if w[2] != "Program Manager"), None)


def _inside(point, box) -> bool:
    return box[0] <= point[0] < box[2] and box[1] <= point[1] < box[3]


class Eyes:
    """Finding on a real screen; the readers can be swapped in a test."""

    def __init__(self, accessibility=None, ocr=None) -> None:
        self.accessibility = accessibility or read_accessibility
        self.ocr = ocr or read_ocr

    def grab(self):
        shot = desktop.current.grab()
        if shot is None:
            raise VisionError("مقدرتش أشوف الشاشة على النظام ده")
        return shot

    def find(self, text: str, window: str = "", trace=None) -> list:
        """Candidates for some words, only inside the target window and never on echo."""
        target = target_window(window)
        box = desktop.current.rect(target[0]) if target else None
        mine = desktop.echo_rects(desktop.current)

        def usable(items):
            return [i for i in items if not any(_inside(center(i), r) for r in mine)
                    and (box is None or _inside(center(i), box))]

        notes, found = [], []
        for name, read in (("accessibility", lambda: self.accessibility(target)),
                           ("OCR", lambda: self.ocr(self.grab()))):
            try:
                found = rank(text, found + usable(read()))
                notes.append(f"{name}: أحسن ثقة {found[0]['confidence'] if found else 0:.2f}")
            except VisionError as exc:
                notes.append(f"{name}: {exc}")
            if found and found[0]["confidence"] >= 0.99:
                break
        if trace is not None:
            trace.say(f"دورت على «{text}» في {target[2] if target else 'الشاشة'} — " + " · ".join(notes))
        if not found and notes and all("أحسن ثقة" not in n for n in notes):
            raise VisionError(" · ".join(notes))
        return found


def changed(before, after, box=None) -> float:
    """Share of sampled pixels that differ, in the whole screen or one rectangle."""
    left, top, width, height, a = before
    if after[:4] != before[:4]:
        return 1.0
    b = after[4]
    x0, y0, x1, y1 = box or (left, top, left + width, top + height)
    x0, x1 = max(0, x0 - left), min(width, x1 - left)
    y0, y1 = max(0, y0 - top), min(height, y1 - top)
    total = differ = 0
    for y in range(y0, y1, 3):
        start = y * width * 4
        row_a, row_b = a[start + x0 * 4:start + x1 * 4], b[start + x0 * 4:start + x1 * 4]
        total += len(range(0, x1 - x0, 3))
        if row_a != row_b:
            differ += sum(row_a[i:i + 3] != row_b[i:i + 3] for i in range(0, len(row_a), 12))
    return differ / total if total else 0.0


class Trace:
    """The story of one attempt, readable without a debugger."""

    def __init__(self, data_dir, title: str) -> None:
        base = Path(data_dir) / "traces"
        self.folder = base / f"{time.strftime('%Y%m%d-%H%M%S')}-{journal.new_id()[-4:]}"
        self.lines = [title]
        self.started = time.monotonic()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for old in sorted(p for p in base.iterdir() if p.is_dir())[:-KEEP_TRACES]:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
        self.say(title)
        del self.lines[0]

    def say(self, line: str) -> None:
        self.lines.append(f"+{time.monotonic() - self.started:5.1f}s {line}")
        try:
            (self.folder / "trace.txt").write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        except OSError:
            pass

    def picture(self, name: str, shot) -> None:
        left, top, width, height, pixels = shot
        try:
            (self.folder / f"{name}.png").write_bytes(
                screen.png(width, height, screen._rgb(pixels, width, height, 32, False)))
        except OSError:
            pass


def click(eyes: Eyes, trace: Trace, locate, expect: str = "", window: str = "",
          button: str = "left", double: bool = False, retries: int = 0,
          wait: float = 3.0, stopped=lambda: False) -> str:
    """Locate, click, verify. Returns what happened or raises VisionError.

    One click by default: «Send» or «Buy» may answer slowly and show nothing,
    and a second click would do it twice. A caller that knows the target is
    safe to repeat asks for ``retries``, used only when nothing changed at all.
    """
    desk = desktop.current
    for attempt in range(1, retries + 2):
        if stopped():
            raise VisionError("⛔ وقفت")
        item = locate(trace)
        x, y = center(item)
        before = eyes.grab()
        trace.picture(f"before-{attempt}", before)
        if stopped():                           # reading the screen takes a while
            raise VisionError("⛔ وقفت")
        trace.say(f"محاولة {attempt}: كليك على «{item.get('text', 'الصورة')}» عند ({x}, {y}) "
                  f"ثقة {item['confidence']:.2f} من {item['source']}")
        if not desk.set_position(x, y):
            raise VisionError("مقدرتش أحرك الماوس")
        for _ in range(2 if double else 1):
            desk.button(button, True)
            desk.button(button, False)
        area = (x - NEAR, y - NEAR, x + NEAR, y + NEAR)
        near = whole = 0.0
        deadline = time.monotonic() + wait
        while True:
            desk.sleep(0.3)
            after = eyes.grab()
            near, whole = changed(before, after, area), changed(before, after)
            moved = near >= CHANGED or whole >= CHANGED
            if moved and not expect:
                trace.picture(f"after-{attempt}", after)
                trace.say(f"الشاشة اتغيرت ({near:.1%} حوالين الهدف، {whole:.1%} كلها) ✓")
                return f"دوست على «{item.get('text', 'الصورة')}» والشاشة اتغيرت"
            if expect:
                seen = eyes.find(expect, window)
                if seen and seen[0]["confidence"] >= THRESHOLD:
                    trace.picture(f"after-{attempt}", after)
                    trace.say(f"ظهر «{expect}» ✓")
                    return f"دوست وظهر «{expect}»"
            if stopped() or time.monotonic() >= deadline:
                break
        trace.picture(f"after-{attempt}", after)
        if near >= CHANGED or whole >= CHANGED:
            trace.say(f"الشاشة اتغيرت بس «{expect}» ما ظهرش — مش هدوس تاني")
            raise VisionError(f"دوست بس «{expect}» ما ظهرش. التفاصيل: {trace.folder}")
        trace.say("الشاشة ما اتغيرتش خالص")
    raise VisionError(f"دوست {retries + 1} مرة ومفيش حاجة اتغيرت. التفاصيل: {trace.folder}")


def match_template(shot, template_path) -> dict:
    """Where a small picture is on the screen, with how sure (needs numpy, Pillow)."""
    import numpy as np
    from PIL import Image
    left, top, width, height, pixels = shot
    image = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 4)[:, :, :3]
    image = image[:, :, ::-1].astype(np.float64).mean(axis=2)
    with Image.open(template_path) as picture:
        need = np.asarray(picture.convert("RGB"), dtype=np.float64).mean(axis=2)
    th, tw = need.shape
    if th > height or tw > width or th < 4 or tw < 4:
        raise VisionError("مقاس الصورة مش مناسب")
    need = need - need.mean()
    energy = float((need ** 2).sum())
    if energy < 1e-6:
        raise VisionError("الصورة لون واحد — مش هعرف أدور عليها")
    shape = (height + th - 1, width + tw - 1)
    product = np.fft.irfft2(np.fft.rfft2(image, shape) * np.fft.rfft2(need[::-1, ::-1], shape), shape)
    product = product[th - 1:height, tw - 1:width]

    def window_sum(a):
        c = np.zeros((height + 1, width + 1))
        c[1:, 1:] = a.cumsum(0).cumsum(1)
        return c[th:, tw:] - c[:-th, tw:] - c[th:, :-tw] + c[:-th, :-tw]

    variance = window_sum(image ** 2) - window_sum(image) ** 2 / (th * tw)
    usable = variance > 1.0
    result = np.where(usable, product / np.sqrt(np.where(usable, variance, 1.0) * energy), 0.0)
    row, column = np.unravel_index(int(np.argmax(result)), result.shape)
    value = float(result[row, column])
    others = result.copy()
    others[max(0, row - th):row + th, max(0, column - tw):column + tw] = -1
    if float(others.max()) >= value - TIE / 2 and value >= THRESHOLD:
        raise VisionError("الصورة دي ظاهرة أكتر من مرة — قص حتة أكبر")
    return {"x": int(column) + left, "y": int(row) + top, "w": tw, "h": th,
            "confidence": round(min(1.0, value), 3), "source": "template", "text": "الصورة"}
