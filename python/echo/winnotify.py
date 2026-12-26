"""Read Windows' own notification database.

Every toast Windows shows is stored in ``wpndatabase.db`` under the user's
AppData. The file is held open by Windows, so it is copied first and the copy is
opened read-only: nothing here writes to Windows and nothing is deleted.

What comes out is a plain list of dicts - app, title, body, time - which the
notification centre turns into cards.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

_IS_WINDOWS = sys.platform.startswith("win")

_TEXT = re.compile(r"<text[^>]*>(.*?)</text>", re.S)
_TAG = re.compile(r"<[^>]+>")

# Apps whose notifications can carry a quick reply.
CHAT_APPS = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "discord": "Discord",
    "messenger": "Messenger",
    "teams": "Teams",
    "slack": "Slack",
    "signal": "Signal",
    "instagram": "Instagram",
    "viber": "Viber",
}


def database_path() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    path = Path(base) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"
    return path if path.is_file() else None


def pretty_app(primary_id: str) -> str:
    """'5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App' -> 'Whatsapp Desktop'."""
    if not primary_id:
        return ""
    name = primary_id.split("!")[0]
    if "_" in name:
        name = name.rsplit("_", 1)[0]
    if "." in name:
        name = name.split(".", 1)[1]
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return name.replace("_", " ").strip()


def app_key(primary_id: str) -> str:
    """Lowercase key used to match a chat app."""
    return pretty_app(primary_id).lower().replace(" ", "")


def filetime_to_epoch(value) -> float:
    try:
        ticks = int(value)
    except (TypeError, ValueError):
        return time.time()
    if ticks <= 0:
        return time.time()
    try:
        return (datetime(1601, 1, 1) + timedelta(microseconds=ticks / 10)).timestamp()
    except (OverflowError, OSError):
        return time.time()


def _decode(payload) -> str:
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, (bytes, bytearray)):
        return ""
    for encoding in ("utf-8", "utf-16-le", "utf-16"):
        try:
            text = payload.decode(encoding, "ignore")
        except (UnicodeDecodeError, ValueError):
            continue
        if "<" in text:
            return text
    return ""


def texts_of(xml: str) -> list:
    out = []
    for chunk in _TEXT.findall(xml or ""):
        clean = html.unescape(_TAG.sub("", chunk)).strip()
        if clean:
            out.append(clean)
    return out


class Reader:
    """Polls the database on its own thread and reports notifications it has not seen."""

    def __init__(self, on_item, interval: float = 4.0, limit: int = 40) -> None:
        self.on_item = on_item
        self.interval = interval
        self.limit = limit
        self.seen: dict = {}
        self.error = ""
        self._stop = threading.Event()
        self._thread = None
        self._started = 0.0

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        if self._thread or not _IS_WINDOWS:
            return
        self._started = time.time()
        self._thread = threading.Thread(target=self._run, name="win-notifications", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                for item in self.poll():
                    self.on_item(item)
            except Exception as exc:  # noqa: BLE001 - a reader must never take the notch down
                self.error = f"{type(exc).__name__}: {exc}"
            self._stop.wait(self.interval)

    # -- reading ---------------------------------------------------------
    def poll(self) -> list:
        path = database_path()
        if path is None:
            self.error = "notification database not found"
            return []
        handle = tempfile.NamedTemporaryFile(prefix="echo-wpn-", suffix=".db", delete=False)
        handle.close()
        copy = Path(handle.name)
        try:
            shutil.copy2(path, copy)
        except OSError as exc:
            self.error = f"copy failed: {exc}"
            copy.unlink(missing_ok=True)
            return []
        rows = []
        try:
            connection = sqlite3.connect(f"file:{copy}?mode=ro", uri=True, timeout=2)
            try:
                cursor = connection.cursor()
                cursor.execute(
                    "SELECT n.Id, n.Payload, n.ArrivalTime, h.PrimaryId "
                    "FROM Notification n LEFT JOIN NotificationHandler h ON n.HandlerId = h.Id "
                    "ORDER BY n.ArrivalTime DESC LIMIT ?", (self.limit,))
                rows = cursor.fetchall()
            finally:
                connection.close()
        except sqlite3.Error as exc:
            self.error = f"read failed: {exc}"
        finally:
            copy.unlink(missing_ok=True)

        fresh = []
        for ident, payload, arrival, primary in rows:
            key = str(ident)
            if key in self.seen:
                continue
            self.seen[key] = time.time()
            xml = _decode(payload)
            parts = texts_of(xml)
            if not parts:
                continue
            app = pretty_app(primary or "") or "Windows"
            if app.lower().startswith("echo"):
                continue
            if filetime_to_epoch(arrival) < self._started - 5:
                # Only what arrived while the notch was running: an old pile of
                # history would flood the centre on the first launch.
                continue
            fresh.append({
                "external_id": key,
                "app": app,
                "title": parts[0],
                "body": parts[1] if len(parts) > 1 else "",
                "time": filetime_to_epoch(arrival),
                "chat": app_key(primary or ""),
                "chat_app": CHAT_APPS.get(app_key(primary or ""), ""),
            })
        if len(self.seen) > 800:
            self.seen = dict(list(self.seen.items())[-400:])
        return fresh
