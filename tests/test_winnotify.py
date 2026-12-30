import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import winnotify
from echo.canvas import Canvas, app_icon, icon


class WindowsNotificationReaderTests(unittest.TestCase):
    def test_reads_toast_payload_from_database_snapshot(self):
        # ignore_cleanup_errors: on Windows the read-only connection can hold the
        # database for a moment after it closes, and removing the folder would
        # then raise on a file the reader is already done with. The reader's own
        # copy is removed in its finally block; this only tolerates the OS lag.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            base = Path(folder)
            db = base / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"
            db.parent.mkdir(parents=True)
            connection = sqlite3.connect(db)
            connection.executescript(
                "CREATE TABLE Notification (Id INTEGER PRIMARY KEY, HandlerId INTEGER, Payload BLOB, ArrivalTime INTEGER);"
                "CREATE TABLE NotificationHandler (Id INTEGER PRIMARY KEY, PrimaryId TEXT);"
            )
            connection.execute(
                "INSERT INTO NotificationHandler VALUES (?, ?)",
                (1, "WhatsApp.WhatsAppDesktop_abc!App"),
            )
            filetime = int((time.time() + 11644473600) * 10_000_000)
            payload = (
                b"<toast><visual><binding template='ToastGeneric'>"
                b"<text>New message</text><text>Hello from test</text>"
                b"</binding></visual></toast>"
            )
            connection.execute(
                "INSERT INTO Notification VALUES (?, ?, ?, ?)",
                (42, 1, payload, filetime),
            )
            connection.commit()
            connection.close()

            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = str(base)
            try:
                reader = winnotify.Reader(lambda _item: None)
                reader._started = time.time() - 5
                items = reader.poll()
                self.assertEqual(reader.error, "")
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["app"], "WhatsApp")
                self.assertEqual(items[0]["title"], "New message")
                self.assertEqual(items[0]["body"], "Hello from test")
                self.assertEqual(items[0]["external_id"], "42")
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_xml_text_is_unescaped(self):
        self.assertEqual(
            winnotify.texts_of("<toast><text>A &amp; B</text><text>Next</text></toast>"),
            ["A & B", "Next"],
        )


class IconSetTests(unittest.TestCase):
    def test_common_app_and_system_icons_render_vector_operations(self):
        canvas = Canvas()
        for name in ("wifi", "bluetooth", "battery", "cpu", "memory", "disk",
                     "shield", "moon", "power", "trash", "monitor", "users",
                     "phone", "gamepad", "calendar", "download", "upload"):
            icon(canvas, name, 20, 20, 24, "#ffffff")
        app_icon(canvas, "WhatsApp", 20, 20, 28)
        app_icon(canvas, "Telegram", 20, 20, 28)
        self.assertGreater(len(canvas.ops), 20)     # one path per icon now
        self.assertTrue(all(op[0] in {"circle", "ring", "line", "rect", "rrect",
                                      "srect", "tri", "text", "path"} for op in canvas.ops))


if __name__ == "__main__":
    unittest.main()
