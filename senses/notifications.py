"""
notifications.py - Windows' notification listener, so the notch shows what any app says.

The only supported way to read other apps' notifications is the User Notification
Listener (Windows.UI.Notifications.Management). It is a capability, not a plain
API: Windows grants it to an app that has package identity, so an echo installed
by setup.exe can be told "allowed" and still be handed an empty list forever.
Nothing here pretends otherwise - `state` says what really happened and
`status_line` is the one sentence the notch shows.

States
    off        not Windows
    missing    the winrt package is not installed
    denied     the person, or Windows, refused
    asking     the prompt was closed without an answer; it can be asked again
    listening  access allowed and the list is being read
    quiet      allowed, but Windows has sent nothing since we started
    failed     the listener stopped with an error

Reading and posting are split from the WinRT calls (`read`, `drain`,
`poll_once`), so the whole path is tested with a fake listener and no Windows.
"""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from core.notify import NotificationCenter

OFF = "off"
MISSING = "missing"
DENIED = "denied"
ASKING = "asking"
LISTENING = "listening"
QUIET = "quiet"
FAILED = "failed"

MESSAGES = {
    OFF: "إشعارات ويندوز بتشتغل على ويندوز بس",
    MISSING: "حزمة winrt مش متسطبة",
    DENIED: "ويندوز رفض إذن قراءة الإشعارات",
    ASKING: "لسه مستني إذن قراءة الإشعارات",
    LISTENING: "بسمع إشعارات ويندوز",
    QUIET: "مسموح لي أقرا الإشعارات، بس مفيش إشعار وصل لحد دلوقتي",
    FAILED: "مقدرتش أقرا إشعارات ويندوز",
}

NO_IDENTITY = "no-identity"  # not a state: the line for "allowed, quiet, and no package identity"

MESSAGES[NO_IDENTITY] = "مفيش هوية حزمة، فمفيش إشعارات هتوصل"

QUIET_AFTER = 90.0          # seconds of "allowed but nothing arrived" before we say so
MAX_REMEMBERED = 400        # ids we have already read, so a restart does not replay the centre


def package_identity() -> str:
    """The package full name when this process runs with package identity, else "".

    Windows only hands the notification listener to a process that has identity, which
    a sparse MSIX gives it. GetCurrentPackageFullName is the cheap, documented way to
    ask, and it answers APPMODEL_ERROR_NO_PACKAGE (15700) when there is none.
    """
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        call = kernel32.GetCurrentPackageFullName
        call.argtypes = [ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
        call.restype = wintypes.LONG
        length = wintypes.UINT(0)
        if call(ctypes.byref(length), None) != 122:        # ERROR_INSUFFICIENT_BUFFER
            return ""                                       # 15700: no package
        name = ctypes.create_unicode_buffer(length.value)
        if call(ctypes.byref(length), name) != 0:
            return ""
        return name.value
    except Exception:
        return ""


async def _probe_async() -> dict:
    from winrt.windows.ui.notifications import NotificationKinds
    from winrt.windows.ui.notifications.management import (
        UserNotificationListener, UserNotificationListenerAccessStatus)
    listener = UserNotificationListener.current
    status = listener.get_access_status()
    items = []
    if status == UserNotificationListenerAccessStatus.ALLOWED:
        items = await listener.get_notifications_async(NotificationKinds.TOAST)
    return {"access": str(status).lower(), "count": len(items or [])}


def probe() -> dict:
    """What the listener can see right now - read only, it never asks for permission again."""
    facts = {"platform": sys.platform, "identity": package_identity(),
             "package": WindowsNotifications.available(), "access": "unknown", "count": 0, "error": ""}
    if sys.platform != "win32":
        facts["error"] = "not Windows"
        return facts
    try:
        facts.update(asyncio.run(_probe_async()))
    except Exception as error:
        facts["error"] = f"{type(error).__name__}: {error}"
    return facts


def identity_report() -> list[str]:
    """The lines `py main.py --identity` prints: what this process really has, and what it can see."""
    facts = probe()
    lines = [f"platform: {facts['platform']}",
             f"package identity: {facts['identity'] or 'none'}",
             f"winrt notification package: {'installed' if facts['package'] else 'missing'}",
             f"listener access: {facts['access']}",
             f"notifications the listener can see: {facts['count']}"]
    if facts["error"]:
        lines.append(f"error: {facts['error']}")
    return lines


class WindowsNotifications:
    """Reads the Windows notification centre on a background thread and posts what is new."""

    def __init__(self, center: NotificationCenter, poll_seconds: float = 2.0, ask: bool = True) -> None:
        self.center = center
        self.poll = max(0.5, float(poll_seconds))
        self.ask = ask
        self.state = OFF
        self.message = ""                  # the technical detail, when there is one
        self.last_error = ""               # older callers read this
        self.running = False
        self.seen = 0                      # notifications read since we started
        self.identity = ""                 # package full name, when Windows gave us one
        self._ids: list[str] = []
        self._wake_loop: asyncio.AbstractEventLoop | None = None
        self._wake_event: asyncio.Event | None = None
        self.errors = 0                    # consecutive failed passes, shown nowhere but the log
        self._thread: threading.Thread | None = None
        self._allowed_at = 0.0

    # -- lifecycle -------------------------------------------------------------
    def start(self) -> bool:
        """Begin listening. False means nothing will arrive, and `state` says why."""
        if sys.platform != "win32":
            self._set(OFF)
            return False
        if not self.available():
            self._set(MISSING)
            return False
        self.identity = package_identity()
        self._save_identity()
        self.running = True
        self._allowed_at = time.time()
        self._thread = threading.Thread(target=self._run, name="echo-winnotes", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self.running = False
        self.poke()

    def restart(self) -> bool:
        """Try again after the person changed the permission in Windows settings (no echo restart needed)."""
        if self._thread is not None and self._thread.is_alive() and self.running:
            self.poke()
            return True
        self.state, self.message, self.seen = OFF, "", 0
        self._ids.clear()
        return self.start()

    def poke(self) -> None:
        """Read the notification centre now (Windows raised an event, or the panel was opened)."""
        loop, event = self._wake_loop, self._wake_event
        if loop is not None and event is not None:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass

    @staticmethod
    def open_windows_settings() -> bool:
        """Open Settings > Privacy > Notifications, where the permission lives."""
        if sys.platform != "win32":
            return False
        try:
            import os
            os.startfile("ms-settings:privacy-notifications")        # noqa: S606 - a fixed system URI
            return True
        except Exception:
            return False

    @staticmethod
    def available() -> bool:
        """Is the WinRT package that holds the listener installed?"""
        try:
            import winrt.windows.ui.notifications.management  # noqa: F401
        except Exception:
            return False
        return True

    def status_line(self) -> str:
        """One short sentence for the notch, whatever state we are in."""
        if self.state == LISTENING and self.seen:
            return MESSAGES[LISTENING]
        if self.state == QUIET and not self.identity:
            return MESSAGES[NO_IDENTITY]      # allowed and silent: say the likeliest reason
        return MESSAGES.get(self.state, MESSAGES[FAILED])

    def _save_identity(self) -> None:
        """Leave the proof where a windowed app can be checked: data/identity.txt next to the notifications."""
        try:
            path = Path(self.center.path).parent / "identity.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join([
                f"when: {time.strftime('%Y-%m-%d %H:%M:%S')}",
                f"platform: {sys.platform}",
                f"package identity: {self.identity or 'none'}",
                f"winrt notification package: {'installed' if self.available() else 'missing'}",
            ]) + "\n", encoding="utf-8")
        except Exception:
            pass

    def _set(self, state: str, message: str = "") -> None:
        self.state = state
        if message:
            self.message = message
            self.last_error = message
        if state in (OFF, MISSING, DENIED, ASKING, FAILED):
            self.running = False

    # -- reading one notification ---------------------------------------------
    @classmethod
    def read(cls, note: Any, binding: Any = None) -> dict[str, str] | None:
        """One UserNotification -> {"app", "title", "body"}, or None when there is nothing to show."""
        app = "Windows"
        try:
            if note.app_info and note.app_info.display_info:
                app = str(note.app_info.display_info.display_name or app)
        except Exception:
            pass
        texts: list[str] = []
        try:
            visual = note.notification.visual
            view = visual.get_binding(binding) if binding is not None else visual.get_binding()
            if view is not None:
                texts = [str(element.text or "") for element in view.get_text_elements()]
        except Exception:
            texts = []
        texts = [text.strip() for text in texts if text and text.strip()]
        if not texts:
            return None
        return {"app": app or "Windows", "title": texts[0], "body": " ".join(texts[1:])}

    @staticmethod
    def note_key(note: Any) -> str:
        """A stable identity for one notification.

        Windows numbers notifications per app, not globally, so two apps can both have id 7. The old
        code remembered the bare number, which silently swallowed the second app's notification.
        """
        app = ""
        try:
            app = str(note.app_info.app_user_model_id or "")
        except Exception:
            pass
        created = ""
        try:
            created = str(note.creation_time)
        except Exception:
            pass
        return f"{app}|{int(note.id)}|{created}"

    def drain(self, items: Any, binding: Any = None, first: bool = False) -> list[dict[str, str]]:
        """The notifications in `items` we have not read yet, oldest first.

        On the first pass everything already sitting in the notification centre is
        marked as read and nothing is shown: those were on screen before echo woke up.
        """
        fresh: list[dict[str, str]] = []
        for note in items or []:
            try:
                key = self.note_key(note)
            except Exception:
                continue
            if key in self._ids:
                continue
            self._ids.append(key)
            del self._ids[:-MAX_REMEMBERED]
            if first:
                continue
            parsed = self.read(note, binding)
            if parsed:
                fresh.append(parsed)
        return fresh

    def post(self, items: list[dict[str, str]]) -> int:
        """Hand new notifications to the centre, which the notch draws. Returns how many."""
        for item in items:
            self.center.post(item["app"], item["title"], item["body"])
            self.seen += 1
        if items and self.state == QUIET:
            self.state = LISTENING
        return len(items)

    async def poll_once(self, fetch: Callable[[], Any], binding: Any = None, first: bool = False) -> int:
        """One pass over the notification centre. `fetch` is awaited, so tests can fake it."""
        items = await fetch()
        posted = self.post(self.drain(items, binding, first=first))
        if not self.seen and time.time() - self._allowed_at > QUIET_AFTER:
            self.state = QUIET
        return posted

    # -- the thread ------------------------------------------------------------
    def _run(self) -> None:
        try:
            asyncio.run(self._loop())
        except Exception as error:                    # a listener thread must never take the app down
            self._set(FAILED, f"{type(error).__name__}: {error}")

    async def _loop(self) -> None:
        try:
            from winrt.windows.ui.notifications import KnownNotificationBindings, NotificationKinds
            from winrt.windows.ui.notifications.management import (
                UserNotificationListener, UserNotificationListenerAccessStatus)
        except Exception as error:
            self._set(MISSING, f"{type(error).__name__}: {error}")
            return
        self._wake_loop = asyncio.get_running_loop()
        self._wake_event = asyncio.Event()
        try:
            listener = UserNotificationListener.current
            status = listener.get_access_status()
            if status != UserNotificationListenerAccessStatus.ALLOWED and self.ask:
                status = await listener.request_access_async()
            if status == UserNotificationListenerAccessStatus.DENIED:
                self._set(DENIED)
                return
            if status != UserNotificationListenerAccessStatus.ALLOWED:
                self._set(ASKING)
                return
            self._set(LISTENING)
            try:                                   # an event beats polling: the notch reacts at once
                listener.add_notification_changed(lambda *_: self.poke())
            except Exception:
                pass                               # polling below still works without it
            first = True
            while self.running:
                try:
                    await self.poll_once(
                        lambda: listener.get_notifications_async(NotificationKinds.TOAST),
                        KnownNotificationBindings.toast_generic, first=first)
                    first, self.errors = False, 0
                except asyncio.CancelledError:
                    raise
                except Exception as error:         # one bad read is not the end: back off, and give up only if it persists
                    self.errors += 1
                    self.last_error = f"{type(error).__name__}: {error}"
                    if self.errors >= 5:
                        self._set(FAILED, self.last_error)
                        return
                self._wake_event.clear()
                try:
                    await asyncio.wait_for(self._wake_event.wait(),
                                           self.poll * (1 + min(self.errors, 4)) + (3.0 if self.state == LISTENING else 0.0))
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self._set(FAILED, f"{type(error).__name__}: {error}")
