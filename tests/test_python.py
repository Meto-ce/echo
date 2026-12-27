import os
import shutil
import tempfile
import threading
import time
import unittest
import importlib.util
import types
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))
os.environ["ECHO_DATA"] = tempfile.mkdtemp(prefix="echo-notch-test-")

from echo.settings import SCHEMA, Settings
from echo.view import Box, layout
from echo.notifications import NotificationCentre
from echo.notch import Notch
from echo.media import EMPTY, Provider, live_position, parse_window_title


class ShelfSkillTests(unittest.TestCase):
    def test_files_are_grouped_horizontally_and_draggable(self):
        path = ROOT / "skills" / "shelf" / "script" / "main.py"
        spec = importlib.util.spec_from_file_location("echo_shelf_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        class FakeNotch:
            def __init__(self, data_dir):
                self.data_dir = data_dir
                self.draggable_items = {}

            def draggable(self, ident, file_path):
                self.draggable_items[ident] = file_path

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            files = [root / f"file-{index}.txt" for index in range(5)]
            for file in files:
                file.write_text("test", encoding="utf-8")

            notch = FakeNotch(root)
            ctx = types.SimpleNamespace(notch=notch)
            shelf = module.Shelf(ctx)
            shelf.add(ctx, [str(file) for file in files])
            state = shelf.state(ctx)

            self.assertEqual(len(state["rows"]), 2)
            self.assertEqual([len(row["files"]) for row in state["rows"]], [4, 1])
            self.assertEqual(len(notch.draggable_items), 5)
            self.assertEqual(notch.draggable_items["shelf.pick:0"], str(files[-1]))


class ChatSkillTests(unittest.TestCase):
    def test_request_uses_notrack_run(self):
        path = ROOT / "skills" / "chat" / "script" / "main.py"
        spec = importlib.util.spec_from_file_location("echo_chat_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        calls = {}
        def run(prompt, model, timeout):
            calls.update(prompt=prompt, model=model, timeout=timeout)
            return "Connected"

        module._notrack_module = types.SimpleNamespace(run=run)
        ctx = types.SimpleNamespace(settings={"chat_model": "D"})
        chat = module.ChatSkill.__new__(module.ChatSkill)
        chat.messages = [{"role": "user", "text": "Hello"}]
        chat._lock = threading.Lock()

        reply = chat._request_reply(ctx)

        self.assertEqual(reply, "Connected")
        self.assertEqual(calls["model"], "D")
        self.assertIn("You: Hello", calls["prompt"])


class SettingsTests(unittest.TestCase):
    def test_malformed_values_are_sanitized(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(
                '{"schema":2,"hover_open":"sometimes","expanded_width":9999,"motion":"wild"}',
                encoding="utf-8",
            )
            settings = Settings(path)
            self.assertEqual(settings.data["schema"], SCHEMA)
            self.assertTrue(isinstance(settings.data["hover_open"], bool))
            self.assertEqual(settings.data["expanded_width"], 760)
            self.assertEqual(settings.data["motion"], "smooth")

    def test_export_import_and_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            settings = Settings(folder / "settings.json")
            settings.set("theme", "Aurora")
            exported = folder / "export.json"
            settings.export_to(exported)
            settings.set("theme", "Black")
            self.assertTrue(settings.import_from(exported))
            self.assertEqual(settings.data["theme"], "Aurora")
            settings.reset()
            self.assertEqual(settings.data["theme"], "Black")


class ViewTests(unittest.TestCase):
    def test_slider_layout_and_hit(self):
        node = {
            "type": "slider",
            "id": "seek",
            "value": "{{progress}}",
            "height": 6,
        }
        placed = layout(node, Box(10, 20, 200, 6), {"progress": 0.5})
        self.assertEqual(placed.box.w, 200)


class NotificationCentreTests(unittest.TestCase):
    def test_add_dismiss_rule_and_dnd(self):
        with tempfile.TemporaryDirectory() as folder:
            centre = NotificationCentre(Path(folder))
            item = centre.add("Build failed", "echo CI", app="GitHub")
            self.assertIsNotNone(item)
            centre.mark_read(item["id"])
            centre.dismiss(item["id"])
            self.assertEqual(centre.data["items"], [])
            centre.set_rule("GitHub", False)
            self.assertFalse(centre.allowed("GitHub"))
            centre.set_dnd(True)
            self.assertFalse(centre.allowed("Other"))

    def test_notification_skill_is_discoverable(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "skills").mkdir()
            (root / "themes").mkdir()
            notch = Notch(ROOT)
            ids = {skill.id for skill in notch.skills}
            self.assertIn("notifications", ids)

    def test_open_close_targets(self):
        notch = Notch(ROOT)
        notch.set_open(True)
        self.assertEqual(notch.progress.target, 1.0)
        self.assertEqual(notch.dim_w.target, notch.expanded_w)
        notch.set_open(False)
        self.assertEqual(notch.progress.target, 0.0)


class FakeProvider(Provider):
    name = "fake"

    def __init__(self, **state):
        self.commands = []
        self.state = dict(EMPTY, has_session=True, title="Song", artist="Artist", playing=True,
                          position=30.0, position_at=time.monotonic(), duration=200.0,
                          can_seek=True, source="smtc", **state)

    def snapshot(self):
        return dict(self.state)

    def command(self, action):
        self.commands.append(action)
        return True


def make_notch(**state):
    notch = Notch(ROOT)
    notch.media.provider = FakeProvider(**state)
    notch.settings.set("show_media_bars", True)
    return notch


def run(notch, seconds=2.0):
    for _ in range(int(seconds * 60)):
        frame = notch.frame(1 / 60)
    return frame


def click(notch, frame, ident):
    hit = [h for h in frame["hits"] if h[0] == ident]
    assert hit, (ident, [h[0] for h in frame["hits"]])
    _, x, y, w, h = hit[-1]
    cx, cy = x + w / 2, y + h / 2
    # the topmost region at that point must be the control itself
    top = [i for i, hx, hy, hw, hh in frame["hits"] if hx <= cx < hx + hw and hy <= cy < hy + hh][-1]
    assert top == ident, (ident, top)
    notch.pointer("click", cx, cy, ident)


def fresh_notch(root=ROOT):
    """A notch with default settings of its own."""
    notch = Notch(root, data_dir=Path(tempfile.mkdtemp(prefix="echo-notch-data-")), auto_install=False)
    notch.media.provider = FakeProvider()
    return notch


def open_page(notch, page):
    notch.set_open(True)
    notch.set_settings(True)
    click(notch, run(notch), f"settings.page:{page}")
    return run(notch)


class PresenceTests(unittest.TestCase):
    def test_full_screen_modes(self):
        notch = fresh_notch()
        self.assertFalse(notch.window_state()["hide"])
        notch.set_env({"full": "window", "process": "C:\\Program Files\\VLC\\vlc.exe"})
        state = notch.window_state()
        self.assertEqual((state["hide"], state["reveal"], state["game"]), (True, True, False))
        notch.set_env({"revealed": True})
        self.assertFalse(notch.window_state()["hide"])
        notch.set_env({"revealed": False})
        notch.settings.set("fullscreen_mode", "mini")
        notch.apply_settings()
        state = notch.window_state()
        self.assertEqual((state["hide"], state["through"]), (False, True))
        self.assertEqual(run(notch)["hits"], [])          # nothing to click in mini
        notch.set_env({"full": "present"})
        self.assertTrue(notch.window_state()["hide"])
        notch.set_env({"forced": True})
        self.assertFalse(notch.window_state()["hide"])

    def test_games_are_recognised_and_stay_quiet(self):
        notch = fresh_notch()
        notch.set_env({"full": "window", "process": "D:\\SteamLibrary\\steamapps\\common\\X\\x.exe"})
        state = notch.window_state()
        self.assertEqual((state["game"], state["hide"], state["reveal"]), (True, True, False))
        notch.badge("hello")
        self.assertEqual(notch.satellites, [])
        notch.set_env({"full": "none", "process": ""})
        self.assertFalse(notch.window_state()["game"])

    def test_toggle_and_personal_game_list(self):
        notch = fresh_notch()
        notch.command("game_toggle")
        self.assertTrue(notch.window_state()["game"])
        notch.command("game_toggle")
        self.assertFalse(notch.window_state()["game"])
        notch.settings.set("game_mode", "auto")
        notch.set_env({"full": "window", "process": "C:\\Indie\\Blob.exe"})
        self.assertFalse(notch.presence["game"])
        notch.set_env({"forced": True})                   # the user brings it up over the game
        click(notch, open_page(notch, "games"), "settings.gameapp")
        self.assertEqual(notch.settings.get("game_apps"), ["blob.exe"])
        self.assertTrue(notch.presence["game"])
        self.assertFalse(notch.presence["hide"])          # settings stay on screen


class SettingsWindowTests(unittest.TestCase):
    def test_every_page_and_control_responds(self):
        notch = fresh_notch()
        for page in ("general", "look", "size", "games", "skills"):
            frame = open_page(notch, page)
            for ident, x, y, w, h in frame["hits"]:
                if ident.startswith("settings."):
                    self.assertTrue(0 <= x and x + w <= 900 and y + h <= 680, (page, ident))
        click(notch, open_page(notch, "size"), "settings.step:expanded_width:1")
        self.assertEqual(notch.settings.get("expanded_width"), 580)
        click(notch, open_page(notch, "general"), "settings.flip:badges")
        self.assertFalse(notch.settings.get("badges"))
        click(notch, open_page(notch, "general"), "settings.flip:autostart")
        self.assertEqual(notch.outbox, [{"t": "autostart", "on": True}])
        click(notch, open_page(notch, "size"), "settings.resetsize")
        self.assertEqual(notch.settings.get("expanded_width"), 560)


class SkillsManagerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        for name in ("skills", "themes"):
            shutil.copytree(ROOT / name, self.root / name,
                            ignore=shutil.ignore_patterns("__pycache__"))

    def tearDown(self):
        self.folder.cleanup()

    def test_off_on_and_reorder_keep_other_skills_running(self):
        notch = fresh_notch(self.root)
        timer = notch.by_id["timer"]
        click(notch, open_page(notch, "skills"), "settings.skill:media")
        self.assertNotIn("media", notch.tabs)
        self.assertIs(notch.by_id["timer"], timer)
        click(notch, run(notch), "settings.skill:media")
        self.assertIn("media", notch.tabs)
        second = notch.tabs[1]
        click(notch, run(notch), f"settings.skillmove:{second}:-1")
        self.assertEqual(notch.tabs[0], second)

    def test_everything_off(self):
        notch = fresh_notch(self.root)
        notch.settings.set("disabled_skills", list(notch.tabs))
        notch.load_skills()
        notch.set_open(True)
        run(notch)
        notch.pointer("wheel", 450, 1)
        notch.notify("Title", "Body")
        run(notch)

    def test_new_skill_and_broken_skill(self):
        notch = fresh_notch(self.root)
        click(notch, open_page(notch, "skills"), "settings.skillnew")
        self.assertIn("my-skill-1", notch.tabs)
        self.assertEqual(notch.by_id["my-skill-1"].error, "")
        notch.set_settings(False)
        notch.set_open(True)
        notch.select("my-skill-1")
        click(notch, run(notch), "my-skill-1.add")
        self.assertEqual(notch.by_id["my-skill-1"].instance.count, 1)
        (self.root / "skills" / "my-skill-1" / "manifest.json").write_text("{", encoding="utf-8")
        click(notch, open_page(notch, "skills"), "settings.skillreload")
        broken = [skill for skill in notch.all_skills if skill.folder.name == "my-skill-1"][0]
        self.assertIn("manifest.json", broken.error)


class MediaTests(unittest.TestCase):
    def test_open_player_buttons_reach_the_player(self):
        for height in (220, 268, 440):
            notch = make_notch()
            notch.settings.set("expanded_height", height)
            notch.active = "media"
            notch.set_open(True)
            frame = run(notch)
            for ident in ("media.prev", "media.playpause", "media.next", "media.seek"):
                click(notch, frame, ident)
            commands = notch.media.provider.commands
            self.assertEqual(commands[:3], ["prev", "playpause", "next"])
            self.assertTrue(commands[3].startswith("seek:"), commands)

    def test_collapsed_bars_and_hover_controls(self):
        notch = make_notch()
        frame = run(notch)
        click(notch, frame, "media.playpause")          # the bars themselves
        self.assertFalse(notch.open)
        notch.pointer("enter", 450, 18)
        frame = run(notch, 1.0)
        for ident in ("media.prev", "media.playpause", "media.next"):
            click(notch, frame, ident)
        self.assertFalse(notch.open, "a control must not also open the notch")
        self.assertEqual(notch.media.provider.commands[-3:], ["prev", "playpause", "next"])

    def test_controls_do_not_move_after_a_click(self):
        notch = make_notch()
        notch.pointer("enter", 603, 18)
        before = run(notch, 1.0)
        click(notch, before, "media.next")
        after = run(notch, 0.3)
        buttons = lambda f: [h for h in f["hits"] if h[0].startswith("media.")]
        self.assertEqual(buttons(before), buttons(after))

    def test_bars_move_while_playing_and_rest_when_paused(self):
        def bars(notch):
            return [op for op in notch.frame(1 / 60)["ops"] if op[0] == "rrect" and op[3] == 3.0]
        notch = make_notch()
        run(notch)
        first = bars(notch)
        run(notch, 0.25)
        self.assertNotEqual(first, bars(notch))
        notch.media.provider.state["playing"] = False
        run(notch, 4.0)
        self.assertTrue(all(op[4] <= 3.1 for op in bars(notch)))

    def test_position_is_extrapolated_only_while_playing(self):
        state = {"playing": True, "position": 10.0, "position_at": 100.0, "duration": 12.0}
        self.assertEqual(live_position(state, 101.0), 11.0)
        self.assertEqual(live_position(state, 500.0), 12.0)
        state["playing"] = False
        self.assertEqual(live_position(state, 500.0), 10.0)

    def test_window_titles(self):
        self.assertEqual(parse_window_title("Artist - Track - YouTube - Google Chrome"),
                         ("YouTube", "Artist", "Track"))
        self.assertIsNone(parse_window_title("Inbox - Google Chrome"))


class StabilityTests(unittest.TestCase):
    def test_hover_survives_a_short_gap_then_closes(self):
        notch = make_notch()
        notch.pointer("enter", 450, 18)
        run(notch, 0.5)
        notch.pointer("leave", 0, 0)
        run(notch, 0.1)
        self.assertTrue(notch.hovering)
        run(notch, 0.5)
        self.assertFalse(notch.hovering)

    def test_tab_switches_are_not_stored_as_notifications(self):
        notch = make_notch()
        notch.notifications.clear()
        notch.select("system")
        notch.select("timer")
        self.assertEqual(notch.notifications.data["items"], [])

    def test_timer_uses_real_time_and_notifies(self):
        notch = make_notch()
        notch.notifications.clear()
        timer = notch.by_id["timer"]
        timer.action(notch.ctx, "toggle", 0, 0)
        self.assertRegex(timer.pill(notch.ctx), r"^\d\d:\d\d$")
        timer.instance.deadline = time.monotonic() - 1
        timer.tick(notch.ctx, 0.0)
        self.assertEqual(notch.notifications.data["items"][0]["title"], "Timer finished")

    def test_content_never_leaves_the_notch(self):
        notch = make_notch()
        for n in range(20):
            notch.notifications.add(f"item {n}", "body")
        notch.set_open(True)
        for tab in notch.tabs:
            notch.select(tab)
            frame = run(notch, 1.5)
            x, y, w, h = frame["shape"]
            for ident, hx, hy, hw, hh in frame["hits"]:
                if ident.startswith(tab + "."):
                    self.assertLessEqual(hy + hh, y + h + 1, (tab, ident))


if __name__ == "__main__":
    unittest.main()


def test_a_view_declared_field_can_be_clicked_and_typed():
    """A skill that only ships view.json must still get a working field.

    The field is drawn by the renderer, so the renderer is what has to register
    the hit and the keyboard: passing notch=None there left the field dead.
    """
    notch = fresh_notch()
    notch.pinned = True
    notch.set_open(True)
    notch.select("note")
    frame = run(notch, 0.5)
    click(notch, frame, "input:note.write")
    assert notch.typing and notch.field_id == "input:note.write"
    for ch in "hi":
        notch.key(ord(ch))
    assert notch.field_text("input:note.write") == "hi"

    # Enter hands the text to the skill's own action(), which is what saves it.
    notch.key(code="enter")
    saved = (notch.data_dir / "notes.txt").read_text(encoding="utf-8")
    assert "hi" in saved
    assert notch.field_text("input:note.write") == ""   # cleared, ready for the next


def test_the_caret_is_the_insertion_point_not_the_end_of_the_line():
    """The host draws the field, so what Python sends is the caret index."""
    from echo.canvas import Canvas
    from echo.view import Box

    notch = fresh_notch()
    ident = "input:test.say"
    notch.field_values[ident] = "hello"
    notch.begin_typing(ident)
    notch.field_caret = 2
    notch.time = 0.0                       # caret visible on this frame

    canvas = Canvas()
    notch.input_widget(canvas, Box(0, 0, 300, 30), ident)
    op = [o for o in canvas.ops if o[0] == "field"][-1]
    assert op[7] == "hello"
    assert op[8] == 2, "the caret must be where the insertion point is"

    # A non-focused field carries no caret at all.
    notch.end_typing()
    canvas = Canvas()
    notch.input_widget(canvas, Box(0, 0, 300, 30), ident)
    assert [o for o in canvas.ops if o[0] == "field"][-1][8] == -1


def test_the_field_op_carries_its_colours_in_the_order_the_host_reads_them():
    """Index drift here paints the field in the border colour - silently."""
    from echo.canvas import Canvas

    canvas = Canvas()
    canvas.field(0, 0, 100, 30, 9, 11.5, "hi", 2,
                 "#111111ff", "#222222ff", "#333333ff", "#444444ff", "type")
    op = canvas.ops[-1]
    assert op[0] == "field" and len(op) == 14
    assert op[7] == "hi" and op[8] == 2
    assert op[9] == "#111111ff"        # background
    assert op[10] == "#222222ff"       # border
    assert op[11] == "#333333ff"       # text
    assert op[12] == "#444444ff"       # placeholder colour
    assert op[13] == "type"            # placeholder text


def test_a_file_dropped_on_the_notch_parks_on_the_shelf_and_can_be_dragged_out():
    notch = fresh_notch()
    report = notch.data_dir / "report.pdf"
    report.write_bytes(b"x" * 4096)

    notch.dropped([str(report)])
    assert notch.active == "shelf" and notch.open

    frame = run(notch, 0.5)
    ids = [h[0] for h in frame["hits"]]
    assert "shelf.pick:0" in ids, ids
    assert notch.drag_payload.get("shelf.pick:0") == str(report)

    # Press on the row and move: that is a drag out, not a click.
    hit = [h for h in frame["hits"] if h[0] == "shelf.pick:0"][-1]
    _, x, y, w, h = hit
    notch.pointer("down", x + 5, y + 5, "shelf.pick:0")
    notch.pointer("move", x + 40, y + 30)
    assert {"t": "drag", "path": str(report)} in notch.outbox


def test_the_shelf_forgets_a_file_that_is_gone():
    notch = fresh_notch()
    report = notch.data_dir / "gone.txt"
    report.write_text("bye", encoding="utf-8")
    notch.dropped([str(report)])
    report.unlink()

    frame = run(notch, 0.4)
    assert not [h for h in frame["hits"] if h[0].startswith("shelf.pick:")]


def test_the_chat_scrolls_and_offers_a_microphone():
    notch = fresh_notch()
    chat = notch.by_id["chat"].instance
    chat.messages = [{"role": "user" if i % 2 else "assistant", "text": f"m{i}"}
                     for i in range(10)]

    notch.pinned = True
    notch.set_open(True)
    notch.select("chat")
    frame = run(notch, 0.4)
    ids = [h[0] for h in frame["hits"]]
    assert "chat.mic" in ids and "chat.send" in ids, ids

    # newest messages first, then the wheel walks back through the history
    state = chat.state(notch.ctx)
    assert state["messages"][-1]["text"] == "m9"
    assert notch.by_id["chat"].wheel(notch.ctx, 1) is True
    assert chat.state(notch.ctx)["messages"][-1]["text"] == "m8"


class MockBrainTests(unittest.TestCase):
    """mock: reads a sentence, answers from memory, learns what it is told."""

    def brain(self):
        import tempfile
        from echo.mock import Brain
        return Brain(Path(tempfile.mkdtemp(prefix="echo-mock-")))

    def test_it_reads_the_dimensions_of_a_sentence(self):
        brain = self.brain()
        tired = brain.read("انا تعبان ومش قادر")
        self.assertGreater(tired["tiredness"], 0.9)
        self.assertIn("rest", tired)
        bored = brain.read("زهقت خاالص عايز اتكلم")
        self.assertIn("boredom", bored)
        self.assertIn("chat", bored)

    def test_it_answers_from_what_it_learned_and_scores_the_answer(self):
        brain = self.brain()
        brain.learn("انا تعبان", "ارتاح شوية يا كوتي")
        reply, confidence = brain.answer("انا تعبان قوي")
        self.assertEqual(reply, "ارتاح شوية يا كوتي")
        self.assertGreater(confidence, 0.3)

        # a thanks after it makes that phrase count as landed
        brain.settle("شكرا يا كوتي")
        entry = brain.store.dictionary["ارتاح شوية يا كوتي"]
        self.assertEqual(entry["wins"], 1)

    def test_it_does_not_answer_what_it_has_never_met(self):
        brain = self.brain()
        reply, confidence = brain.answer("hello there")
        self.assertEqual(reply, "")
        self.assertEqual(confidence, 0.0)


class MockCommandTests(unittest.TestCase):
    def test_volume_words_become_an_action(self):
        from echo.mock import commands

        class System:
            def __init__(self):
                self.steps = []

            def volume_step(self, direction):
                self.steps.append(direction)

            def toggle_mute(self):
                self.steps.append("mute")

        class Notch:
            system = System()

        class Ctx:
            notch = Notch()

        handled, reply = commands.run(Ctx(), "ارفع الصوت شوية")
        self.assertTrue(handled)
        self.assertEqual(Ctx.notch.system.steps, [1])
        self.assertTrue(reply)

        handled, _ = commands.run(Ctx(), "اكتم")
        self.assertEqual(Ctx.notch.system.steps[-1], "mute")


class MockIntegrationTests(unittest.TestCase):
    """echo and mock find each other and use each other."""

    def test_the_notch_attaches_mock_and_mock_sees_the_skills(self):
        notch = fresh_notch()
        self.assertIsNotNone(notch.mock, "mock should live in the core")
        capabilities = notch.mock.capabilities()
        self.assertIn("mute", capabilities["commands"])
        self.assertIn("chat", capabilities["skills"])

    def test_mock_drives_an_installed_skill(self):
        notch = fresh_notch()
        self.assertTrue(notch.mock.use_skill("note", "grab"), "mock should drive a skill")
        self.assertFalse(notch.mock.use_skill("no-such-skill", "grab"))

    def test_mock_asks_echo_when_it_does_not_know(self):
        notch = fresh_notch()
        asked = {}

        def fake_model(text):
            asked["text"] = text
            return "the model's answer"

        notch.mock.ask_echo = fake_model
        self.assertTrue(notch.mock.can_ask_echo())
        self.assertEqual(notch.mock.ask("something new"), "the model's answer")
        self.assertEqual(asked["text"], "something new")

        thought = notch.mock.think("something new")
        self.assertFalse(thought.handled)


def test_chat_rules_and_provider_come_from_its_own_settings():
    import importlib.util as _ilu
    import threading as _threading
    import types
    path = ROOT / "skills" / "chat" / "script" / "main.py"
    spec = _ilu.spec_from_file_location("echo_chat_settings_test", path)
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Store:
        def __init__(self, values):
            self.values = values

        def get(self, key, default=None):
            return self.values.get(key, default)

    values = {"provider": "notrack", "model": "D", "rules": "Reply in Egyptian Arabic."}
    ctx = types.SimpleNamespace(
        settings={"chat_model": ""},
        skill_settings=lambda name: Store(values),
        skill_defaults=lambda name: {})
    chat = module.ChatSkill.__new__(module.ChatSkill)
    chat.messages = [{"role": "user", "text": "Hello"}]
    chat._lock = _threading.Lock()

    assert chat.provider(ctx) == "notrack"
    assert chat._config(ctx) == "D"
    assert "Reply in Egyptian Arabic." in chat._system(ctx)
    assert "Reply in Egyptian Arabic." in chat._prompt(ctx)


def test_chat_can_speak_to_google_ai_studio():
    import importlib.util as _ilu
    import threading as _threading
    import types as _types
    path = ROOT / "skills" / "chat" / "script" / "main.py"
    spec = _ilu.spec_from_file_location("echo_chat_google_test", path)
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Store:
        def __init__(self, values):
            self.values = values

        def get(self, key, default=None):
            return self.values.get(key, default)

    posted = {}

    class Answer:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "أهلاً"}]}}]}

    class Models:
        status_code = 200

        def json(self):
            return {"models": [
                {"name": "models/gemini-9.0-pro",
                 "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-9.1-flash",
                 "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding",
                 "supportedGenerationMethods": ["embedContent"]},
            ]}

    def post(url, headers=None, json=None, timeout=None):
        posted.update(url=url, headers=headers, body=json)
        return Answer()

    fake = _types.SimpleNamespace(
        post=post, get=lambda url, params=None, timeout=None: Models())
    import sys as _sys
    previous = _sys.modules.get("requests")
    _sys.modules["requests"] = fake
    try:
        values = {"provider": "google", "api_key": "k", "model": ""}
        ctx = _types.SimpleNamespace(settings={},
                                     skill_settings=lambda name: Store(values),
                                     skill_defaults=lambda name: {})
        chat = module.ChatSkill.__new__(module.ChatSkill)
        chat.messages = []
        chat._lock = _threading.Lock()
        assert chat._request_reply(ctx, "hello") == "أهلاً"
        # No model was typed, so it asked Google and took a flash model.
        assert "gemini-9.1-flash:generateContent" in posted["url"]
        assert posted["headers"]["x-goog-api-key"] == "k"
    finally:
        if previous is None:
            _sys.modules.pop("requests", None)
        else:
            _sys.modules["requests"] = previous


class NotificationIntegrationTests(unittest.TestCase):
    def test_windows_notifications_are_handed_to_ui_thread(self):
        notch = fresh_notch()
        notch.on_windows_notification({
            "external_id": "42", "app": "WhatsApp", "title": "New message",
            "body": "Hello", "chat": "whatsapp", "chat_app": "WhatsApp", "time": 1234567890,
        })
        self.assertEqual(notch.notifications.data["items"], [])
        notch.step(1 / 60)
        item = notch.notifications.data["items"][0]
        self.assertEqual(item["app"], "WhatsApp")
        self.assertEqual(item["external_id"], "42")
        self.assertEqual(item["source"], "windows")
        self.assertEqual(item["time"], 1234567890)
        self.assertEqual(notch.toast["title"], "New message")

    def test_dnd_keeps_history_but_suppresses_the_notch_toast(self):
        notch = fresh_notch()
        notch.notifications.set_dnd(True)
        notch.on_windows_notification({"app": "Telegram", "title": "Ping", "body": "Hi"})
        notch.step(1 / 60)
        self.assertEqual(notch.notifications.data["items"][0]["title"], "Ping")
        self.assertIsNone(notch.toast)

    def test_app_icon_draws_consistent_vector_mark(self):
        from echo.canvas import Canvas, app_icon
        canvas = Canvas()
        app_icon(canvas, "WhatsApp Desktop", 20, 20, 28)
        self.assertTrue(any(op[0] == "circle" for op in canvas.ops))
        self.assertTrue(any(op[0] in ("rrect", "line", "tri", "ring", "path") for op in canvas.ops))
