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
import time
from pathlib import Path

from echo.ui import UI, Confirm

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
    # Not Prefetch: Windows uses it to start programs faster, it is not junk.
    for extra in (Path(windows) / "Temp",):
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
    ("thumbs", "Thumbnail cache", "Previews Windows rebuilds on demand"),
    ("shaders", "Shader cache", "Graphics shaders, rebuilt by games and apps"),
    ("dumps", "Crash dumps", "Memory snapshots left by crashed programs"),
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


def _thumbnail_files() -> list:
    """Only the thumbnail and icon databases, never the rest of that folder."""
    files = []
    for folder in _local("Microsoft", "Windows", "Explorer"):
        if folder.is_dir():
            files += [p for p in folder.glob("thumbcache_*.db") if p.is_file()]
    return files


def _paths(kind: str) -> list:
    if kind == "temp":
        return _unique(_temp_folders())
    if kind == "browser":
        return _unique(_browser_caches())
    if kind == "shaders":
        found = _local("D3DSCache") + _local("NVIDIA", "DXCache") + _local("AMD", "DxCache")
        return [folder for folder in found if folder.is_dir()]
    if kind == "dumps":
        return [folder for folder in _local("CrashDumps") if folder.is_dir()]
    return []


def measure(kind: str):
    if kind == "recycle":
        size, count = recycle_bin()
        return size, count
    total = 0.0
    if kind == "thumbs":
        for path in _thumbnail_files():
            try:
                total += path.stat().st_size
            except OSError:
                continue
        return total, 0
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
    if kind == "thumbs":
        for path in _thumbnail_files():
            try:
                size = path.stat().st_size
                path.unlink()
                freed += size
            except OSError:
                continue
        return freed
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


def drive():
    """(total, free) of the system drive."""
    root = (os.environ.get("SystemDrive", "C:") + "\\") if _IS_WINDOWS else "/"
    try:
        usage = shutil.disk_usage(root)
        return float(usage.total), float(usage.free)
    except OSError:
        return 0.0, 0.0


class DiskSkill:
    def __init__(self, ctx) -> None:
        self.sizes = {}
        self.counts = {}
        self.scanning = False
        self.working = False
        self.done = 0
        self.message = "Scan to see what can go"
        self.confirm = Confirm()
        self._drive = (0.0, 0.0)
        self._drive_at = 0.0
        self._lock = threading.Lock()
        stored = ctx.settings.skill("disk", "selected", None)
        self.selected = set(stored) if isinstance(stored, list) else {"temp", "browser"}

    # -- work ------------------------------------------------------------
    def scan(self, ctx) -> None:
        if self.scanning:
            return
        self.scanning = True
        self.done = 0
        self.message = "Scanning..."

        def worker():
            for kind, _, _ in CATEGORIES:
                try:
                    size, count = measure(kind)
                except Exception:  # noqa: BLE001
                    size, count = 0.0, 0
                with self._lock:
                    self.sizes[kind] = size           # results appear as they land
                    self.counts[kind] = count
                    self.done += 1
            with self._lock:
                total = sum(self.sizes.values())
            self.message = f"{human(total)} can be freed"
            self._drive_at = 0.0
            self.scanning = False

        threading.Thread(target=worker, daemon=True).start()

    def run_clean(self, ctx) -> None:
        if self.working or self.scanning or not self.selected:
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
            self.working = False
            self.message = f"Freed {human(freed)}"
            with self._lock:
                self.sizes = {}
            self._drive_at = 0.0

        threading.Thread(target=worker, daemon=True).start()

    def pill(self, ctx) -> str:
        return ""

    def state(self, ctx) -> dict:
        with self._lock:
            sizes = dict(self.sizes)
            counts = dict(self.counts)
        if not self._drive_at or time.monotonic() - self._drive_at > 20:
            self._drive, self._drive_at = drive(), time.monotonic()
        total, free = self._drive
        return {"sizes": sizes, "counts": counts, "message": self.message,
                "scanning": self.scanning, "working": self.working,
                "disk_total": total, "disk_free": free,
                "chosen": sum(sizes.get(kind, 0.0) for kind in self.selected)}

    # -- hooks -----------------------------------------------------------
    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("disk.")
        if ident != "clean":
            self.confirm.reset()
        if ident == "scan":
            self.scan(ctx)
        elif ident == "clean":
            if not self.selected:
                self.message = "Tick something first"
            elif self.confirm.press("clean"):
                self.run_clean(ctx)
            else:
                self.message = "This cannot be undone: press again to clean"
        elif ident == "storage":
            try:
                os.startfile("ms-settings:storagesense")
            except (OSError, AttributeError):
                pass
        elif ident == "all":
            every = {kind for kind, _, _ in CATEGORIES}
            # "All" never ticks the recycle bin by itself: that one is deliberate.
            every.discard("recycle")
            self.selected = set() if every <= self.selected else every
            ctx.settings.set_skill("disk", "selected", sorted(self.selected))
        elif ident.startswith("pick:"):
            kind = ident.split(":", 1)[1]
            self.selected ^= {kind}
            ctx.settings.set_skill("disk", "selected", sorted(self.selected))
        else:
            return False
        return True

    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "disk")
        data = self.state(ctx)
        sizes, counts = data["sizes"], data["counts"]
        x, y, w, h = box.x, box.y, box.w, box.h
        armed = self.confirm.armed("clean")
        busy = data["scanning"] or data["working"]
        top = ui.header(box, "disk", "Disk cleanup", data["message"],
                        (("scan", "Scanning" if data["scanning"] else "Scan", "reset", "soft"),
                         ("clean", "Sure?" if armed else "Clean", "trash",
                          "danger" if armed else "primary")))

        total, free = data["disk_total"], data["disk_free"]
        used = (total - free) / total if total else 0.0
        ui.card(x, top, w, 34, "storage", radius=10)
        ui.label(f"{human(free)} free of {human(total)}", x + 12, top + 5, w - 24, 14, 10.5)
        ui.label(f"{int(round(used * 100))}% used", x + 12, top + 5, w - 24, 14, 9.5, ui.muted,
                 "right")
        ui.bar(x + 12, top + 23, w - 24, 5, used,
               ui.danger if used > 0.9 else ui.warning if used > 0.75 else ui.accent)
        if busy:
            sweep = (ctx.now * 0.7) % 1.0
            canvas.rrect(x + 12 + (w - 80) * sweep, top + 31, 56, 2, 1, ui.accent)

        row_y = top + 40
        for index, (kind, label, hint) in enumerate(CATEGORIES):
            picked = kind in self.selected
            left = x + (index % 2) * (w / 2 + 3)
            at = row_y + (index // 2) * 46
            width = w / 2 - 3
            ui.card(left, at, width, 40, f"pick:{kind}", active=picked, radius=10)
            canvas.rrect(left + 9, at + 12, 16, 16, 5, ui.accent if picked else ui.line)
            if picked:
                ui.icon("check", left + 17, at + 20, 11, ui.on_accent)
            value = "--"
            if kind in sizes:
                value = human(sizes[kind])
                if kind == "recycle" and counts.get(kind):
                    value += f" \u00b7 {counts[kind]}"
            elif data["scanning"]:
                value = "..."
            ui.label(label, left + 33, at + 5, width - 40, 16, 10.5)
            ui.label(value, left + 33, at + 21, 80, 14, 9.5,
                     ui.accent if sizes.get(kind) else ui.muted, "left", True)
            ui.label(hint, left + 108, at + 21, width - 114, 14, 8, ui.muted)

        row_y += 3 * 46 + 2
        ui.button("all", x, row_y, 76, 20, "Tick all", kind="ghost", size=9.5)
        ui.label(f"Ticked: {human(data['chosen'])}", x + 90, row_y + 2, w - 90, 16, 10,
                 ui.muted, "right")
        return True

    def height(self, ctx, width: float) -> float:
        return 38 + 40 + 3 * 46 + 24
