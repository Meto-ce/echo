"""Disk cleanup: measure the junk, then delete only what is ticked.

Nothing is removed without a tick and a press on Clean, nothing outside the
known junk folders is ever touched, and a file that is in use is skipped instead
of failing the whole run.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import threading
from pathlib import Path

try:
    from echo.canvas import fade
except Exception:  # pragma: no cover - only outside echo
    fade = None

_IS_WINDOWS = sys.platform.startswith("win")
SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESSUI = 0x00000002
SHERB_NOSOUND = 0x00000004


class _BinInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("i64Size", ctypes.c_longlong),
                ("i64NumItems", ctypes.c_longlong)]


def human(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def folder_size(path) -> float:
    total = 0.0
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                    elif entry.is_dir(follow_symlinks=False):
                        total += folder_size(entry.path)
                except OSError:
                    continue
    except OSError:
        pass
    return total


def recycle_bin():
    if not _IS_WINDOWS:
        return 0.0, 0
    info = _BinInfo()
    info.cbSize = ctypes.sizeof(info)
    try:
        ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    except Exception:  # noqa: BLE001
        return 0.0, 0
    return float(info.i64Size), int(info.i64NumItems)


def _local(*parts) -> list:
    base = os.environ.get("LOCALAPPDATA")
    return [Path(base).joinpath(*parts)] if base else []


def _roaming(*parts) -> list:
    base = os.environ.get("APPDATA")
    return [Path(base).joinpath(*parts)] if base else []


def _browser_caches() -> list:
    """Every cache folder of the browsers that keep one in a predictable place."""
    patterns = []
    for browser in ("Google\\Chrome", "Microsoft\\Edge", "BraveSoftware\\Brave-Browser",
                    "Chromium", "Vivaldi", "Opera Software\\Opera Stable"):
        patterns.append((os.environ.get("LOCALAPPDATA"), browser, "User Data"))
    folders = []
    for base, browser, tail in patterns:
        if not base:
            continue
        root = Path(base) / browser
        if not root.is_dir():
            continue
        for profile in root.glob("*/"):
            for name in ("Cache", "Code Cache", "GPUCache", "Service Worker/CacheStorage"):
                candidate = profile / name
                if candidate.is_dir():
                    folders.append(candidate)
        for name in ("Cache", "Code Cache", "GPUCache"):
            candidate = root / tail / name
            if candidate.is_dir():
                folders.append(candidate)
    firefox = os.environ.get("APPDATA")
    if firefox:
        for profile in (Path(firefox) / "Mozilla" / "Firefox" / "Profiles").glob("*/"):
            cache = profile / "cache2"
            if cache.is_dir():
                folders.append(cache)
    return folders


def _temp_folders() -> list:
    folders = []
    for key in ("TEMP", "TMP"):
        value = os.environ.get(key)
        if value and Path(value).is_dir():
            folders.append(Path(value))
    windows = os.environ.get("WINDIR") or r"C:\Windows"
    for extra in (Path(windows) / "Temp", Path(windows) / "Prefetch"):
        if extra.is_dir():
            folders.append(extra)
    if _IS_WINDOWS:
        for leftover in (Path(os.environ.get("LOCALAPPDATA", "")) / "Temp").glob("*"):
            if leftover.is_dir() and leftover.name.lower().startswith(("echo-", "pip-", "tmp")):
                folders.append(leftover)
    return folders


CATEGORIES = (
    ("temp", "Temp files", "Windows and app temporary files"),
    ("browser", "Browser caches", "Cached pages, images and scripts"),
    ("recycle", "Recycle bin", "Everything you deleted, still on disk"),
)


def _unique(folders) -> list:
    """TEMP and TMP are usually the same folder; counting it twice doubles the size."""
    seen = set()
    out = []
    for folder in folders:
        try:
            key = str(Path(folder).resolve()).lower()
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(folder)
    return out


def _paths(kind: str) -> list:
    if kind == "temp":
        return _unique(_temp_folders())
    if kind == "browser":
        return _unique(_browser_caches())
    return []


def measure(kind: str):
    if kind == "recycle":
        size, count = recycle_bin()
        return size, count
    total = 0.0
    for folder in _paths(kind):
        total += folder_size(folder)
    return total, 0


def clean(kind: str) -> float:
    if kind == "recycle":
        if not _IS_WINDOWS:
            return 0.0
        size, _ = recycle_bin()
        try:
            ctypes.windll.shell32.SHEmptyRecycleBinW(
                None, None, SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND)
        except Exception:  # noqa: BLE001
            return 0.0
        return size
    freed = 0.0
    for folder in _paths(kind):
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            size = entry.stat(follow_symlinks=False).st_size
                            os.remove(entry.path)
                            freed += size
                        elif entry.is_dir(follow_symlinks=False):
                            size = folder_size(entry.path)
                            shutil.rmtree(entry.path, ignore_errors=True)
                            if not Path(entry.path).exists():
                                freed += size
                    except OSError:
                        continue
        except OSError:
            continue
    return freed


def create(ctx):
    return DiskSkill(ctx)


class DiskSkill:
    def __init__(self, ctx) -> None:
        self.sizes = {}
        self.counts = {}
        self.scanning = False
        self.working = False
        self.message = "Press Scan to see what can go"
        self._lock = threading.Lock()
        stored = ctx.settings.skill("disk", "selected", None)
        self.selected = set(stored) if isinstance(stored, list) else {"temp", "browser"}

    # -- work ------------------------------------------------------------
    def scan(self, ctx) -> None:
        if self.scanning:
            return
        self.scanning = True
        self.message = "Scanning..."

        def worker():
            results = {}
            counts = {}
            for kind, _, _ in CATEGORIES:
                try:
                    results[kind], counts[kind] = measure(kind)
                except Exception:  # noqa: BLE001
                    results[kind], counts[kind] = 0.0, 0
            with self._lock:
                self.sizes = results
                self.counts = counts
                self.scanning = False
                total = sum(results.values())
            self.message = f"{human(total)} can be freed"

        threading.Thread(target=worker, daemon=True).start()

    def run_clean(self, ctx) -> None:
        if self.working or not self.selected:
            return
        self.working = True
        self.message = "Cleaning..."
        chosen = sorted(self.selected)

        def worker():
            freed = 0.0
            for kind in chosen:
                try:
                    freed += clean(kind)
                except Exception:  # noqa: BLE001
                    continue
            with self._lock:
                self.working = False
            self.message = f"Freed {human(freed)}"
            self.scan(ctx)

        threading.Thread(target=worker, daemon=True).start()

    # -- hooks -----------------------------------------------------------
    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("disk.")
        if ident == "scan":
            self.scan(ctx)
            return True
        if ident == "clean":
            self.run_clean(ctx)
            return True
        if ident.startswith("pick:"):
            kind = ident.split(":", 1)[1]
            if kind in self.selected:
                self.selected.discard(kind)
            else:
                self.selected.add(kind)
            ctx.settings.set_skill("disk", "selected", sorted(self.selected))
            return True
        return False

    def draw(self, ctx, canvas, box) -> bool:
        if fade is None:
            return False
        theme = ctx.theme
        text = theme.color("text")
        muted = theme.color("muted")
        accent = theme.color("accent")
        card = theme.color("card")
        x, y, w, h = box.x, box.y, box.w, box.h

        with self._lock:
            sizes = dict(self.sizes)
            counts = dict(self.counts)
        total = sum(sizes.values())

        canvas.text("Disk cleanup", x, y, w - 190, 20, 13.5, text, "left", True)
        canvas.text(self.message, x, y + 19, w - 190, 14, 9.5, muted)

        for offset, label, ident, on in ((w - 176, "Scan", "disk.scan", False),
                                         (w - 96, "Clean", "disk.clean", True)):
            hot = getattr(ctx.notch, "hover", "") == ident
            canvas.rrect(x + offset, y, 84, 26, 8,
                         fade(accent if (on or hot) else card, 0.9 if on else 1.0))
            canvas.text(label, x + offset, y, 84, 26, 10,
                        fade(theme.color("bg") if on else text, 1.0), "center", True)
            canvas.hit(ident, x + offset, y, 84, 26)

        row_y = y + 44
        for kind, label, hint in CATEGORIES:
            picked = kind in self.selected
            hot = getattr(ctx.notch, "hover", "") == f"disk.pick:{kind}"
            if hot:
                canvas.rrect(x - 6, row_y - 3, w + 12, 34, 8, fade(card, 0.8))
            box_x = x + 2
            canvas.rrect(box_x, row_y + 4, 18, 18, 5,
                         fade(accent if picked else card))
            if picked:
                canvas.text("✓", box_x, row_y + 4, 18, 18, 10, fade(theme.color("bg")),
                            "center", True)
            canvas.text(label, x + 30, row_y + 1, w - 150, 16, 11.5, text)
            canvas.text(hint, x + 30, row_y + 16, w - 150, 14, 9, muted)
            size = sizes.get(kind, 0.0)
            count = counts.get(kind, 0)
            value = human(size) if kind != "recycle" else f"{human(size)} · {count}"
            canvas.text(value, x + w - 110, row_y + 5, 110, 18, 11,
                        accent if size > 0 else muted, "right", size > 0)
            canvas.hit(f"disk.pick:{kind}", x - 6, row_y - 3, w + 12, 34)
            row_y += 34

        canvas.text(f"Total {human(total)}", x, row_y + 2, w, 14, 9.5, muted)
        return True
