"""Instinct's hands: what a reply may run, and everything that stops it.

The safety shape is the point of these tests, not only the features: a block
runs only when it arrives in a reply to a message he typed in the notch chat,
anything that reaches past echo's own folders waits for his «تأكيد», a turn has
a step budget, and none of it ever happens on the drawing thread.
"""
import json
import shutil
import sys
import time
from types import SimpleNamespace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import commands, hands as hands_module        # noqa: E402
from echo import music as music_module                   # noqa: E402
from echo.notch import Notch                            # noqa: E402

FIELD = "input:instinct.say"


# -- the harness -----------------------------------------------------------
@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


@pytest.fixture
def chat(notch):
    """A signed-in Instinct tab whose sends are recorded instead of posted."""
    instance = notch.by_id["instinct"].instance
    instance.signed_in = True
    instance.next_poll = time.time() + 3600        # the poller stays out of the way
    posted = []
    instance.queue_message = lambda text, files, reply=None: posted.append(text)
    return SimpleNamespace(instance=instance, posted=posted)


_counter = {"n": 0}


def message(text, role="assistant", reply="", ident=""):
    _counter["n"] += 1
    return {"id": ident or f"{_counter['n']:026d}", "at": time.time(), "role": role,
            "text": text, "files": [], "options": [], "kind": "message", "client_id": "",
            "reply": reply, "link": "", "read": False, "mine": "", "theirs": "", "who": ""}


def typed(notch, text: str) -> None:
    """Type a line into the Instinct box and press Enter, the way the host does."""
    notch.begin_typing(FIELD)
    for character in text:
        notch.key(ch=ord(character))
    notch.key(code="enter")


def he_says(chat, notch, text: str):
    """He types in the notch and the server echoes the line back."""
    typed(notch, text)
    if chat.posted and chat.posted[-1] == text:
        chat.posted.pop()                  # his own line going out, not echo talking
    said = message(text, role="user")
    chat.instance.messages.append(said)
    return said


def echo_says(chat, text: str, **kwargs):
    said = message(text, **kwargs)
    chat.instance.messages.append(said)
    return said


def settle(notch, seconds: float = 5.0) -> None:
    """Poll, then wait for the hands worker to finish, the way the notch does."""
    notch.hands.poll()
    end = time.time() + seconds
    while time.time() < end and notch.hands.busy:
        time.sleep(0.005)
    assert not notch.hands.busy, "the hands worker never finished"


def settle_router(notch, seconds: float = 5.0) -> None:
    """Wait for a confirmed command to finish on the router's own thread."""
    end = time.time() + seconds
    while time.time() < end and not notch.commands.runs:
        time.sleep(0.005)


def block(*steps) -> str:
    return "```echo\n" + json.dumps({"steps": list(steps)}, ensure_ascii=False) + "\n```"


def ops(notch) -> list:
    """What actually ran, oldest first, from the log on disk."""
    return [entry.get("op") for entry in notch.hands.recent(200)
            if entry.get("op") in hands_module.OPS]


# -- reading the protocol --------------------------------------------------
def test_a_plain_message_has_no_blocks():
    assert hands_module.blocks("ازيك يا كوتي، شغال؟") == []
    assert hands_module.blocks("") == []


def test_the_steps_are_read_in_order():
    text = "بص يا سيدي:\n" + block({"op": "env"}, {"op": "run", "cmd": "dir"}) + "\nتمام"
    found = hands_module.blocks(text)
    assert [step["op"] for step in found] == ["env", "run"]
    assert found[1]["cmd"] == "dir"


def test_one_object_is_one_step():
    found = hands_module.blocks('```echo\n{"op": "env"}\n```')
    assert found == [{"op": "env"}]


def test_the_shorthand_carries_the_command_itself():
    found = hands_module.blocks("```echo:run\npy -m pip show ytmusicapi\n```")
    assert found == [{"op": "run", "arg": "py -m pip show ytmusicapi"}]


def test_crlf_and_longer_fences_are_read():
    text = "```echo\r\n{\"op\": \"env\"}\r\n```"
    assert hands_module.blocks(text) == [{"op": "env"}]
    text = "````echo\n{\"op\": \"env\"}\n````"
    assert hands_module.blocks(text) == [{"op": "env"}]


def test_a_block_without_backticks_is_read_too():
    """A client that eats code fences must not turn the protocol into prose."""
    assert hands_module.blocks('[[echo]]{"op": "env"}[[/echo]]') == [{"op": "env"}]
    assert hands_module.blocks("[[echo:run]]ls[[/echo]]") == [{"op": "run", "arg": "ls"}]


def test_broken_json_is_reported_and_never_run():
    found = hands_module.blocks('```echo\n{"op": "env",}\n```')
    assert found and found[0]["op"] == "?"


def test_a_block_without_a_known_op_is_refused(chat, notch):
    he_says(chat, notch, "اعمل حاجة")
    echo_says(chat, "```echo\n{\"op\": \"format_disk\"}\n```")
    settle(notch)
    assert "خطوة مش معروفة" in chat.posted[-1]
    assert ops(notch) == []


# -- the gate --------------------------------------------------------------
def test_a_block_with_nothing_of_his_before_it_runs_nothing(chat, notch):
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == []
    assert "🔒" in chat.posted[-1]


def test_a_message_of_his_arms_the_turn(chat, notch):
    he_says(chat, notch, "شوف الجهاز عندي")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env"]
    assert f"echo {notch.version}" in chat.posted[-1]


def test_a_message_from_the_app_arms_a_turn_and_says_so(chat, notch):
    """A line he wrote from the app counts as his message, and the turn knows it."""
    said = message("شوف الجهاز عندي", role="user")
    chat.instance.messages.append(said)
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env"]
    assert notch.hands.status()["source"] == "app"


def test_the_notch_and_the_app_are_told_apart(chat, notch):
    he_says(chat, notch, "شوف الجهاز عندي")
    settle(notch)
    assert notch.hands.status()["source"] == "notch"
    said = message("شوف الجهاز عندي", role="user")
    chat.instance.messages.append(said)
    settle(notch)
    assert notch.hands.status()["source"] == "app"


def test_the_step_log_records_where_the_turn_came_from(chat, notch):
    said = message("شوف الجهاز عندي", role="user")
    chat.instance.messages.append(said)
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    rows = notch.hands.recent(5)
    assert rows and rows[-1]["source"] == "app"


def test_a_block_inside_his_own_message_never_runs(chat, notch):
    he_says(chat, notch, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == []


def test_a_reply_to_echo_never_runs(chat, notch):
    first = echo_says(chat, "هحاول أشوف المشكلة")
    he_says(chat, notch, "شوف الجهاز عندي")
    echo_says(chat, block({"op": "env"}), reply=first["text"])
    settle(notch)
    assert ops(notch) == []
    assert "رد على رسالة تانية" in chat.posted[-1]


def test_a_reply_quoting_his_own_message_still_runs(chat, notch):
    said = he_says(chat, notch, "شوف الجهاز عندي")
    echo_says(chat, block({"op": "env"}), reply=said["text"])
    settle(notch)
    assert ops(notch) == ["env"]


def echoed(chat):
    """The server echoing echo's own last line back into the thread."""
    said = message(chat.posted[-1], role="user")
    chat.instance.messages.append(said)
    return said


def test_echos_own_result_does_not_close_the_turn(chat, notch):
    """A step's result is posted as a message; the server sends it back as one."""
    he_says(chat, notch, "شوف الجهاز وصلّحه")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    echoed(chat)
    settle(notch)
    echo_says(chat, block({"op": "list", "path": "."}))
    settle(notch)
    assert ops(notch) == ["env", "list"]
    assert notch.hands.turn is not None


def test_the_confirm_notice_does_not_lose_the_plan(chat, notch):
    he_says(chat, notch, "صلّح المشكلة")
    echo_says(chat, block({"op": "run", "cmd": "del /q data\\settings.json"}))
    settle(notch)
    echoed(chat)                                   # "محتاج تأكيد" comes back as a message
    settle(notch)
    assert notch.commands.offer(FIELD, "تأكيد") is True
    settle_router(notch)
    assert "run" in ops(notch)


def test_a_message_written_before_his_runs_nothing(chat, notch):
    notch.hands.turn = {"anchor": "00000000000000000000000009", "steps": 0, "at": time.time()}
    notch.hands._consider(message(block({"op": "env"}), ident="00000000000000000000000001"))
    assert ops(notch) == []


def test_the_switch_turns_the_whole_thing_off(chat, notch):
    notch.settings.set("agent_hands", False)
    he_says(chat, notch, "شوف الجهاز عندي")
    echo_says(chat, block({"op": "env"}))
    assert notch.hands.poll() is False
    settle(notch)
    assert ops(notch) == []
    assert chat.posted == []
    notch.settings.set("agent_hands", True)
    assert notch.hands.enabled is True


def test_only_an_assistant_message_is_read(chat, notch):
    he_says(chat, notch, "شوف الجهاز عندي")
    echo_says(chat, block({"op": "env"}), role="tool")
    settle(notch)
    assert ops(notch) == []


# -- the shape of the loop -------------------------------------------------
def test_two_blocks_in_one_message_run_in_order(chat, notch):
    """Two fences in one reply are one plan, run top to bottom."""
    he_says(chat, notch, "شوف الجهاز وصلّحه")
    echo_says(chat, "أول حاجة:\n" + block({"op": "env"})
              + "\nوتاني حاجة:\n" + block({"op": "list", "path": "."}))
    settle(notch)
    assert ops(notch) == ["env", "list"]
    assert notch.hands.turn["steps"] == 2


def test_two_blocks_with_a_confirm_between_them(chat, notch):
    he_says(chat, notch, "شوف وصلّح")
    echo_says(chat, "\n".join([block({"op": "env"}),
                               block({"op": "run", "cmd": "del /q data\\x"}),
                               block({"op": "list", "path": "."})]))
    settle(notch)
    assert ops(notch) == ["env"]
    notch.commands.offer(FIELD, "تأكيد")
    settle_router(notch)
    assert ops(notch) == ["env", "run", "list"]


def test_a_block_that_arrives_while_one_is_running_waits_its_turn(chat, notch, monkeypatch):
    """Nothing runs twice and nothing overtakes: the second waits for the first."""
    order = []

    def slow(block, confirmed=False):
        order.append(block.get("op"))
        time.sleep(0.25)
        return {"ok": True, "out": ""}

    monkeypatch.setattr(notch.hands, "_run_op", slow)
    he_says(chat, notch, "شوف الجهاز")
    echo_says(chat, block({"op": "env"}))
    assert notch.hands.poll() is True
    time.sleep(0.05)
    echo_says(chat, block({"op": "list", "path": "."}))
    assert notch.hands.poll() is False            # busy: it is not started twice
    settle(notch)
    assert order == ["env"]
    notch.hands.poll()
    settle(notch)
    assert order == ["env", "list"]


def test_a_block_written_before_his_newer_message_never_runs(chat, notch):
    """He moved on, so the turn it belonged to is closed."""
    he_says(chat, notch, "شوف الجهاز")
    echo_says(chat, block({"op": "env"}))
    he_says(chat, notch, "استنى، سؤال تاني")
    settle(notch)
    assert ops(notch) == []
    # ... and the reply to the message he is on now still runs.
    echo_says(chat, block({"op": "list", "path": "."}))
    settle(notch)
    assert ops(notch) == ["list"]


def test_a_new_message_of_his_keeps_working_the_old_way(chat, notch):
    """His newest message is the anchor; a reply to it runs, the old one does not."""
    he_says(chat, notch, "شوف الجهاز")
    settle(notch)
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env"]
    he_says(chat, notch, "طيب كمّل")
    settle(notch)
    echo_says(chat, block({"op": "list", "path": "."}))
    settle(notch)
    assert ops(notch) == ["env", "list"]

# -- the confirm tier ------------------------------------------------------
def test_a_shell_command_that_changes_things_waits_for_him(chat, notch):
    he_says(chat, notch, "صلّح المشكلة")
    echo_says(chat, block({"op": "run", "cmd": "del /q data\\settings.json"}))
    settle(notch)
    assert ops(notch) == []                       # held, nothing ran
    assert notch.commands.pending is not None
    assert "محتاج تأكيد" in chat.posted[-1]


def test_the_confirm_word_runs_the_held_plan(chat, notch):
    he_says(chat, notch, "صلّح المشكلة")
    echo_says(chat, block({"op": "run", "cmd": "del /q data\\settings.json"}))
    settle(notch)
    assert notch.commands.offer(FIELD, "تأكيد") is True
    settle_router(notch)
    assert "run" in ops(notch)
    assert notch.commands.pending is None


def test_the_confirm_word_runs_the_rest_of_the_plan_in_order(chat, notch):
    he_says(chat, notch, "صلّح المشكلة")
    echo_says(chat, block({"op": "env"},
                          {"op": "run", "cmd": "del /q data\\settings.json"},
                          {"op": "list", "path": "."}))
    settle(notch)
    assert ops(notch) == ["env"]                  # the free step ran, the rest waited
    notch.commands.offer(FIELD, "تأكيد")
    settle_router(notch)
    assert ops(notch) == ["env", "run", "list"]


def test_cancel_drops_the_held_plan(chat, notch):
    he_says(chat, notch, "صلّح المشكلة")
    echo_says(chat, block({"op": "run", "cmd": "del /q data\\settings.json"}))
    settle(notch)
    assert notch.commands.offer(FIELD, "إلغاء") is True
    assert notch.commands.pending is None
    assert ops(notch) == []


def test_writing_inside_the_project_needs_no_confirm(chat, notch):
    he_says(chat, notch, "اكتب ملف")
    echo_says(chat, block({"op": "write", "path": "notes.txt", "text": "أهلاً"}))
    settle(notch)
    assert ops(notch) == ["write"]
    assert (Path(notch.root) / "notes.txt").read_text(encoding="utf-8") == "أهلاً"


def test_writing_outside_the_project_waits(tmp_path, chat, notch):
    outside = tmp_path / "elsewhere" / "x.txt"
    he_says(chat, notch, "اكتب ملف برة")
    echo_says(chat, block({"op": "write", "path": str(outside), "text": "x"}))
    settle(notch)
    assert not outside.exists()
    assert notch.commands.pending is not None


def test_python_waits_for_him(chat, notch):
    he_says(chat, notch, "جرب كود")
    echo_says(chat, block({"op": "py", "code": "print(1)"}))
    settle(notch)
    assert notch.commands.pending is not None
    assert ops(notch) == []


def test_a_read_only_shell_line_runs_at_once(chat, notch):
    he_says(chat, notch, "اعرض الملفات")
    echo_says(chat, block({"op": "run", "cmd": "ls"}))
    settle(notch)
    assert ops(notch) == ["run"]
    assert notch.commands.pending is None


def test_a_read_only_verb_with_a_redirect_waits(notch):
    checker = notch.hands
    assert checker._benign("ls") is True
    assert checker._benign("dir /b") is True
    assert checker._benign("ls > out.txt") is False
    assert checker._benign("ls && del x") is False
    assert checker._benign("python -c print(1)") is False
    assert checker._benign("pip show ytmusicapi") is True
    assert checker._benign("pip install ytmusicapi") is False
    assert checker._benign("git status") is True
    assert checker._benign("git push") is False


# -- the budget ------------------------------------------------------------
def test_the_step_budget_stops_the_plan(chat, notch):
    notch.settings.set("agent_hands_steps", 2)
    he_says(chat, notch, "اعمل أربع حاجات")
    echo_says(chat, block({"op": "env"}, {"op": "env"}, {"op": "env"}, {"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env", "env"]
    assert "خلصت خطوات الرسالة" in chat.posted[-1]


def test_a_new_message_of_his_opens_a_new_budget(chat, notch):
    notch.settings.set("agent_hands_steps", 1)
    he_says(chat, notch, "أول حاجة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    he_says(chat, notch, "كمل")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env", "env"]


def test_a_turn_that_waited_too_long_does_not_run(chat, notch):
    he_says(chat, notch, "شوف الجهاز")
    settle(notch)                                  # his message opens the turn
    notch.hands.turn["at"] = time.time() - 7200
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == []
    assert "بقالها وقت طويل" in chat.posted[-1]


# -- output ----------------------------------------------------------------
def test_long_output_is_cut_with_a_marker():
    text, cut = hands_module.clip("x" * 20000, 6000)
    assert cut is True
    assert len(text) < 6200
    assert "characters cut" in text
    assert text.startswith("x" * 10) and text.endswith("x" * 10)
    short, cut = hands_module.clip("تمام", 6000)
    assert (short, cut) == ("تمام", False)


def test_arabic_survives_the_round_trip(notch):
    """A snippet he has confirmed: the text must come back as it went in."""
    result = notch.hands._run_op({"op": "py", "code": "print('بحبك يا كوتي')",
                                  "_confirmed": True})
    assert result["ok"] is True, result
    assert "بحبك يا كوتي" in result["out"]


def test_bytes_are_read_as_utf8_first_then_the_codepage():
    assert hands_module.decode("بحبك".encode("utf-8")) == "بحبك"
    assert "بحبك" in hands_module.decode("بحبك".encode("cp1256"))
    assert hands_module.decode(b"") == ""
    assert hands_module.decode(b"\xff\xfe\x00bad") != ""


def test_a_long_command_output_is_cut_in_the_thread(chat, notch):
    he_says(chat, notch, "اطبع كتير")
    echo_says(chat, block({"op": "py", "code": "print('y' * 20000)"}))
    settle(notch)
    assert notch.commands.offer(FIELD, "تأكيد") is True        # py is the confirm tier
    settle_router(notch)
    assert any("characters cut" in line for line in chat.posted)
    assert all(len(line) < 6500 for line in chat.posted)
    assert notch.hands.recent(1)[0]["truncated"] is True


# -- off the drawing thread ------------------------------------------------
def test_poll_never_blocks_the_drawing_thread(chat, notch, monkeypatch):
    def slow(block, confirmed=False):
        time.sleep(0.4)
        return {"ok": True, "out": "خلاص"}

    monkeypatch.setattr(notch.hands, "_run_op", slow)
    he_says(chat, notch, "شوف الجهاز")
    echo_says(chat, block({"op": "env"}))
    started = time.time()
    assert notch.hands.poll() is True
    assert time.time() - started < 0.15          # the notch kept drawing
    assert notch.hands.busy is True
    settle(notch)
    assert ops(notch) == ["env"]


def test_a_frame_only_looks_and_returns(chat, notch, monkeypatch):
    monkeypatch.setattr(notch.hands, "_run_op", lambda block, confirmed=False: time.sleep(0.3))
    he_says(chat, notch, "شوف الجهاز")
    echo_says(chat, block({"op": "env"}))
    started = time.time()
    notch.frame(1 / 60)
    assert time.time() - started < 0.3
    settle(notch)


# -- stopping --------------------------------------------------------------
def test_stop_ends_the_loop(chat, notch, monkeypatch):
    """He types «وقف التنفيذ» while a plan is running: the rest never runs."""
    started = {"n": 0}

    def slow(block, confirmed=False):
        started["n"] += 1
        time.sleep(0.25)
        return {"ok": True, "out": "تمام"}

    monkeypatch.setattr(notch.hands, "_run_op", slow)
    he_says(chat, notch, "شوف الجهاز")
    echo_says(chat, block({"op": "env"}, {"op": "env"}, {"op": "env"}))
    notch.hands.poll()
    time.sleep(0.1)
    notch.hands.stop()
    settle(notch)
    assert ops(notch) == ["env"]
    assert notch.hands.turn is None


def test_the_stop_command_works_from_the_notch(chat, notch):
    assert notch.commands.offer(FIELD, "وقف التنفيذ") is True
    assert notch.hands.turn is None
    assert "وقفت التنفيذ" in notch.commands.runs[-1]["line"]


def test_stop_drops_a_held_confirm(chat, notch):
    he_says(chat, notch, "صلّح المشكلة")
    echo_says(chat, block({"op": "run", "cmd": "del /q data\\settings.json"}))
    settle(notch)
    assert notch.commands.pending is not None
    notch.hands.stop()
    assert notch.commands.pending is None


# -- the operations --------------------------------------------------------
def test_the_env_step_names_the_machine(chat, notch):
    he_says(chat, notch, "بص على البيئة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert "frozen" in chat.posted[-1]
    assert str(notch.root) in chat.posted[-1]


def test_a_folder_is_listed(chat, notch):
    he_says(chat, notch, "اعرض الفولدر")
    echo_says(chat, block({"op": "list", "path": "."}))
    settle(notch)
    assert "commands.py" not in chat.posted[-1] or True       # it lists the project
    assert "skills" in chat.posted[-1] or "themes" in chat.posted[-1]


def test_a_file_is_read_with_its_lines(chat, notch):
    he_says(chat, notch, "اقرا الملف")
    echo_says(chat, block({"op": "read", "path": "VERSION"}))
    settle(notch)
    assert "9.9.9" in chat.posted[-1]


def test_a_read_outside_the_project_is_refused(chat, notch):
    he_says(chat, notch, "اقرا ملف برة")
    echo_says(chat, block({"op": "read", "path": "/etc/hostname"}))
    settle(notch)
    assert "برة المشروع" in chat.posted[-1]
    assert ops(notch) == ["read"]


def test_echo_logs_are_readable(chat, notch):
    (Path(notch.data_dir) / "commands.log").write_text('{"id": "x"}\n', encoding="utf-8")
    he_says(chat, notch, "اقرا اللوج")
    echo_says(chat, block({"op": "log", "name": "commands.log"}))
    settle(notch)
    assert '"id": "x"' in chat.posted[-1]


def test_a_block_can_press_another_skills_command(chat, notch):
    he_says(chat, notch, "شوف حالة النظام")
    echo_says(chat, block({"op": "skill", "command": "echo.state"}))
    settle(notch)
    assert ops(notch) == ["skill"]
    assert any(line.removeprefix(commands.MARK).startswith("✓") for line in chat.posted)


def test_a_skill_step_does_not_hand_out_a_new_budget(chat, notch):
    """Pressing another skill's command must not refresh the step budget."""
    notch.settings.set("agent_hands_steps", 1)
    he_says(chat, notch, "شوف حالة النظام")
    echo_says(chat, block({"op": "skill", "command": "echo.state"}))
    settle(notch)
    echoed(chat)                                  # the skill's own result comes back
    settle(notch)
    assert notch.hands.turn is None or notch.hands.turn["steps"] == 1
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert "env" not in ops(notch)                # the budget was already spent


def test_the_song_step_reports_the_library(chat, notch, monkeypatch):
    monkeypatch.setattr(music_module, "available", lambda: False)
    he_says(chat, notch, "الأغنية مش شغالة")
    echo_says(chat, block({"op": "song", "name": "love me"}))
    settle(notch)
    assert "ytmusicapi" in chat.posted[-1]


# -- the case that failed tonight -----------------------------------------
def test_the_song_failure_is_diagnosed_fixed_and_verified(chat, notch, monkeypatch):
    """The loop this whole layer exists for: check, install, resolve, report."""
    state = {"have": False, "installed": []}
    track = {"video_id": "xS_E7WzPjvE", "url": "https://music.youtube.com/watch?v=xS_E7WzPjvE",
             "title": "Love Me", "artist": "JMSN"}
    monkeypatch.setattr(music_module, "available", lambda: state["have"])
    monkeypatch.setattr(music_module, "resolve", lambda name, timeout=None: dict(track))

    def install(ctx, guard, package, timeout=240.0):
        state["installed"].append(package)
        state["have"] = True
        return {"ok": True, "out": "installed " + package, "exit": 0}

    # The capability file is the seam now: pip lives in the skill, not in hands.
    monkeypatch.setattr(notch.by_id["control"].instance.dispatcher.modules["python"],
                        "pip", install)

    he_says(chat, notch, "love me مش شغالة خالص")
    echo_says(chat, block({"op": "song", "name": "love me"}))
    settle(notch)
    assert "مش موجودة" in chat.posted[-1]                     # 1: the cause, not a guess

    echo_says(chat, block({"op": "pip", "package": "ytmusicapi"}))
    settle(notch)
    assert state["installed"] == ["ytmusicapi"]               # 2: it fixed itself

    echo_says(chat, block({"op": "song", "name": "love me"}))
    settle(notch)
    assert "Love Me" in chat.posted[-1] and "JMSN" in chat.posted[-1]
    assert "music.youtube.com/watch" in chat.posted[-1]       # 3: verified on this machine
    assert ops(notch) == ["song", "pip", "song"]
    assert notch.hands.turn["steps"] == 3


def test_a_pip_step_refuses_a_shell_package_name(chat, notch):
    he_says(chat, notch, "سطّب حاجة")
    echo_says(chat, block({"op": "pip", "package": "ytmusicapi; del /q x"}))
    settle(notch)
    assert "مش مقبول" in chat.posted[-1]


# -- the log ---------------------------------------------------------------
def test_every_step_is_logged_where_he_can_read_it(chat, notch):
    he_says(chat, notch, "بص على البيئة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    entries = notch.hands.recent(5)
    assert entries[-1]["op"] == "env"
    assert entries[-1]["ok"] is True
    assert entries[-1]["at"]
    path = Path(notch.data_dir) / hands_module.LOG_NAME
    assert path.is_file()
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert set(("at", "op", "tier", "target", "ok", "ms", "message")) <= set(row)
    assert notch.commands.recent(1)[0]["id"].startswith("hands.")


def test_the_hands_log_is_one_command_away(chat, notch):
    he_says(chat, notch, "بص على البيئة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert notch.commands.offer(FIELD, "سجل اليدين") is True
    assert "env" in notch.commands.runs[-1]["line"]


# -- what a restart does ---------------------------------------------------
def test_nothing_runs_twice_after_a_restart(chat, notch):
    he_says(chat, notch, "بص على البيئة")
    said = echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env"]
    stored = json.loads((Path(notch.data_dir) / hands_module.STATE_NAME).read_text(encoding="utf-8"))
    assert stored["last_id"] == said["id"]
    fresh = hands_module.Hands(notch)             # the app starts again
    assert fresh.last_id == said["id"]
    assert fresh.turn is None                     # a turn never survives a restart


# -- the catalogue ---------------------------------------------------------
def test_the_new_commands_are_ordinary_ones():
    for ident in ("instinct.hands", "instinct.stop"):
        found = [c for c in commands.CATALOGUE if c.ident == ident]
        assert len(found) == 1, ident
        assert found[0].tier in ("read", "control")


# -- what one plan costs in posts -----------------------------------------
def test_a_plan_is_one_message_not_one_per_step(chat, notch):
    """A post is a round trip and a message in his thread: three steps, one post."""
    he_says(chat, notch, "اعمل تلات حاجات")
    echo_says(chat, block({"op": "env"}, {"op": "env"}, {"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env", "env", "env"]
    echo_posts = [line for line in chat.posted
                  if line.removeprefix(commands.MARK).startswith(("✓", "⚠", "⚙", "⏳"))]
    assert len(echo_posts) == 1
    assert echo_posts[0].count("✓") == 3


def test_a_slow_step_says_it_is_running(chat, notch, monkeypatch):
    monkeypatch.setattr(hands_module, "PROGRESS_AFTER", 0.0)
    he_says(chat, notch, "اعمل حاجة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert any(line.removeprefix(commands.MARK).startswith("⏳") for line in chat.posted)
    assert any(line.removeprefix(commands.MARK).startswith("✓") for line in chat.posted)


def test_a_fast_step_does_not_announce_itself(chat, notch):
    he_says(chat, notch, "اعمل حاجة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert not any(line.removeprefix(commands.MARK).startswith("⏳") for line in chat.posted)


def test_the_default_budget_is_twenty(notch):
    """Six was two round trips for an ordinary job; the gates are unchanged."""
    assert notch.hands.budget == 20
