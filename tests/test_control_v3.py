"""Control architecture v3: one surface, the chain, offline plans, the screen, confirm.

Nothing here touches a real mouse, keyboard, microphone or network: a fake
desktop stands in for Windows, on Windows too.
"""
import ctypes
import json
import re
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import chain as chain_module, desktop, planner, speech, vision   # noqa: E402
from echo.notch import Notch                                               # noqa: E402


class FakeDesktop(desktop.Desktop):
    """Two monitors, some windows, and a screen that changes when told to."""

    def __init__(self):
        super().__init__()
        self.point = (10, 10)
        self.screens = [{"left": 0, "top": 0, "width": 400, "height": 300, "primary": True},
                        {"left": -400, "top": 0, "width": 400, "height": 300, "primary": False}]
        self.open_windows = [(1, "notepad.exe", "Untitled - Notepad")]
        self.front = 1
        self.typed, self.pressed, self.clicks = [], [], []
        self.picture = bytearray(400 * 300 * 4)
        self.on_click = None

    available = True

    def monitors(self):
        return self.screens

    def position(self):
        return self.point

    def set_position(self, x, y):
        self.point = (x, y)
        return True

    def button(self, name, down):
        if down:
            self.clicks.append((name, self.point))
            if self.on_click:
                self.on_click()

    def wheel(self, steps):
        pass

    def send_text(self, text):
        self.typed.append(text)
        return True

    def press(self, codes):
        self.pressed.append(codes)
        return True

    def foreground(self):
        return next((w for w in self.open_windows if w[0] == self.front), None)

    def windows(self):
        return list(self.open_windows)

    def rect(self, hwnd):
        return (0, 0, 400, 300) if hwnd == 1 else (0, 0, 400, 40)

    def focus(self, name):
        found = next((w for w in self.open_windows if desktop.matches_window(w, name)), None)
        if found:
            self.front = found[0]
        return bool(found)

    def grab(self):
        return 0, 0, 400, 300, bytes(self.picture)

    def sleep(self, seconds):
        time.sleep(0.001)

    def repaint(self):
        self.picture = bytearray(b"\xff" * len(self.picture))


@pytest.fixture
def desk(monkeypatch):
    fake = FakeDesktop()
    monkeypatch.setattr(desktop, "current", fake)
    monkeypatch.setattr(speech.speaker, "say", lambda text, rate=0: (True, ""))
    # no PowerShell, on Windows too: these read nothing unless a test says so
    monkeypatch.setattr(vision, "read_accessibility", lambda window: [])
    monkeypatch.setattr(vision, "read_ocr", lambda shot: [])
    return fake


@pytest.fixture
def notch(tmp_path, desk):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    made = Notch(root, data_dir=tmp_path / "data", auto_install=False)
    made.settings.set("input_pace", "instant")

    def offline(ctx, prompt_text=""):
        raise RuntimeError("no network in tests")

    made.by_id["chat"].instance._request_reply = offline
    yield made
    made.stop_all()
    made.planner.wait(5)


@pytest.fixture
def control(notch):
    return notch.by_id["control"].instance


@pytest.fixture
def instinct(notch):
    instance = notch.by_id["instinct"].instance
    instance.signed_in = True
    instance.next_poll = time.time() + 3600
    posted = []
    instance.queue_message = lambda text, files, reply=None: posted.append(text)
    return SimpleNamespace(instance=instance, posted=posted)


_ids = {"n": 0}


def message(text, role="assistant"):
    _ids["n"] += 1
    return {"id": f"{_ids['n']:026d}", "at": time.time(), "role": role, "text": text,
            "files": [], "reply": "", "client_id": ""}


def type_line(notch, text, field="input:instinct.say"):
    notch.begin_typing(field)
    for character in text:
        notch.key(ch=ord(character))
    notch.key(code="enter")


def poll_hands(notch):
    notch.hands.poll()
    end = time.time() + 5
    while notch.hands.busy and time.time() < end:
        time.sleep(0.005)


def until(check, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def log_rows(notch, name="control.log"):
    path = Path(notch.data_dir) / name
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


# -- one surface -------------------------------------------------------------
def test_every_capability_has_an_arabic_description(control):
    assert not control.problems
    for cap, spec in control.catalogue()["capabilities"].items():
        assert re.search("[\u0600-\u06ff]", spec["does"]), cap


@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
def test_both_drivers_get_the_same_tier_and_guard(notch, control, mode):
    notch.settings.set("agent_autonomy", mode)
    hands, local = notch.hands.guard(), control.guard()
    assert (hands.reach, hands.root, hands.data) == (local.reach, local.root, local.data)
    for cap, params in (("files.delete", {"path": "x"}), ("mouse.click", {}),
                        ("screen.click_text", {"text": "a"}), ("keyboard.type", {"text": "a"})):
        assert control.tier(cap, params, hands) == control.tier(cap, params, local)


def test_a_local_driver_is_held_exactly_where_a_reply_is(notch, control):
    result = control.run("mouse.click", via="mock")
    assert result["held"] and log_rows(notch)[-1]["via"] == "mock"
    notch.settings.set("agent_autonomy", "full")
    assert control.run("mouse.click", via="mock")["ok"]


def test_preview_touches_nothing(notch, control, desk):
    out = control.preview("files.delete", {"path": "VERSION"})
    assert out["tier"] == "confirm" and "VERSION" in out["out"]
    assert (notch.root / "VERSION").is_file() and not desk.clicks


def test_delete_goes_to_the_trash_and_comes_back(notch, control):
    target = notch.root / "note.txt"
    target.write_text("مهم", encoding="utf-8")
    assert control.call("files.delete", {"path": "note.txt"}, guard=control.guard(True))["ok"]
    assert not target.exists()
    held = control.call("history.undo")
    if held.get("held"):                       # outside the plain folders it asks
        held = control.call("history.undo", guard=control.guard(True))
    assert held["ok"], held
    assert target.read_text(encoding="utf-8") == "مهم"


def test_undo_restores_the_old_content_of_a_write(notch, control):
    (notch.root / "a.txt").write_text("قديم", encoding="utf-8")
    control.call("files.write", {"path": "a.txt", "text": "جديد"})
    assert control.call("history.undo")["ok"]
    assert (notch.root / "a.txt").read_text(encoding="utf-8") == "قديم"


def test_repeat_does_not_skip_the_confirmation(notch, control, desk):
    control.call("mouse.click", guard=control.guard(True))
    assert control.call("history.repeat")["held"]
    assert len(desk.clicks) == 1


def test_a_step_cannot_edit_the_undo_journal_or_learned_plans(notch, control):
    for name in ("data/undo.jsonl", "data/mock/plans.json"):
        guard = control.guard()
        assert guard.sensitive(notch.data_dir / name.removeprefix("data/")), name


# -- keyboard and mouse --------------------------------------------------------
def test_the_input_structure_is_the_size_windows_expects():
    assert ctypes.sizeof(desktop.INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


def test_arabic_and_emoji_are_utf16_units():
    assert desktop.utf16_units("أ") == [0x0623]
    assert len(desktop.utf16_units("😀")) == 2


def test_typing_goes_to_the_front_window(control, desk):
    assert control.call("keyboard.type", {"text": "أهلا بيك"})["ok"]
    assert "".join(desk.typed) == "أهلا بيك"


def test_typing_refuses_echo_itself(control, desk):
    desk.open_windows.append((9, "echo.exe", "echo"))
    desk.front = 9
    assert not control.call("keyboard.type", {"text": "x"})["ok"]
    assert not desk.typed


def test_typing_stops_when_the_window_changes(control, desk):
    desk.open_windows.append((2, "chrome.exe", "Chrome"))
    original = desk.send_text

    def steal(text):
        desk.front = 2
        return original(text)

    desk.send_text = steal
    result = control.call("keyboard.type", {"text": "س" * 100})
    assert not result["ok"] and len("".join(desk.typed)) < 100


def test_the_mouse_knows_every_monitor(control, desk):
    assert control.call("mouse.move", {"x": -200, "y": 50})["ok"]
    result = control.call("mouse.move", {"x": 900, "y": 50})
    assert not result["ok"] and "-400" in result["out"]


def test_paced_movement_yields_to_his_hand(notch, control, desk):
    notch.settings.set("input_pace", "human")
    real = desk.set_position

    def grabbed(x, y):
        real(x, y)
        desk.point = (x + 60, y + 60)          # he pulled the mouse away
        return True

    desk.set_position = grabbed
    assert not control.call("mouse.move", {"x": 300, "y": 200})["ok"]


# -- the screen ----------------------------------------------------------------
def item(text, x, y=100, source="uia"):
    return {"text": text, "x": x, "y": y, "w": 60, "h": 20, "source": source}


def test_arabic_spelling_variants_match():
    assert vision.score("إلغاء", "الغاء") == 1.0
    assert vision.score("حفظ", "Cancel") < 0.5


def test_below_the_threshold_nothing_is_chosen():
    with pytest.raises(vision.VisionError, match="ثقة"):
        vision.choose(vision.rank("حفظ الملف", [item("فتح الملف", 0)]), 0.9)


def test_two_identical_buttons_are_ambiguous_until_one_is_named():
    found = vision.rank("OK", [item("OK", 0), item("OK", 200)])
    with pytest.raises(vision.VisionError, match="occurrence"):
        vision.choose(found, 0.75)
    assert vision.choose(found, 0.75, occurrence=2)["x"] == 200


def test_ocr_words_join_in_both_directions():
    words = [{"text": "الملف", "x": 0, "y": 0, "w": 30, "h": 10},
             {"text": "حفظ", "x": 40, "y": 0, "w": 30, "h": 10}]
    assert "حفظ الملف" in [i["text"] for i in vision.ocr_items([{"words": words}])]


def eyes(*items):
    return vision.Eyes(accessibility=lambda window: list(items), ocr=lambda shot: [])


def clicking(desk, tmp_path, found, **how):
    trace = vision.Trace(tmp_path, "test")
    finder = eyes(found)
    return trace, vision.click(finder, trace, lambda t: vision.choose(finder.find("حفظ", trace=t), 0.75),
                               wait=0.02, **how)


def test_a_click_is_verified_by_the_screen_changing(desk, tmp_path):
    desk.on_click = desk.repaint
    trace, said = clicking(desk, tmp_path, item("حفظ", 100))
    assert "اتغيرت" in said and len(desk.clicks) == 1
    assert (trace.folder / "trace.txt").read_text(encoding="utf-8").count("\n") >= 2
    assert (trace.folder / "before-1.png").is_file()


def test_a_click_that_changes_nothing_is_reported_not_repeated(desk, tmp_path):
    with pytest.raises(vision.VisionError, match="مفيش حاجة اتغيرت"):
        clicking(desk, tmp_path, item("حفظ", 100))
    assert len(desk.clicks) == 1


def test_a_target_safe_to_repeat_is_retried_once(desk, tmp_path):
    with pytest.raises(vision.VisionError):
        clicking(desk, tmp_path, item("حفظ", 100), retries=1)
    assert len(desk.clicks) == 2


def test_a_wrong_change_is_never_clicked_again(desk, tmp_path):
    desk.on_click = desk.repaint
    with pytest.raises(vision.VisionError, match="ما ظهرش"):
        clicking(desk, tmp_path, item("حفظ", 100), expect="تم")
    assert len(desk.clicks) == 1


def test_echo_s_own_window_is_never_a_target(desk):
    desk.open_windows.append((9, "echo.exe", "echo"))
    assert eyes(item("حفظ", 100, y=10)).find("حفظ") == []


def test_click_text_needs_his_word(control, desk):
    assert control.call("screen.click_text", {"text": "حفظ"})["held"]
    assert not desk.clicks


def test_template_matching_finds_an_icon(tmp_path):
    np = pytest.importorskip("numpy")
    image = pytest.importorskip("PIL.Image")
    rng = np.random.default_rng(1)
    screen = rng.integers(0, 255, (200, 300, 3), dtype=np.uint8)
    path = tmp_path / "icon.png"
    image.fromarray(screen[60:84, 120:150]).save(path)
    bgra = np.dstack([screen[:, :, ::-1], np.zeros((200, 300), np.uint8)]).astype(np.uint8)
    found = vision.match_template((0, 0, 300, 200, bgra.tobytes()), path)
    assert (found["x"], found["y"]) == (120, 60) and found["confidence"] > 0.99


# -- plans, offline ------------------------------------------------------------
def test_an_arabic_sentence_becomes_a_plan_with_expectations(notch):
    plan = notch.planner.plan("افتح المفكرة واكتب «أهلا بيك» وبعدين دوس ctrl+s")
    assert [s["cap"] for s in plan["steps"]] == ["apps.launch", "keyboard.type", "keyboard.press"]
    assert plan["steps"][0]["expect"] == {"window": "notepad"}
    assert plan["steps"][1]["params"] == {"text": "أهلا بيك", "window": "notepad"}


def test_one_unknown_clause_means_no_plan(notch):
    assert notch.planner.plan("افتح المفكرة وبعدين احجزلي طيارة") is None
    assert notch.planner.plan("ازيك عامل ايه") is None


def test_a_plan_runs_is_recorded_and_is_reused_with_new_values(notch, desk):
    said = []
    plan = notch.planner.plan("اكتب مرحبا ثم ارفع الصوت")
    record = notch.planner.run(plan, said.append)
    assert record["status"] == "done", said
    assert log_rows(notch, "mock/runs.jsonl")[-1]["status"] == "done"
    assert notch.planner.plan("اكتب مرحبا ثم ارفع الصوت")["source"] == "memory"


def test_a_learned_shape_takes_other_values(tmp_path, notch):
    notch.planner.memory.learn("ابعت سلام للدفتر",
                               [planner.step("keyboard.type", {"text": "سلام"})])
    plan = notch.planner.plan("ابعت صباح الخير للدفتر")
    assert plan["source"] == "shape"
    assert plan["steps"][0]["params"]["text"] == "صباح الخير"


def test_a_similar_sentence_waits_for_confirmation(notch, desk):
    notch.planner.memory.learn("جهزلي ورقة الشغل بتاعة النهارده",
                               [planner.step("keyboard.type", {"text": "تقرير"})])
    plan = notch.planner.plan("جهزلي ورقة الشغل بتاعة النهارده بسرعة")
    assert plan["source"] == "similar"
    assert notch.planner.run(plan, lambda line: None)["status"] == "held"
    assert not desk.typed


def test_dangerous_steps_are_never_learned(notch):
    assert not notch.planner.memory.learn("نضف", [planner.step("files.delete", {"path": "x"})])


def test_a_failed_step_stops_the_plan_and_says_why(notch, desk):
    said = []
    plan = {"goal": "g", "source": "rules", "steps": [
        planner.step("apps.focus", {"target": "nothing-here"}),
        planner.step("keyboard.type", {"text": "x"})]}
    assert notch.planner.run(plan, said.append)["status"] == "failed"
    assert said[0].startswith("⚠") and not desk.typed


def test_mock_plans_and_runs_off_the_drawing_thread(notch, desk):
    said = []
    thought = notch.mock.think("دوس tab وبعدين اكتب اهلا", say=said.append)
    assert thought.handled and thought.source == "plan"
    assert notch.planner.wait(5)


# -- the confirm gate -------------------------------------------------------
def held_plan(notch):
    plan = {"goal": "دوس انتر", "source": "rules",
            "steps": [planner.step("keyboard.press", {"keys": "enter"})]}
    assert notch.planner.run(plan, lambda line: None)["status"] == "held"


def test_a_held_plan_runs_after_the_typed_word(notch, desk):
    held_plan(notch)
    assert not desk.pressed
    type_line(notch, "تأكيد")
    assert until(lambda: desk.pressed == [[0x0D]])


def test_the_word_counts_in_echo_s_own_chat_too(notch, desk):
    held_plan(notch)
    type_line(notch, "تأكيد", "input:chat.say")
    assert until(lambda: desk.pressed)


def phone(notch, instinct, text):
    instinct.instance.messages.append(message(text, role="user"))
    poll_hands(notch)


def test_the_phone_confirms_only_with_this_holds_code(notch, desk, instinct):
    held_plan(notch)
    code = notch.commands.pending["code"]
    assert any(f"تأكيد {code}" in line for line in instinct.posted)
    for wrong in ("تأكيد", "تمام", f"تأكيد {int(code) % 9000 + 1001}"):
        phone(notch, instinct, wrong)
        assert not desk.pressed, wrong
        assert notch.commands.pending is not None, wrong
    phone(notch, instinct, f"تأكيد {code}")
    assert until(lambda: desk.pressed)


def test_an_assistant_message_can_never_confirm(notch, desk, instinct):
    held_plan(notch)
    code = notch.commands.pending["code"]
    instinct.instance.messages.append(message(f"تأكيد {code}"))
    poll_hands(notch)
    assert notch.commands.pending is not None and not desk.pressed


def test_phone_confirm_can_be_switched_off(notch, desk, instinct):
    notch.settings.set("remote_confirm", False)
    held_plan(notch)
    phone(notch, instinct, f"تأكيد {notch.commands.pending['code']}")
    assert not desk.pressed


# -- the chain ---------------------------------------------------------------
def chain(notch, **providers):
    base = {"instinct": lambda t, s: "من إنستنكت", "echo": lambda t, s: "من echo",
            "mock": lambda t, s: "من mock"}
    base.update(providers)
    notch.chain = chain_module.Chain(notch, base)
    return notch.chain


def fail(error):
    def provider(text, say):
        raise error
    return provider


def test_the_first_hop_that_answers_wins_quietly(notch):
    outcome = chain(notch).ask("x")
    assert outcome.provider == "instinct" and outcome.footer() == ""


def test_a_fallback_says_which_hop_why_and_how_long(notch):
    outcome = chain(notch, instinct=fail(chain_module.Unavailable("مش متصل"))).ask("x")
    assert outcome.provider == "echo"
    assert "إنستنكت: مش متصل" in outcome.footer() and "ث)" in outcome.footer()
    assert log_rows(notch, "chain.log")[-1]["provider"] == "echo"


def test_slow_is_a_failure(notch):
    notch.settings.set("instinct_timeout", 0.1)
    outcome = chain(notch, instinct=lambda t, s: time.sleep(1) or "late").ask("x")
    assert outcome.provider == "echo" and "بطيء" in outcome.attempts[0]["why"]


def test_rate_limited_rests_before_the_next_try(notch):
    calls = []

    def limited(text, say):
        calls.append(text)
        raise RuntimeError("the provider answered 429")

    link = chain(notch, echo=limited, instinct=fail(chain_module.Unavailable("مش متصل")))
    link.ask("a")
    assert link.ask("b").provider == "mock" and len(calls) == 1


def test_never_a_dead_end(notch):
    link = chain(notch, instinct=fail(RuntimeError("أ")), echo=fail(RuntimeError("ب")),
                 mock=fail(chain_module.Unavailable("ج")))
    outcome = link.ask("x")
    assert outcome.provider == "none" and all(w in outcome.reply for w in "أبج")


def test_the_order_is_configurable_and_keeps_mock_last(notch):
    notch.settings.set("provider_chain", ["echo"])
    assert chain(notch).order == ["echo", "mock"]


def test_an_unanswered_line_to_instinct_falls_back_and_disarms_it(notch, instinct, desk):
    link = chain(notch)
    notch.settings.set("instinct_timeout", 0.05)
    type_line(notch, "لخصلي اليوم")
    time.sleep(0.1)
    link.step()
    link.wait(5)
    chat = notch.by_id["chat"].instance
    assert "من echo" in chat.messages[-1]["text"] and "مردش" in chat.messages[-1]["text"]
    instinct.instance.messages.append(message("لخصلي اليوم", role="user"))
    instinct.instance.messages.append(message(
        '```echo\n{"op":"control","cap":"files.write","path":"late.txt","text":"x"}\n```'))
    poll_hands(notch)
    assert not (notch.root / "late.txt").exists()


def test_the_model_s_blocks_go_through_the_same_gate(notch, desk):
    model = notch.by_id["chat"].instance
    model._request_reply = lambda ctx, prompt_text="": (
        'حاضر\n```echo\n{"op":"control","cap":"keyboard.press","keys":"enter"}\n```')
    model.provider = lambda ctx: "openai"
    notch.chain._echo("دوس انتر", lambda line: None)
    notch.planner.wait(5)
    assert notch.commands.pending is not None and not desk.pressed


# -- voice, notch closed ------------------------------------------------------
class Engine:
    listening = False
    status = ""

    def __init__(self, heard):
        self.heard = heard

    def stop(self):
        pass

    def take_final(self):
        heard, self.heard = self.heard, ""
        return heard


def hear(notch, words):
    spoken = []
    notch.voiceloop.speak = spoken.append
    notch.voiceloop.voice, notch.voiceloop.state = Engine(words), "listening"
    notch.step(1 / 60)
    return spoken


def test_a_spoken_command_runs_and_answers_with_the_notch_closed(notch, desk):
    spoken = hear(notch, "اكتب اهلا وبعدين ارفع الصوت")
    notch.planner.wait(5)
    assert spoken and "".join(desk.typed) == "اهلا" and not notch.open


def test_voice_cannot_confirm_but_can_cancel(notch, desk):
    held_plan(notch)
    spoken = hear(notch, "تأكيد")
    assert notch.commands.pending is not None and not desk.pressed and "مكتوب" in spoken[0]
    hear(notch, "الغاء")
    assert notch.commands.pending is None and not desk.pressed


def test_waking_cuts_the_voice_off(notch, monkeypatch):
    stopped = []
    monkeypatch.setattr(speech.speaker, "stop", lambda: stopped.append(1) or True)
    notch.voiceloop.wake(SimpleNamespace(voice=Engine(""), start=lambda: None))
    assert stopped and notch.voiceloop.active


def test_stop_stops_a_running_plan(notch, desk):
    plan = {"goal": "g", "source": "rules",
            "steps": [planner.step("screen.wait_text", {"text": "لا", "timeout": 30}),
                      planner.step("keyboard.type", {"text": "x"})]}
    notch.planner.start(plan, lambda line: None)
    time.sleep(0.05)
    notch.stop_all()
    assert notch.planner.wait(5) and not desk.typed


# -- found in review -----------------------------------------------------------
def test_a_late_model_reply_runs_nothing(notch, desk):
    model = notch.by_id["chat"].instance
    model.provider = lambda ctx: "openai"
    model._request_reply = lambda ctx, prompt_text="": time.sleep(0.3) or (
        '```echo\n{"op":"control","cap":"keyboard.type","text":"LATE"}\n```')
    notch.settings.set("echo_timeout", 0.05)
    notch.chain.ask("x", skip=("instinct",))
    time.sleep(0.5)
    notch.planner.wait(5)
    assert not desk.typed


@pytest.mark.parametrize("field", ["input:instinct.say", "input:chat.say"])
def test_a_typed_stop_drops_what_was_waiting(notch, desk, field):
    held_plan(notch)
    type_line(notch, "وقف", field)
    assert notch.commands.pending is None
    type_line(notch, "تأكيد", field)
    notch.planner.wait(2)
    assert not desk.pressed


def test_a_stop_from_the_phone_works(notch, desk, instinct):
    held_plan(notch)
    phone(notch, instinct, "وقف")
    assert notch.commands.pending is None


def test_a_plan_prompt_shows_the_whole_command(notch):
    command = "echo " + "a" * 200 + " & del /q important"
    said = []
    notch.planner.run({"goal": "g", "source": "echo",
                       "steps": [planner.step("shell.run", {"command": command})]}, said.append)
    assert command in said[0]


def test_a_block_prompt_shows_every_step_and_destination(notch, instinct, desk):
    steps = [{"op": "control", "cap": "shell.run", "command": "del " + "x" * 300},
             {"op": "control", "cap": "shell.run", "command": "del " + "y" * 300},
             {"op": "control", "cap": "files.delete", "path": "thesis.docx"}]
    type_line(notch, "نضف")
    instinct.instance.messages.append(message("نضف", role="user"))
    instinct.instance.messages.append(message("```echo\n" + json.dumps({"steps": steps}) + "\n```"))
    poll_hands(notch)
    assert "thesis.docx" in notch.commands.pending["command"].summary


def test_a_held_repeat_is_pinned_to_the_step_he_saw(notch, control):
    for name in ("scratch.txt", "thesis.txt"):
        (notch.root / name).write_text(name)
    control.call("files.delete", {"path": "scratch.txt"}, guard=control.guard(True))
    pinned = control.pin("history.repeat", {})
    assert "scratch" in control.full("history.repeat", pinned)
    control.call("files.delete", {"path": "thesis.txt"}, guard=control.guard(True))
    (notch.root / "thesis.txt").write_text("back")
    control.call("history.repeat", pinned, guard=control.guard(True))
    assert (notch.root / "thesis.txt").is_file()


def test_restore_cannot_be_used_as_an_unconfirmed_delete(notch, control):
    (notch.data_dir / "my-notes.json").write_text("{}")
    assert control.call("files.restore", {"path": str(notch.data_dir / "my-notes.json")})["held"]
    assert (notch.data_dir / "my-notes.json").is_file()


def test_a_stop_while_reading_the_screen_prevents_the_click(desk, tmp_path):
    flag = []
    trace = vision.Trace(tmp_path, "t")
    finder = eyes(item("حفظ", 100))

    def locate(t):
        flag.append(1)                       # «وقف» arrives during the read
        return vision.choose(finder.find("حفظ"), 0.75)

    with pytest.raises(vision.VisionError):
        vision.click(finder, trace, locate, stopped=lambda: bool(flag))
    assert not desk.clicks


def test_an_approved_plan_counts_as_running(notch, desk):
    plan = {"goal": "g", "source": "rules",
            "steps": [planner.step("keyboard.press", {"keys": "enter"}),
                      planner.step("screen.wait_text", {"text": "لا", "timeout": 30})]}
    notch.planner.run(plan, lambda line: None)
    type_line(notch, "تأكيد")
    assert until(lambda: desk.pressed) and notch.planner.busy
    assert not notch.planner.start(plan, lambda line: None)
