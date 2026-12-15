"""The Windows notification listener, driven by a fake listener: arrival, dedupe, denied, missing package."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from core.bus import NOTIFY, Bus
from core.notify import NotificationCenter
from senses import notifications as wn


class FakeText:
    def __init__(self, text):
        self.text = text


class FakeBinding:
    def __init__(self, lines):
        self._lines = list(lines)

    def get_text_elements(self):
        return [FakeText(line) for line in self._lines]


class FakeNote:
    """One entry from the Windows notification centre."""

    def __init__(self, note_id, app, lines):
        self.id = note_id
        self.app_info = NS(display_info=NS(display_name=app))
        self.notification = NS(visual=NS(get_binding=lambda *_: FakeBinding(lines)))


def center_and_listener(**kwargs):
    bus, seen = Bus(), []
    bus.on(NOTIFY, lambda **payload: seen.append(payload))
    center = NotificationCenter(bus, kwargs.pop("path", None) or "/tmp/echo-notes-test/notifications.json")
    return center, seen, wn.WindowsNotifications(center, **kwargs)


def fetch(items):
    async def call():
        return items
    return call


# -- one notification in, one row out ----------------------------------------
def test_an_arriving_notification_is_posted_with_app_title_and_body():
    center, seen, listener = center_and_listener()
    posted = asyncio.run(listener.poll_once(fetch([FakeNote(7, "WhatsApp", ["أحمد", "إنت فين؟"])])))
    assert posted == 1 and listener.seen == 1
    assert seen[-1]["app"] == "WhatsApp"
    assert seen[-1]["title"] == "أحمد" and seen[-1]["body"] == "إنت فين؟"


def test_the_first_pass_marks_what_was_already_on_screen_and_shows_nothing():
    center, seen, listener = center_and_listener()
    old = [FakeNote(1, "Mail", ["فاتورة"]), FakeNote(2, "Slack", ["standup"])]
    assert asyncio.run(listener.poll_once(fetch(old), first=True)) == 0
    assert seen == [] and listener.seen == 0
    # the same two are still in the centre on the next pass: still nothing new
    assert asyncio.run(listener.poll_once(fetch(old))) == 0
    # a third one is news
    assert asyncio.run(listener.poll_once(fetch(old + [FakeNote(3, "Discord", ["يا عم"])]))) == 1


def test_the_same_notification_is_only_posted_once():
    center, seen, listener = center_and_listener()
    note = FakeNote(9, "Chrome", ["Download finished"])
    for _ in range(3):
        asyncio.run(listener.poll_once(fetch([note])))
    assert listener.seen == 1 and len(seen) == 1


def test_a_notification_with_no_text_is_skipped_not_raised():
    center, seen, listener = center_and_listener()
    blank = FakeNote(11, "App", [])
    broken = NS(id=12)                                   # no app_info, no visual at all
    assert asyncio.run(listener.poll_once(fetch([blank, broken]))) == 0
    assert seen == []


def test_three_arrivals_are_all_posted_in_order():
    center, seen, listener = center_and_listener()
    items = [FakeNote(21, "Mail", ["one"]), FakeNote(22, "Slack", ["two"]), FakeNote(23, "Chrome", ["three"])]
    assert asyncio.run(listener.poll_once(fetch(items))) == 3
    assert [payload["app"] for payload in seen] == ["Mail", "Slack", "Chrome"]
    assert [payload["title"] for payload in seen] == ["one", "two", "three"]


# -- the three states ---------------------------------------------------------
def test_off_windows_it_says_so_and_starts_nothing(monkeypatch):
    monkeypatch.setattr(wn.sys, "platform", "linux")
    center, seen, listener = center_and_listener()
    assert listener.start() is False
    assert listener.state == wn.OFF and "ويندوز" in listener.status_line()
    assert listener.running is False


def test_a_missing_package_says_so_and_does_not_raise(monkeypatch):
    monkeypatch.setattr(wn.sys, "platform", "win32")
    monkeypatch.setattr(wn.WindowsNotifications, "available", staticmethod(lambda: False))
    center, seen, listener = center_and_listener()
    assert listener.start() is False
    assert listener.state == wn.MISSING and "winrt" in listener.status_line()


@pytest.mark.parametrize("state", [wn.DENIED, wn.ASKING, wn.QUIET, wn.LISTENING, wn.FAILED])
def test_every_state_has_one_short_line(state):
    center, seen, listener = center_and_listener()
    listener.state = state
    line = listener.status_line()
    assert line and "\n" not in line and len(line) < 70


def test_allowed_but_nothing_arriving_is_said_after_a_while():
    center, seen, listener = center_and_listener()
    listener.state = wn.LISTENING
    listener._allowed_at = 0.0                           # as if it were allowed long ago
    assert asyncio.run(listener.poll_once(fetch([]))) == 0
    assert listener.state == wn.QUIET
    # one real notification puts it back to listening
    asyncio.run(listener.poll_once(fetch([FakeNote(31, "Mail", ["hi"])])))
    assert listener.state == wn.LISTENING


def test_the_loop_reports_denied_without_a_traceback(monkeypatch):
    """The WinRT calls are faked: this is the path that runs on Windows."""
    class Status:
        DENIED, ALLOWED, UNSPECIFIED = "denied", "allowed", "unspecified"

    class Listener:
        current = None

        def get_access_status(self):
            return Status.DENIED

        async def request_access_async(self):
            return Status.DENIED

    Listener.current = Listener()

    fake_winrt = {
        "winrt.windows.ui.notifications": NS(KnownNotificationBindings=NS(toast_generic=None),
                                             NotificationKinds=NS(TOAST=1)),
        "winrt.windows.ui.notifications.management": NS(UserNotificationListener=Listener,
                                                        UserNotificationListenerAccessStatus=Status),
    }
    monkeypatch.setitem(__import__("sys").modules, "winrt", NS())
    for name, module in fake_winrt.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)
    center, seen, listener = center_and_listener()
    asyncio.run(listener._loop())
    assert listener.state == wn.DENIED and listener.running is False
    assert listener.status_line() == "ويندوز رفض إذن قراءة الإشعارات"

