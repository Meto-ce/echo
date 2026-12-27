"""Shelf: drop a file on the notch and it waits there.

Anything dragged onto the notch parks here; drag it back out onto any app that
takes dropped files, or click it to open. Pinned files survive "Clear", and the
whole shelf survives a restart.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

from echo import apps
from echo.canvas import fade
from echo.ui import UI, Confirm, Note, ago

LIMIT = 40
COLUMNS = 4
PER_PAGE = 8
IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}
KINDS = (
    ({".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".svg", ".heic"}, "image", "#34D399"),
    ({".mp4", ".mkv", ".mov", ".avi", ".webm"}, "video", "#F472B6"),
    ({".mp3", ".wav", ".flac", ".m4a", ".ogg"}, "music", "#A78BFA"),
    ({".zip", ".rar", ".7z", ".tar", ".gz"}, "folder", "#FBBF24"),
    ({".py", ".js", ".ts", ".cpp", ".h", ".c", ".cs", ".java", ".json", ".html", ".css"},
     "code", "#22D3EE"),
    ({".exe", ".msi", ".bat", ".cmd", ".ps1"}, "terminal", "#F87171"),
    ({".pdf", ".doc", ".docx", ".txt", ".md", ".xls", ".xlsx", ".ppt", ".pptx"}, "note", "#60A5FA"),
)


def create(ctx):
    return Shelf(ctx)


def kind_of(name: str):
    suffix = Path(str(name)).suffix.lower()
    for suffixes, icon, colour in KINDS:
        if suffix in suffixes:
            return icon, colour
    return "file", "#94A3B8"


class Shelf:
    def __init__(self, ctx) -> None:
        self.items = []
        self.page = 0
        self.selected = ""           # the path whose actions are showing
        self.confirm = Confirm()
        self.message = Note()
        self._load(ctx)

    # -- storage ---------------------------------------------------------
    def _path(self, ctx) -> Path:
        return ctx.notch.data_dir / "shelf.json"

    def _load(self, ctx) -> None:
        try:
            stored = json.loads(self._path(ctx).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(stored, list):
            self.items = [item for item in stored
                          if isinstance(item, dict) and item.get("path")][:LIMIT]

    def _save(self, ctx) -> None:
        try:
            path = self._path(ctx)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.items[:LIMIT], ensure_ascii=False, indent=1),
                            encoding="utf-8")
        except OSError:
            pass

    # -- the shelf itself -------------------------------------------------
    def add(self, ctx, paths) -> int:
        added = 0
        for raw in paths:
            path = Path(str(raw))
            try:
                if not path.exists() or path.is_dir():
                    continue
                size = path.stat().st_size
            except OSError:
                continue
            text = str(path)
            if any(item.get("path") == text for item in self.items):
                continue
            self.items.insert(0, {"path": text, "name": path.name, "size": size,
                                  "added": time.time()})
            added += 1
        # Over the limit, the oldest unpinned files make room.
        while len(self.items) > LIMIT:
            loose = [i for i, item in enumerate(self.items) if not item.get("pinned")]
            self.items.pop(loose[-1] if loose else -1)
        if added:
            self.page = 0
            self._save(ctx)
        return added

    def drop(self, ctx, paths) -> bool:
        """Files landed on the notch."""
        if self.add(ctx, paths):
            ctx.badge("shelf", "shelf")
            return True
        return False

    def _alive(self, ctx) -> list:
        alive = [item for item in self.items if Path(item.get("path", "")).exists()]
        if len(alive) != len(self.items):
            self.items = alive                 # gone from disk: forget it
            self._save(ctx)
        return alive

    def state(self, ctx) -> dict:
        alive = self._alive(ctx)
        order = sorted(range(len(alive)), key=lambda i: not alive[i].get("pinned"))
        files = []
        for index in order:
            item = alive[index]
            files.append({"index": index, "name": item.get("name", "?"), "path": item["path"],
                          "size": _size(item.get("size", 0)),
                          "meta": _meta(item.get("name", ""), item.get("size", 0)),
                          "pinned": bool(item.get("pinned")), "added": item.get("added", 0)})
            ctx.notch.draggable(f"shelf.pick:{index}", item["path"])
        count = len(files)
        total = sum(float(item.get("size") or 0) for item in alive)
        return {
            "rows": [{"files": files[i:i + COLUMNS]} for i in range(0, count, COLUMNS)],
            "files": files,
            "hint": f"{count} file{'s' if count != 1 else ''} \u00b7 {_size(total)}" if count else "",
            "empty": "" if count else "Drop a file on the notch and it waits here",
        }

    # -- drawing ----------------------------------------------------------
    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "shelf")
        data = self.state(ctx)
        files = data["files"]
        x, y, w, h = box.x, box.y, box.w, box.h
        actions = []
        if files:
            armed = self.confirm.armed("clear")
            actions = [("zip", "Zip all", "folder", "soft"),
                       ("clear", "Sure?" if armed else "Clear", "trash",
                        "danger" if armed else "soft")]
        subtitle = self.message.text or data["hint"] or "Files waiting to be dragged out"
        top = ui.header(box, "shelf", "Shelf", subtitle, actions)
        if not files:
            ui.empty(x, top, w, max(90.0, y + h - top), "download", data["empty"],
                     "Drag it back out into any app, or click to open it")
            return True

        pages = max(1, (len(files) + PER_PAGE - 1) // PER_PAGE)
        self.page = max(0, min(self.page, pages - 1))
        shown = files[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]
        tile_w = (w - (COLUMNS - 1) * 8) / COLUMNS
        tile_h = 76.0
        for slot, item in enumerate(shown):
            left = x + (slot % COLUMNS) * (tile_w + 8)
            at = top + (slot // COLUMNS) * (tile_h + 8)
            index = item["index"]
            chosen = item["path"] == self.selected
            ui.card(left, at, tile_w, tile_h, f"pick:{index}", active=chosen)
            icon, colour = kind_of(item["name"])
            cx = left + tile_w / 2
            if Path(item["path"]).suffix.lower() in IMAGES:
                canvas.image(item["path"], cx - 17, at + 7, 34, 34, 7)
            else:
                canvas.rrect(cx - 17, at + 7, 34, 34, 9, fade(colour, 0.18))
                ui.icon(icon, cx, at + 24, 18, colour)
            ui.label(item["name"], left + 6, at + 44, tile_w - 12, 15, 10, ui.text_color, "center")
            ui.label(item["meta"], left + 6, at + 59, tile_w - 12, 13, 8.5, ui.muted, "center")
            if item["pinned"]:
                ui.icon("pin", left + 11, at + 11, 11, ui.accent)
            ui.button(f"more:{index}", left + tile_w - 24, at + 4, 20, 18, kind="ghost")
            for dot in (-4.5, 0.0, 4.5):
                canvas.circle(left + tile_w - 14 + dot, at + 13, 1.5, ui.muted)

        bottom = top + 2 * (tile_h + 8)
        chosen = next((f for f in files if f["path"] == self.selected), None)
        if chosen is not None:
            index = chosen["index"]
            buttons = (("open", "Open", "external"), ("reveal", "Show in folder", "folder"),
                       ("path", "Copy path", "copy"),
                       ("pin", "Unpin" if chosen["pinned"] else "Pin", "pin"),
                       ("remove", "Remove", "close"))
            left = x
            for ident, label, icon in buttons:
                width = 40 + len(label) * 6.0
                ui.button(f"{ident}:{index}", left, bottom, width, 24, label, icon, size=9.5)
                left += width + 5
            ui.label(f"added {ago(chosen['added'])}", left + 4, bottom + 4, x + w - left - 4, 16,
                     9, ui.muted, "right")
        else:
            ui.caption("Click to open \u00b7 drag to move it out \u00b7 the dots for more", x,
                       bottom + 5, w - 100)
            ui.pager(x + w, bottom + 2, self.page, pages)
        return True

    def height(self, ctx, width: float) -> float:
        return 38 + 2 * 84 + 28 if self.items else 0

    # -- input --------------------------------------------------------------
    def wheel(self, ctx, direction: int) -> bool:
        pages = max(1, (len(self.items) + PER_PAGE - 1) // PER_PAGE)
        if pages <= 1:
            return False
        self.page = max(0, min(pages - 1, self.page - direction))
        self.selected = ""
        return True

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("shelf.")
        verb, _, argument = ident.partition(":")
        if verb != "clear":
            self.confirm.reset()
        if verb == "clear":
            if self.confirm.press("clear"):
                kept = [item for item in self.items if item.get("pinned")]
                self.items = kept
                self.selected = ""
                self.message.say("Pinned files were kept" if kept else "Shelf cleared")
                self._save(ctx)
            return True
        if verb == "zip":
            self._zip(ctx)
            return True
        if verb == "page":
            self.page += 1 if argument == "1" else -1
            return True
        if not argument.isdigit():
            return False
        index = int(argument)
        if not 0 <= index < len(self.items):
            return True
        item = self.items[index]
        if verb == "pick" or verb == "open":
            _open(item["path"])
        elif verb == "more":
            self.selected = "" if self.selected == item["path"] else item["path"]
        elif verb == "reveal":
            _reveal(item["path"])
        elif verb == "path":
            self.message.say("Path copied" if apps._set_clipboard(item["path"])
                             else "Could not copy")
        elif verb == "pin":
            item["pinned"] = not item.get("pinned")
            self._save(ctx)
        elif verb == "remove":
            self.items.pop(index)
            self.selected = ""
            self._save(ctx)
        else:
            return False
        return True

    def _zip(self, ctx) -> None:
        """Every file on the shelf in one archive, which lands on the shelf too."""
        folder = ctx.notch.data_dir / "shelf-export"
        target = folder / f"shelf-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        used = set()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
                for item in self._alive(ctx):
                    path = Path(item["path"])
                    name, number = path.name, 1
                    while name.lower() in used:
                        number += 1
                        name = f"{path.stem} ({number}){path.suffix}"
                    used.add(name.lower())
                    bundle.write(path, name)
        except (OSError, ValueError, zipfile.BadZipFile):
            target.unlink(missing_ok=True)
            self.message.say("Could not make the zip")
            return
        self.add(ctx, [target])
        self.message.say(f"{target.name} is on the shelf")


def _open(path: str) -> None:
    try:
        os.startfile(path)                      # noqa: S606 - Windows shell open
    except (OSError, AttributeError):
        pass


def _reveal(path: str) -> None:
    try:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    except OSError:
        pass


def _meta(name: str, value) -> str:
    suffix = Path(str(name)).suffix.lstrip(".").upper()[:5]
    size = _size(value)
    return f"{suffix} \u00b7 {size}" if suffix else size


def _size(value) -> str:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return ""
