"""What each skill can do beyond drawing itself."""
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.notch import Notch  # noqa: E402
from echo.ui import fit, wrap  # noqa: E402


@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


def act(notch, skill, ident):
    return notch.by_id[skill].action(notch.ctx, ident, 0, 0)


def frames(notch, count=40):
    frame = None
    for _ in range(count):
        frame = notch.frame(1 / 60)
    return frame


def show(notch, skill):
    notch.pinned = True
    notch.set_open(True)
    notch.select(skill)
    frame = frames(notch)
    assert not notch.by_id[skill].error, notch.by_id[skill].error
    return frame


def test_every_skill_draws_without_errors_and_stays_inside(notch):
    for tab in notch.tabs:
        x, y, w, h = show(notch, tab)["shape"]
        for ident, hx, hy, hw, hh in frames(notch, 1)["hits"]:
            if ident.startswith(tab + "."):
                assert hy + hh <= y + h + 1, (tab, ident)


def test_timer_presets_stopwatch_and_pomodoro(notch):
    timer = notch.by_id["timer"].instance
    act(notch, "timer", "preset:10")
    assert timer.running and timer.length == 600
    act(notch, "timer", "mode:stopwatch")
    act(notch, "timer", "toggle")
    timer.since -= 5
    act(notch, "timer", "lap")
    assert len(timer.laps) == 1 and timer.laps[0][1] >= 5
    act(notch, "timer", "mode:pomodoro")
    act(notch, "timer", "toggle")
    timer.p_deadline = time.monotonic() - 1
    timer.tick(notch.ctx, 0.1)
    assert timer.phase == "short" and timer.done_today == 1


def test_a_running_countdown_survives_a_restart(notch):
    act(notch, "timer", "preset:25")
    again = type(notch.by_id["timer"].instance)(notch.ctx)
    assert again.running and 24 * 60 < again.left <= 25 * 60


def test_notes_pin_finish_delete_and_undo(notch):
    note = notch.by_id["note"].instance
    note._append("first")
    note._append("second")
    act(notch, "note", "pin:0")
    act(notch, "note", "done:1")
    shown = note.state(notch.ctx)["notes"]
    assert [n["text"] for n in shown] == ["first", "second"]
    assert shown[0]["pinned"] and shown[1]["done"]
    act(notch, "note", "delete:0")
    assert note.state(notch.ctx)["total"] == 1
    act(notch, "note", "undo")
    assert note.state(notch.ctx)["total"] == 2


def test_media_history_and_ten_second_skip(notch):
    sent = []
    notch.media.snapshot = lambda: {"has_session": True, "playing": True, "title": "A",
                                    "artist": "B", "duration": 100.0, "position": 50.0,
                                    "position_at": time.monotonic(), "can_seek": True}
    notch.media.command = lambda action: sent.append(action) or True
    media = notch.by_id["media"].instance
    media.remember(notch.ctx)
    media.remember(notch.ctx)
    assert [t["title"] for t in media.history] == ["A"]
    act(notch, "media", "forward10")
    assert sent and 59 < float(sent[-1].split(":")[1]) < 62


def test_shelf_clear_asks_twice_and_keeps_pinned(notch, tmp_path):
    files = []
    for name in ("a.txt", "b.txt"):
        path = tmp_path / name
        path.write_text(name)
        files.append(str(path))
    shelf = notch.by_id["shelf"].instance
    shelf.add(notch.ctx, files)
    act(notch, "shelf", "pin:0")
    act(notch, "shelf", "clear")
    assert len(shelf.items) == 2
    act(notch, "shelf", "clear")
    assert len(shelf.items) == 1 and shelf.items[0]["pinned"]
    act(notch, "shelf", "zip")
    assert any(item["name"].endswith(".zip") for item in shelf.items)


def test_selection_tools_work_offline(notch):
    selection = notch.ctx.skill("selection")
    selection.clipboard.copy_to_clipboard = lambda text: True
    selection.text = "hello    world"
    act(notch, "selection", "tool:tidy")
    assert selection.text == "hello world"
    act(notch, "selection", "tool:upper")
    assert selection.text == "HELLO WORLD"
    act(notch, "selection", "note")
    assert "HELLO WORLD" in (notch.data_dir / "notes.txt").read_text(encoding="utf-8")


def test_disk_clean_needs_a_second_press(notch):
    disk = notch.by_id["disk"].instance
    ran = []
    disk.run_clean = lambda ctx: ran.append(True)
    act(notch, "disk", "clean")
    assert not ran
    act(notch, "disk", "clean")
    assert ran == [True]


def test_disk_tick_all_leaves_the_recycle_bin_alone(notch):
    disk = notch.by_id["disk"].instance
    act(notch, "disk", "all")
    assert "temp" in disk.selected and "recycle" not in disk.selected


def test_chat_clear_and_retry(notch):
    chat = notch.by_id["chat"].instance
    chat.messages = [{"role": "user", "text": "hi"}]
    chat.error = "no network"
    asked = []
    chat.send = lambda ctx, text: asked.append(text)
    act(notch, "chat", "retry")
    assert asked == ["hi"] and chat.messages == []
    chat.messages = [{"role": "user", "text": "hi"}]
    act(notch, "chat", "new")
    assert chat.messages
    act(notch, "chat", "new")
    assert not chat.messages


def test_inbox_mute_and_mark_all_read(notch):
    centre = notch.notifications
    item = centre.add("Hello", "there", app="Telegram")
    centre.add("Other", "", app="Slack")
    act(notch, "notifications", "readall")
    assert all(entry["read"] for entry in centre.data["items"])
    act(notch, "notifications", "mute:" + item["id"])
    assert centre.add("Again", "", app="Telegram") is None
    act(notch, "notifications", "unmute:0")
    assert centre.add("Back", "", app="Telegram") is not None
    act(notch, "notifications", "expand:" + item["id"])
    show(notch, "notifications")


def test_hud_says_when_the_charger_changes_and_the_battery_is_low(notch):
    hud = notch.ctx.skill("hud")
    probe = notch.system
    probe.battery, probe.charging = 50, True
    hud._watch_power(notch.ctx)
    probe.charging = False
    hud._watch_power(notch.ctx)
    assert notch.hud["text"] == "Unplugged"
    probe.battery = 8
    hud._watch_power(notch.ctx)
    hud._watch_power(notch.ctx)
    assert [i["title"] for i in notch.notifications.data["items"]] == ["Battery low"]


def test_long_text_is_cut_and_wrapped():
    assert fit("a" * 100, 50, 11).endswith("\u2026")
    lines = wrap("word " * 80, 120, 11, limit=3)
    assert len(lines) == 3
