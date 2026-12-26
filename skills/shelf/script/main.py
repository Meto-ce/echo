"""Shelf: drop a file on the notch and it waits there.

Anything dragged onto the notch parks here; drag it back out onto any app that
takes dropped files, or click it to open. The shelf survives a restart.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

LIMIT = 20


def create(ctx):
    return Shelf(ctx)


class Shelf:
    def __init__(self, ctx) -> None:
        self.items = []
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
        self.items = self.items[:LIMIT]
        if added:
            self._save(ctx)
        return added

    def drop(self, ctx, paths) -> bool:
        """Files landed on the notch."""
        if self.add(ctx, paths):
            ctx.badge("shelf", "shelf")
            return True
        return False

    def state(self, ctx) -> dict:
        rows = []
        alive = []
        for item in self.items:
            if not Path(item.get("path", "")).exists():
                continue                       # gone from disk: forget it
            index = len(alive)
            alive.append(item)
            file_state = {"index": index, "name": item.get("name", "?"),
                          "size": _size(item.get("size", 0)),
                          "meta": _meta(item.get("name", ""), item.get("size", 0))}
            ctx.notch.draggable(f"shelf.pick:{index}", item["path"])
            if not rows or len(rows[-1]) >= 4:
                rows.append([])
            rows[-1].append(file_state)
        if len(alive) != len(self.items):
            self.items = alive
            self._save(ctx)
        count = len(alive)
        return {
            "rows": [{"files": row} for row in rows],
            "hint": f"{count} file{'s' if count != 1 else ''}" if count else "",
            "empty": "" if count else "Drop a file on the notch and it waits here",
        }

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("shelf.")
        verb, _, argument = ident.partition(":")
        if verb == "pick" and argument.isdigit():
            index = int(argument)
            if 0 <= index < len(self.items):
                _open(self.items[index]["path"])
            return True
        if verb == "remove" and argument.isdigit():
            index = int(argument)
            if 0 <= index < len(self.items):
                self.items.pop(index)
                self._save(ctx)
            return True
        if verb == "clear":
            self.items = []
            self._save(ctx)
            return True
        return False


def _open(path: str) -> None:
    try:
        os.startfile(path)                      # noqa: S606 - Windows shell open
    except (OSError, AttributeError):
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
