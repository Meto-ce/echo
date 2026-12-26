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
from datetime import datetime, timedelta, timezone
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
    """Locate the current user's Windows toast database, including redirected profiles."""
    bases = [os.environ.get("LOCALAPPDATA")]
    profile = os.environ.get("USERPROFILE")
    if profile:
        bases.append(str(Path(profile) / "AppData" / "Local"))
    for base in bases:
        if not base:
            continue
        path = Path(base) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"
        if path.is_file():
            return path
    return None


def pretty_app(primary_id: str) -> str:
    """Turn a Windows AUMID into a readable, stable application name."""
    if not primary_id:
        return ""
    name = primary_id.split("!")[0]
    if "_" in name:
        name = name.rsplit("_", 1)[0]
    if "." in name:
        name = name.split(".", 1)[1]
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    for suffix in ("desktop", "application", "forwindows"):
        if key.endswith(suffix):
            key = key[:-len(suffix)]
    friendly = {
        "whatsapp": "WhatsApp", "telegram": "Telegram", "discord": "Discord",
        "messenger": "Messenger", "teams": "Microsoft Teams", "microsoftteams": "Microsoft Teams",
        "slack": "Slack", "signal": "Signal", "instagram": "Instagram",
        "viber": "Viber", "outlook": "Outlook", "gmail": "Gmail",
        "chrome": "Google Chrome", "googlechrome": "Google Chrome",
        "microsoftedge": "Microsoft Edge", "spotify": "Spotify", "github": "GitHub",
    }
    if key in friendly:
        return friendly[key]
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return name.replace("_", " ").strip()


def app_key(primary_id: str) -> str:
    """Canonical lowercase key used to match chat-capable applications."""
    value = re.sub(r"[^a-z0-9]", "", pretty_app(primary_id).lower())
    aliases = {"microsoftteams": "teams", "whatsappdesktop": "whatsapp"}
    return aliases.get(value, value)


def filetime_to_epoch(value) -> float:
    try:
        ticks = int(value)
    except (TypeError, ValueError):
        return time.time()
    if ticks <= 0:
        return time.time()
    try:
        # FILETIME counts from 1601 in UTC. Building the datetime without a
        # timezone and calling .timestamp() reads it as local time, which puts
        # every notification hours into the past on any machine not on UTC.
        return (datetime(1601, 1, 1, tzinfo=timezone.utc)
                + timedelta(microseconds=ticks / 10)).timestamp()
    except (OverflowError, OSError):
        return time.time()


def _decode(payload) -> str:
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        return ""
    raw = bytes(payload)
    # Toast payloads are normally UTF-8 XML; some Windows builds store UTF-16.
    encodings = ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be")
    for encoding in encodings:
        try:
            decoded = raw.decode(encoding, "ignore").replace("\x00", "")
        except (UnicodeDecodeError, ValueError):
            continue
        if "<" in decoded and ">" in decoded:
            return decoded
    return ""


def texts_of(xml: str) -> list:
    """Extract visible ToastGeneric text, tolerating namespaces and XML entities."""
    source = xml or ""
    out = []
    for chunk in _TEXT.findall(source):
        clean = html.unescape(_TAG.sub("", chunk)).strip()
        if clean:
            out.append(clean)
    if out:
        return out
    # A few payload variants encode text tags with a namespace or unusual casing.
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(source)
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1].lower() == "text":
                value = "".join(node.itertext()).strip()
                if value:
                    out.append(value)
    except (ET.ParseError, ValueError):
        pass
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
            self.error = "Windows notification database not found (wpndatabase.db)"
            return []
        handle = tempfile.NamedTemporaryFile(prefix="echo-wpn-", suffix=".db", delete=False)
        handle.close()
        copy = Path(handle.name)
        source = target = None
        rows = []
        try:
            source_uri = path.resolve().as_uri() + "?mode=ro"
            source = sqlite3.connect(source_uri, uri=True, timeout=6)
            target = sqlite3.connect(str(copy), timeout=6)
            # SQLite backup includes committed WAL pages. If Windows holds a lock,
            # retry a snapshot copy rather than silently abandoning notifications.
            try:
                source.backup(target, pages=64, sleep=0.08)
            except sqlite3.Error:
                target.close()
                target = None
                shutil.copy2(path, copy)
                wal = Path(str(path) + "-wal")
                if wal.is_file() and wal.stat().st_size:
                    shutil.copy2(wal, Path(str(copy) + "-wal"))
                target = sqlite3.connect(str(copy), timeout=4)

            tables = {row[0].lower(): row[0] for row in
                      target.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            notification_table = tables.get("notification")
            handler_table = tables.get("notificationhandler")
            if not notification_table:
                raise sqlite3.OperationalError("Notification table not found; database schema changed")
            columns = {row[1].lower(): row[1] for row in
                       target.execute(f'PRAGMA table_info("{notification_table}")')}
            required = ("id", "payload", "arrivaltime")
            if any(name not in columns for name in required):
                raise sqlite3.OperationalError("Notification table is missing required columns")
            id_col, payload_col, arrival_col = (columns[name] for name in required)
            if handler_table:
                hcols = {row[1].lower(): row[1] for row in
                         target.execute(f'PRAGMA table_info("{handler_table}")')}
            else:
                hcols = {}
            if "handlerid" in columns and "id" in hcols and "primaryid" in hcols:
                sql = (f'SELECT n."{id_col}", n."{payload_col}", n."{arrival_col}", '
                       f'h."{hcols["primaryid"]}" FROM "{notification_table}" n '
                       f'LEFT JOIN "{handler_table}" h ON n."{columns["handlerid"]}" = h."{hcols["id"]}" '
                       f'ORDER BY n."{arrival_col}" DESC LIMIT ?')
            else:
                sql = (f'SELECT "{id_col}", "{payload_col}", "{arrival_col}", NULL '
                       f'FROM "{notification_table}" ORDER BY "{arrival_col}" DESC LIMIT ?')
            rows = target.execute(sql, (self.limit,)).fetchall()
            self.error = ""
        except (OSError, sqlite3.Error) as exc:
            self.error = f"read failed: {type(exc).__name__}: {exc}"
        finally:
            if target is not None:
                target.close()
            if source is not None:
                source.close()
            copy.unlink(missing_ok=True)
            Path(str(copy) + "-wal").unlink(missing_ok=True)
            Path(str(copy) + "-shm").unlink(missing_ok=True)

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
            stamp = filetime_to_epoch(arrival)
            if stamp < self._started - 8:
                # Avoid replaying old history, but allow a little clock skew.
                continue
            fresh.append({
                "external_id": key,
                "app": app,
                "title": parts[0],
                "body": parts[1] if len(parts) > 1 else "",
                "time": stamp,
                "chat": app_key(primary or ""),
                "chat_app": CHAT_APPS.get(app_key(primary or ""), ""),
            })
        if len(self.seen) > 800:
            self.seen = dict(list(self.seen.items())[-400:])
        return fresh
