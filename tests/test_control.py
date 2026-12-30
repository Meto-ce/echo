"""The control skill: one file per capability, a catalogue that is the contract.

Four things have to hold at once, and these tests are about all four:

* the catalogue and the code cannot drift apart - every listed capability
  exists, and every capability in the code is listed;
* a call goes through the skill, whoever makes it: a reply block from Instinct,
  mock, or a test, with the same tier and the same guard;
* the gate still holds - nothing runs without a message he typed, and a
  destructive capability still waits for «تأكيد»;
* echo can reach Instinct, but only on a leash: a rate limit, a gap, a switch
  and a log, and a message from echo never arms the hands layer.
"""
import json
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import commands                                # noqa: E402
from echo import commands                                # noqa: E402
from echo import hands as hands_module                   # noqa: E402
from echo.guard import Guard                            # noqa: E402
from echo.notch import Notch                            # noqa: E402

FIELD = "input:instinct.say"
SKILL = ROOT / "skills" / "control"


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
    instance.next_poll = time.time() + 3600
    posted = []
    instance.queue_message = lambda text, files, reply=None: posted.append(text)
    return SimpleNamespace(instance=instance, posted=posted)


@pytest.fixture
def control(notch):
    return notch.by_id["control"].instance


_counter = {"n": 0}


def message(text, role="assistant", reply="", ident=""):
    _counter["n"] += 1
    return {"id": ident or f"{_counter['n']:026d}", "at": time.time(), "role": role,
            "text": text, "files": [], "options": [], "kind": "message", "client_id": "",
            "reply": reply, "link": "", "read": False, "mine": "", "theirs": "", "who": ""}


def he_says(chat, notch, text: str):
    notch.begin_typing(FIELD)
    for character in text:
        notch.key(ch=ord(character))
    notch.key(code="enter")
    if chat.posted and chat.posted[-1] == text:
        chat.posted.pop()
    said = message(text, role="user")
    chat.instance.messages.append(said)
    return said


def echo_says(chat, text: str, **kwargs):
    said = message(text, **kwargs)
    chat.instance.messages.append(said)
    return said


def settle(notch, seconds: float = 5.0) -> None:
    notch.hands.poll()
    end = time.time() + seconds
    while time.time() < end and notch.hands.busy:
        time.sleep(0.005)
    assert not notch.hands.busy, "the hands worker never finished"


def settle_router(notch, seconds: float = 5.0) -> None:
    end = time.time() + seconds
    while time.time() < end and not notch.commands.runs:
        time.sleep(0.005)


def block(*steps) -> str:
    return "```echo\n" + json.dumps({"steps": list(steps)}, ensure_ascii=False) + "\n```"


def ops(notch) -> list:
    return [entry.get("op") for entry in notch.hands.recent(200)
            if entry.get("op") in hands_module.OPS]


def control_log(notch) -> list:
    path = Path(notch.data_dir) / "control.log"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# -- the catalogue is the contract ----------------------------------------
def test_the_catalogue_matches_the_code(control):
    """Both directions, on the real skill: nothing missing, nothing unlisted."""
    assert control.problems == []
    assert len(control.capabilities()) >= 30


def test_every_listed_capability_exists(control):
    for cap in control.capabilities():
        spec = control.catalogue()["capabilities"][cap]
        module = control.dispatcher.modules[spec["file"].removesuffix(".py")]
        assert callable(getattr(module, spec["function"], None)), cap


def test_every_capability_in_the_code_is_listed(control):
    listed = set(control.catalogue()["capabilities"])
    for name, module in control.dispatcher.modules.items():
        for attribute, value in vars(module).items():
            if not callable(value) or attribute.startswith("_"):
                continue
            if getattr(value, "__module__", "") != module.__name__:
                continue
            if attribute.endswith("_tier"):
                continue
            assert f"{name}.{attribute}" in listed, f"{name}.{attribute} is not in the catalogue"


def test_every_file_in_the_skill_is_described(control):
    described = {entry["file"] for entry in control.catalogue()["files"]}
    on_disk = {path.name for path in (SKILL / "script").glob("*.py")}
    helpers = {"__init__.py", "dispatch.py", "main.py"}
    assert on_disk - helpers == described
    for entry in control.catalogue()["files"]:
        assert (SKILL / "script" / entry["file"]).is_file()
        assert entry["does"] and entry["features"] and entry["capabilities"]


def test_every_capability_says_what_it_takes_and_returns(control):
    for cap, spec in control.catalogue()["capabilities"].items():
        assert spec.get("does"), cap
        assert spec.get("tier") in ("read", "control", "confirm"), cap
        assert isinstance(spec.get("params"), dict), cap
        assert isinstance(spec.get("returns"), dict), cap
        assert isinstance(spec.get("needs"), list), cap
        for name, item in spec["params"].items():
            assert item.get("type") and item.get("does"), f"{cap}.{name}"


def test_what_changes_the_machine_asks_him_first(control):
    """The dangerous ones are the confirm tier, whatever else changes."""
    for cap in ("files.delete", "shell.run", "python.run", "system.lock", "system.sleep",
                "system.power", "apps.close", "keyboard.press", "mouse.click", "mouse.drag"):
        assert control.tier(cap, {}, guard=Guard(ROOT, ROOT / "data")) == "confirm", cap


def test_a_path_outside_echo_folders_raises_the_tier(control, tmp_path):
    guard = Guard(ROOT, tmp_path / "data")
    assert control.tier("files.write", {"path": "notes.txt"}, guard) == "control"
    assert control.tier("files.write", {"path": "/etc/passwd"}, guard) == "confirm"


def test_the_old_ops_still_name_capabilities(control):
    known = set(control.capabilities())
    for op, cap in hands_module.LEGACY.items():
        assert cap in known, f"{op} -> {cap}"
    assert "control" in hands_module.OPS


# -- dispatch through the skill -------------------------------------------
def test_a_capability_runs_through_the_skill(notch, control):
    guard = notch.hands.guard()
    result = control.call("files.list", {"path": ".", "limit": 5}, guard=guard, via="test")
    assert result["ok"] is True
    assert "VERSION" in result["out"]
    assert result["tier"] == "read"


def test_an_unknown_capability_is_refused(control, notch):
    result = control.call("files.format_disk", {}, guard=notch.hands.guard())
    assert result["ok"] is False
    assert "مش معروفة" in result["out"]


def test_a_parameter_the_capability_does_not_take_is_refused(control, notch):
    result = control.call("files.list", {"path": ".", "sudo": True}, guard=notch.hands.guard())
    assert result["ok"] is False
    assert "معامل مش معروف" in result["out"]


def test_a_missing_parameter_is_refused(control, notch):
    result = control.call("files.read", {}, guard=notch.hands.guard())
    assert result["ok"] is False
    assert "ناقص" in result["out"]


def test_a_capability_that_needs_him_is_held_and_the_file_survives(notch, control):
    target = Path(notch.root) / "throwaway.txt"
    target.write_text("x", encoding="utf-8")
    result = control.call("files.delete", {"path": "throwaway.txt"}, guard=notch.hands.guard())
    assert result["ok"] is False and result["held"] is True
    assert target.exists()


def test_his_word_lets_it_run(notch, control):
    target = Path(notch.root) / "throwaway.txt"
    target.write_text("x", encoding="utf-8")
    result = control.call("files.delete", {"path": "throwaway.txt"},
                          guard=notch.hands.guard(confirmed=True))
    assert result["ok"] is True
    assert not target.exists()


def test_every_call_is_written_down(notch, control):
    control.call("logs.env", {}, guard=notch.hands.guard(), via="test")
    entries = control_log(notch)
    assert entries and entries[-1]["cap"] == "logs.env"
    assert entries[-1]["via"] == "test"
    assert entries[-1]["ok"] is True
    assert entries[-1]["at"]


def test_a_changed_capability_file_is_picked_up_without_a_restart(notch):
    """A skill is meant to be edited in place: the new code has to run."""
    module = Path(notch.root) / "skills" / "control" / "script" / "logs.py"
    text = module.read_text(encoding="utf-8")
    marker = '    lines = ["CHANGED"] + [\n'
    assert '    lines = [\n' in text
    module.write_text(text.replace('    lines = [\n', marker, 1), encoding="utf-8")
    notch.load_skills(fresh=True)
    result = notch.by_id["control"].instance.call("logs.env", {}, guard=notch.hands.guard())
    assert result["ok"] is True
    assert "CHANGED" in result["out"]


def test_a_broken_capability_reports_instead_of_raising(control, notch, monkeypatch):
    module = control.dispatcher.modules["logs"]

    def explode(ctx, guard, name="hands.log", lines=40):
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "env", explode)
    result = control.call("logs.env", {}, guard=notch.hands.guard())
    assert result["ok"] is False
    assert "boom" in result["out"]


# -- the gate still holds --------------------------------------------------
def test_a_reply_block_names_a_capability(chat, notch):
    he_says(chat, notch, "وريني الملفات")
    echo_says(chat, block({"op": "control", "cap": "files.list", "path": "."}))
    settle(notch)
    assert ops(notch) == ["control"]
    # The plan posts one message with every step in it, so the capability that
    # ran is named there (it used to be a "⚙" line of its own).
    # Echo's own lines carry the mark the router puts in front of them.
    said = [line.removeprefix(commands.MARK) for line in chat.posted]
    assert any("files.list" in line and line.startswith(("✓", "⚠")) for line in said)
    assert any(line.startswith("✓") and "files.list" in line for line in said)


def test_a_destructive_capability_in_a_block_waits_for_his_word(chat, notch):
    target = Path(notch.root) / "throwaway.txt"
    target.write_text("x", encoding="utf-8")
    he_says(chat, notch, "امسح الملف")
    echo_says(chat, block({"op": "control", "cap": "files.delete", "path": "throwaway.txt"}))
    settle(notch)
    assert target.exists()
    assert notch.commands.pending is not None
    assert notch.commands.offer(FIELD, "تأكيد") is True
    settle_router(notch)
    assert not target.exists()


def test_a_block_with_no_capability_is_refused(chat, notch):
    he_says(chat, notch, "اعمل حاجة")
    echo_says(chat, block({"op": "control"}))
    settle(notch)
    assert "مش بتسمّي إمكانية" in chat.posted[-1]
    assert ops(notch) == []


def test_a_block_with_nothing_of_his_before_it_still_runs_nothing(chat, notch):
    echo_says(chat, block({"op": "control", "cap": "files.list"}))
    settle(notch)
    assert ops(notch) == []


def test_with_the_skill_off_nothing_runs_and_it_says_so(chat, notch):
    notch.by_id.pop("control")          # what a disabled skill looks like
    he_says(chat, notch, "شوف الملفات")
    echo_says(chat, block({"op": "control", "cap": "files.list"}))
    settle(notch)
    assert "control مش متاحة" in chat.posted[-1]
    assert notch.commands.pending is None
    assert ops(notch) == []


def test_the_old_ops_run_through_the_catalogue(chat, notch):
    he_says(chat, notch, "بص على البيئة")
    echo_says(chat, block({"op": "env"}))
    settle(notch)
    assert ops(notch) == ["env"]
    assert control_log(notch)[-1]["cap"] == "logs.env"
    assert "frozen" in chat.posted[-1]


def test_the_capability_is_in_the_thread_and_in_the_log(chat, notch):
    he_says(chat, notch, "شوف النوافذ")
    echo_says(chat, block({"op": "control", "cap": "apps.windows"}))
    settle(notch)
    entry = notch.hands.recent(1)[0]
    assert entry["cap"] == "apps.windows"
    assert entry["tier"] == "read"
    assert any("apps.windows" in line for line in chat.posted)


# -- mock uses the same capabilities --------------------------------------
def test_mock_sees_the_same_catalogue(notch, control):
    assert notch.mock.control_ids() == control.capabilities()
    assert "files.list" in notch.mock.capabilities()["control"]


def test_mock_runs_a_capability(notch):
    result = notch.mock.use_control("system.status")
    assert result["ok"] is True
    assert result["out"]
    assert control_log(notch)[-1]["via"] == "mock"


def test_mock_cannot_confirm_for_him(notch):
    target = Path(notch.root) / "throwaway.txt"
    target.write_text("x", encoding="utf-8")
    result = notch.mock.use_control("files.delete", {"path": "throwaway.txt"})
    assert result["ok"] is False and result["held"] is True
    assert target.exists()


def test_mock_answers_a_sentence_with_a_capability(notch):
    thought = notch.mock.think("حالة النظام")
    assert thought.handled is True
    assert thought.source == "control"
    assert thought.text


def test_mock_system_words_go_through_control(notch):
    """One implementation, one log: mock's volume is the capability, not a copy."""
    thought = notch.mock.think("ارفع الصوت")
    assert thought.handled is True and thought.text
    assert control_log(notch)[-1]["cap"] == "system.volume"
    assert control_log(notch)[-1]["via"] == "mock"


def test_mock_still_answers_with_the_skill_off(notch):
    from echo.mock.commands import run

    notch.by_id.pop("control")
    handled, reply = run(notch.ctx, "ارفع الصوت")
    assert handled is True
    assert reply


def test_mock_learns_what_it_did(notch):
    notch.mock.use_control("files.list", {"path": "."}, said="وريني الملفات اللي عندي")
    learned = notch.mock.brain.recall_action("وريني الملفات اللي عندي")
    assert learned is not None
    assert learned["cap"] == "files.list"
    assert learned["params"]["path"] == "."


def test_what_mock_learned_runs_again(notch):
    notch.mock.brain.remember_action("هات لي النوافذ", "apps.windows", {}, True)
    thought = notch.mock.think("هات لي النوافذ")
    assert thought.handled is True
    assert thought.source == "control"


# -- echo reaching Instinct ----------------------------------------------
def test_echo_can_reach_instinct(chat, notch):
    result = notch.reach.ask("الديسك بقى 96%، أعمل إيه؟", reason="test")
    assert result["ok"] is True
    assert chat.posted[-1].startswith(commands.MARK)
    assert "الديسك" in chat.posted[-1]


def test_the_second_message_waits_for_the_gap(chat, notch):
    assert notch.reach.ask("أول رسالة")["ok"] is True
    second = notch.reach.ask("تاني رسالة")
    assert second["ok"] is False
    assert "لسه بدري" in second["out"]
    assert len(chat.posted) == 1


def test_the_hourly_limit_stops_it(chat, notch):
    notch.settings.set("echo_reach_gap", 0)
    notch.settings.set("echo_reach_per_hour", 2)
    assert notch.reach.ask("واحدة")["ok"] is True
    assert notch.reach.ask("اتنين")["ok"] is True
    third = notch.reach.ask("تلاتة")
    assert third["ok"] is False
    assert "الحد" in third["out"]
    assert len(chat.posted) == 2


def test_the_switch_turns_it_off(chat, notch):
    notch.settings.set("echo_reach", False)
    result = notch.reach.ask("حاجة")
    assert result["ok"] is False
    assert "المفتاح" in result["out"]
    assert chat.posted == []


def test_it_does_not_send_when_instinct_is_offline(chat, notch):
    chat.instance.signed_in = False
    result = notch.reach.ask("حاجة")
    assert result["ok"] is False
    assert "مش متصل" in result["out"]


def test_every_attempt_is_logged(chat, notch):
    notch.reach.ask("رسالة")
    notch.reach.ask("رسالة تانية")
    path = Path(notch.data_dir) / "reach.log"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    assert rows[0]["ok"] is True
    assert rows[1]["ok"] is False
    assert rows[1]["reason"]


def test_echo_asking_never_arms_the_hands(chat, notch):
    """A reply to echo's own message is not a reply to something he typed."""
    notch.reach.ask("سؤال من echo")
    settle(notch)
    echo_says(chat, block({"op": "control", "cap": "files.list"}))
    settle(notch)
    assert notch.hands.turn is None
    assert ops(notch) == []


def test_reaching_instinct_on_its_own_is_off_until_he_says_so(chat, notch):
    assert notch.reach.automatic is False
    notch.mock.think("كلام مفيش له إجابة")
    assert chat.posted == []
    notch.settings.set("echo_reach_auto", True)
    notch.mock.think("كلام مفيش له إجابة")
    assert chat.posted and chat.posted[-1].startswith(commands.MARK)


def test_the_catalogue_is_one_command_away(chat, notch):
    assert notch.commands.offer(FIELD, "الإمكانيات") is True
    line = notch.commands.runs[-1]["line"]
    assert "files.py" in line and "delete (confirm)" in line
