"""The notch builds, opens, switches section and remembers it (offscreen)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


def test_island_opens_and_remembers_section(tmp_path, monkeypatch):
    import main
    from core import ui_state
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(main, "ROOT", tmp_path)
    import shutil
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")        # a copy: tests save settings
    app, island, rt, *_ = main._make_app()
    island.close_on_blur = False
    island.show()
    island.open_island()
    island.set_section("media")
    assert island.is_open and island.section == "media"
    assert ui_state.load(tmp_path)["section"] == "media"
    for _ in range(60):
        app.processEvents()
    island.close_island()
    assert not island.is_open
    island.shutdown()


def test_notifications_queue_counts_and_can_be_swiped_away(tmp_path, monkeypatch):
    import main
    monkeypatch.setattr(main, "ROOT", tmp_path)
    import shutil
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")        # a copy: the test toggles mute and saves
    app, island, rt, *_ = main._make_app()
    island.show()
    for i in range(3):
        rt.notifications.post("Mail", f"رسالة {i}", "نص")
    from PySide6.QtTest import QTest
    QTest.qWait(250)
    assert island.note is not None and len(island.note_queue) == 2          # shown + two waiting ("+2")
    island.dismiss_note()
    QTest.qWait(250)
    assert island.note is not None and island.note["title"] == "رسالة 1"
    assert rt.notifications.unread() == 3
    island.shutdown()


def test_wake_word_opens_the_notch_and_a_spoken_turn_is_answered_aloud(tmp_path, monkeypatch):
    import main
    from core.bus import STT
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    import shutil
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")        # a copy: the test toggles mute and saves
    app, island, rt, *_ = main._make_app()
    # the wake word arrives on the bus in this test, so the real microphone stays out of it:
    # arming it would add its own line to the log when Vosk is missing
    rt.settings["sensors"]["microphone"].update({"enabled": False, "wake_word": False})
    rt.providers.ask_sync = lambda prompt: (True, "أهلاً بيك، أنا معاك.", "")      # never touch the network in tests
    island.close_on_blur = False
    island.show()
    spoken = []
    island.speaker._runner = lambda text, lang: spoken.append((text, lang))
    rt.bus.emit(STT, kind="wake", text="wake")
    QTest.qWait(150)
    assert island.is_open and island.section == "chat" and island.auto_opened
    rt.bus.emit(STT, kind="final", text="مرحبا")
    QTest.qWait(1200)
    assert island.log.messages[-2]["role"] == "user"
    assert spoken, "a reply to a spoken sentence should be read aloud"
    island.mic_muted = False                     # the shipped settings start muted: pin the state this checks
    island.voice.set_muted(False)
    island.toggle_mute()
    assert island.mic_muted and island.voice.muted
    island.shutdown()


def test_english_ui_and_celebration(tmp_path, monkeypatch):
    import shutil
    import main
    from core import config as config_module, i18n
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "lang", tmp_path / "lang")
    shutil.copytree(here / "config", tmp_path / "config")
    settings = config_module.load()
    settings["ui"]["language"] = "en"
    config_module.save(settings)
    try:
        app, island, rt, *_ = main._make_app()
        assert i18n.language() == "en"
        assert island.tabs.items[0][2] == "Chat"
        island.open_settings()
        labels = [w.text() for w in island.settings_window.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel)]
        assert "Settings" in " ".join(labels) or "Look" in labels
        assert not any(t == "المظهر" for t in labels)
        island.show()
        island.celebrate()
        assert island.confetti.alive
        QTest.qWait(2500)
        assert not island.confetti.alive
        island.shutdown()
    finally:
        i18n.set_language("ar")


def test_a_notification_from_another_app_is_shown_and_never_dropped(tmp_path, monkeypatch):
    """The Windows listener posts through NotificationCenter: the notch shows it, open or not."""
    import main
    from senses.notifications import WindowsNotifications
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    import shutil
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.show()
    listener = WindowsNotifications(rt.notifications)
    island.open_island()
    island.set_section("chat")
    assert listener.post([{"app": "WhatsApp", "title": "أحمد", "body": "إنت فين؟"},
                          {"app": "Slack", "title": "standup", "body": "بعد 5 دقايق"}]) == 2
    QTest.qWait(200)
    assert island.note is None and len(island.note_queue) == 2      # open: queued, not painted over the panel
    island.close_island()
    QTest.qWait(300)
    assert island.note is not None and island.note["app"] == "WhatsApp"
    assert len(island.note_queue) == 1                             # the second one is still waiting ("+1")
    island.shutdown()


def test_a_note_waits_for_a_spoken_turn_or_a_pending_reply(tmp_path, monkeypatch):
    import main
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    import shutil
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.show()
    island.waiting = True
    rt.notifications.post("Mail", "فاتورة", "الشهر ده")
    QTest.qWait(300)
    assert island.note is None and len(island.note_queue) == 1      # held, not dropped
    island.waiting = False
    QTest.qWait(300)
    assert island.note is not None and island.note["title"] == "فاتورة"
    island.shutdown()


def test_the_panel_header_explains_a_silent_windows_listener(tmp_path, monkeypatch):
    """The panel is where a person looks when the notch stays silent."""
    import main
    from senses.notifications import WindowsNotifications
    from core.i18n import tr_text
    monkeypatch.setattr(main, "ROOT", tmp_path)
    import shutil
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    island.win_notes = WindowsNotifications(rt.notifications)
    island.win_notes.identity = "Meto.echo_2.3.0.0_neutral__test"
    for state, expected in (("quiet", "مسموح لي أقرا الإشعارات، بس مفيش إشعار وصل لحد دلوقتي"),
                            ("denied", "ويندوز رفض إذن قراءة الإشعارات"),
                            ("missing", "حزمة winrt مش متسطبة")):
        island.win_notes.state = state
        island.notify_panel.refresh()
        assert island.notify_panel.caption.text() == tr_text(expected)
    island.win_notes.identity = ""                           # allowed and silent, with no package behind it
    island.win_notes.state = "quiet"
    island.notify_panel.refresh()
    assert island.notify_panel.caption.text() == tr_text("مفيش هوية حزمة، فمفيش إشعارات هتوصل")
    island.win_notes.state = "listening"                     # working: the header goes back to the count
    island.notify_panel.refresh()
    assert island.notify_panel.caption.text() == tr_text("مفيش إشعارات")
    island.shutdown()


def test_settings_window_builds_every_page_and_edits_settings(tmp_path, monkeypatch):
    import main
    import shutil
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, rt, *_ = main._make_app()
    from ui.settings_window import PAGES
    from PySide6.QtTest import QTest
    island.show_settings() if hasattr(island, "show_settings") else island.open_settings()
    win = island.settings_window
    assert win is not None and win.stack.count() == len(PAGES)
    for index in range(len(PAGES)):
        win.show_page(index)
        QTest.qWait(20)
    win._set_engine("bing", False)
    assert "bing" not in island.settings["search"]["engines"]
    win._set_engine("ddg", False); win._set_engine("wikipedia", False); win._set_engine("instant", False)
    assert island.settings["search"]["engines"], "one engine must always stay on"
    win._use_voice_model("models/vosk/x", "en")
    assert island.settings["sensors"]["microphone"]["models"]["en"] == "models/vosk/x"
    win.close_bubble()
    island.shutdown()


def test_settings_opens_once_even_when_asked_repeatedly_and_builds_without_probing_hardware(tmp_path, monkeypatch):
    import shutil
    import time
    import main
    from PySide6.QtTest import QTest
    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    from senses import camera
    probed = []
    monkeypatch.setattr(camera, "list_devices", lambda *a, **k: probed.append(1) or [0])
    # the page only lists devices when the backend says a camera exists at all; on a machine without
    # one (this Linux box, any CI) the probe is skipped by design, so the test says it is there
    monkeypatch.setattr(camera, "available", lambda *a, **k: (True, ""))
    app, island, rt, *_ = main._make_app()
    island.show()
    window = island.ensure_settings()
    assert probed == [], "building the window must not open any camera"
    shows = []
    window.windowHandle() if False else None
    original = window.show
    window.show = lambda: (shows.append(1), original())[1]
    for _ in range(6):                      # a double-click, a tray click, a menu click ...
        island.open_settings()
        QTest.qWait(15)
    # The window grows out of the notch for 300 ms and only then shows its content. A busy suite can
    # hold that animation back, so wait for it to land instead of for a fixed 450 ms: the checks below
    # still have to see a window that opened exactly once and is fully open.
    for _ in range(40):
        if window._anim is None:
            break
        QTest.qWait(50)
    assert window._anim is None, "the window never finished opening"
    QTest.qWait(30)
    assert len(shows) == 1 and window.isVisible() and window.windowOpacity() == 1.0
    assert not window.header.isHidden() and not window.body.isHidden()
    window.show_page([k for k, _, _ in __import__("ui.settings_window", fromlist=["PAGES"]).PAGES].index("camera"))
    # The probe is a slow lookup the window runs once, on its own thread, and the window itself may
    # still be building when the page is asked for. Ask again until it happens instead of racing it:
    # the assertion below still has to see a real probe.
    for _ in range(20):
        if probed:
            break
        QTest.qWait(100)
        window.show_page([k for k, _, _ in __import__("ui.settings_window", fromlist=["PAGES"]).PAGES].index("camera"))
    assert probed, "the camera list is filled in once the page is shown"
    window.close_bubble()
    QTest.qWait(300)
    island.shutdown()
