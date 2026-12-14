"""
Windows notifications -> echo's notification centre (so they appear in the notch).

Uses WinRT's UserNotificationListener. Windows asks the user for permission the
first time; unpackaged desktop apps are not always granted it, and when they are
refused `last_error` says so. Untested on a real Windows machine in this build.
"""
from __future__ import annotations

import asyncio
import sys
import threading

from core.notify import NotificationCenter


class WindowsNotifications:
    def __init__(self, center: NotificationCenter, poll_seconds: float = 2.0) -> None:
        self.center, self.poll = center, poll_seconds
        self.running = False
        self.last_error = ""
        self._seen: set[int] = set()
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        if sys.platform != "win32":
            self.last_error = "إشعارات ويندوز بتشتغل على ويندوز بس"
            return False
        try:
            from winrt.windows.ui.notifications.management import UserNotificationListener  # noqa: F401
        except Exception:
            self.last_error = "حزمة winrt-Windows.UI.Notifications.Management مش متسطبة"
            return False
        self.running = True
        self._thread = threading.Thread(target=lambda: asyncio.run(self._loop()), name="echo-winnotes", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self.running = False

    async def _loop(self) -> None:
        try:
            from winrt.windows.ui.notifications import KnownNotificationBindings, NotificationKinds
            from winrt.windows.ui.notifications.management import (
                UserNotificationListener, UserNotificationListenerAccessStatus)
            listener = UserNotificationListener.current
            if await listener.request_access_async() != UserNotificationListenerAccessStatus.ALLOWED:
                self.last_error = "ويندوز رفض إذن قراءة الإشعارات"
                self.running = False
                return
            first = True
            while self.running:
                items = await listener.get_notifications_async(NotificationKinds.TOAST)
                for note in items:
                    if note.id in self._seen:
                        continue
                    self._seen.add(note.id)
                    if first:
                        continue                              # do not replay what was already on screen
                    binding = note.notification.visual.get_binding(KnownNotificationBindings.toast_generic)
                    texts = [t.text for t in binding.get_text_elements()] if binding else []
                    app = note.app_info.display_info.display_name if note.app_info else "Windows"
                    self.center.post(app, texts[0] if texts else "", " ".join(texts[1:]))
                first = False
                await asyncio.sleep(self.poll)
        except Exception as error:
            self.last_error = f"{type(error).__name__}: {error}"
            self.running = False
