"""What can be taken back: one line per step that changed something.

``data/undo.jsonl`` keeps the step and its inverse; deleted and overwritten
files wait in ``data/trash`` and ``data/backups/undo``. All three are guarded
folders: a step may not edit them to smuggle in a different inverse.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path

NAME = "undo.jsonl"
KEEP = 200
KEEP_DAYS = 14
MAX_BACKUP = 5 * 1024 * 1024
SKIP = ("history.", "provider.")
_lock = threading.Lock()


def new_id() -> str:
    return f"{int(time.time() * 1000):x}{uuid.uuid4().hex[:4]}"


class Journal:
    def __init__(self, data_dir) -> None:
        self.data = Path(data_dir)
        self.path = self.data / NAME

    def _rows(self) -> list:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        rows = []
        for line in lines:
            try:
                row = json.loads(line)
                if isinstance(row, dict) and row.get("id"):
                    rows.append(row)
            except ValueError:
                continue
        return rows

    def _write(self, rows: list) -> None:
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows[-KEEP:]),
                            encoding="utf-8")
            temp.replace(self.path)
        except (OSError, TypeError):
            pass

    def record(self, cap: str, params: dict, ok: bool, via: str, inverse=None) -> str:
        if cap.startswith(SKIP) or via == "undo":
            return ""
        ident = new_id()
        with _lock:
            self._write(self._rows() + [{"id": ident, "at": time.time(), "cap": cap,
                                         "params": params, "ok": bool(ok), "via": via,
                                         "inverse": inverse if ok else None}])
        return ident

    def recent(self, count=10) -> list:
        try:
            count = max(1, min(50, int(count)))
        except (TypeError, ValueError):
            count = 10
        return list(reversed(self._rows()[-count:]))

    def undoable(self, ident="") -> dict | None:
        for row in reversed(self._rows()):
            if ident and row["id"] != ident:
                continue
            if row.get("inverse") and not row.get("undone"):
                return row
            if ident:
                return None
        return None

    def repeatable(self, ident="") -> dict | None:
        for row in reversed(self._rows()):
            if ident and row["id"] != ident:
                continue
            return row
        return None

    def owes(self, cap: str, params: dict) -> bool:
        """Whether exactly this call is a pending undo."""
        return any(row.get("inverse") == {"cap": cap, "params": params} and not row.get("undone")
                   for row in self._rows())

    def mark_undone(self, ident: str) -> None:
        with _lock:
            rows = self._rows()
            for row in rows:
                if row["id"] == ident:
                    row["undone"] = True
            self._write(rows)

    # -- where the old content waits ---------------------------------------
    def backup(self, path: Path) -> str:
        """Copy a file that is about to change; "" when it is too big to keep."""
        try:
            if not path.is_file() or path.stat().st_size > MAX_BACKUP:
                return ""
            folder = self.data / "backups" / "undo" / new_id()
            folder.mkdir(parents=True, exist_ok=True)
            return str(shutil.copy2(path, folder / path.name))
        except OSError:
            return ""

    def trash(self, path: Path) -> str:
        """Move a file or folder into data/trash and return where it is now."""
        self.purge()
        folder = self.data / "trash" / new_id()
        folder.mkdir(parents=True, exist_ok=True)
        return str(shutil.move(str(path), str(folder / path.name)))

    def purge(self) -> None:
        limit = (time.time() - KEEP_DAYS * 86400) * 1000
        for base in (self.data / "trash", self.data / "backups" / "undo"):
            if not base.is_dir():
                continue
            for folder in base.iterdir():
                try:
                    if int(folder.name[:-4], 16) < limit:
                        shutil.rmtree(folder, ignore_errors=True)
                except ValueError:
                    continue

    def holds(self, path) -> bool:
        """Whether a path is something this journal itself put aside."""
        try:
            target = Path(path).resolve()
            return any(target.is_relative_to((self.data / part).resolve())
                       for part in ("trash", "backups/undo"))
        except OSError:
            return False
