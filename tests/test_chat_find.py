"""/find: looking back through everything that was said in the chat."""
import importlib.util
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "echo_chat_test", ROOT / "skills" / "chat" / "script" / "main.py")
chat = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(chat)


class Notch:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.mock = None


class Ctx:
    def __init__(self, data_dir):
        self.notch = Notch(data_dir)
        self.settings = {}

    def skill_settings(self, skill_id):
        return {}

    def skill_defaults(self, skill_id):
        return {}

    def skill(self, skill_id):
        return None


def fresh():
    folder = Path(tempfile.mkdtemp(prefix="echo-chat-find-"))
    ctx = Ctx(folder)
    return ctx, chat.ChatSkill(ctx)


def test_history_keeps_more_than_the_screen():
    ctx, skill = fresh()
    for index in range(60):
        skill._archive(ctx, "user", f"message {index}")
    stored = (ctx.notch.data_dir / "chat-history.jsonl").read_text().splitlines()
    assert len(stored) == 60
    assert len(skill.messages) <= 40


def test_find_returns_the_matching_lines_oldest_first():
    ctx, skill = fresh()
    skill._archive(ctx, "user", "عايز أعدل الـ installer")
    skill._archive(ctx, "assistant", "ال installer محتاج icon جديد")
    skill._archive(ctx, "user", "الكارت بقى في تاب System")
    found = skill.find(ctx, "installer")
    lines = found.split(" | ")
    assert len(lines) == 2
    assert "عايز أعدل" in lines[0]
    assert "محتاج icon" in lines[1]


def test_find_is_case_insensitive_and_says_who_spoke():
    ctx, skill = fresh()
    skill._archive(ctx, "user", "The GPU meter works")
    found = skill.find(ctx, "gpu meter")
    assert "أنا" in found


def test_find_returns_at_most_four_on_one_line():
    ctx, skill = fresh()
    for index in range(12):
        skill._archive(ctx, "user", f"note number {index} about the notch")
    found = skill.find(ctx, "notch")
    assert len(found.split(" | ")) == 4
    assert "\n" not in found


def test_nothing_found_is_empty():
    ctx, skill = fresh()
    skill._archive(ctx, "user", "hello")
    assert skill.find(ctx, "nothing like this") == ""
    assert skill.find(ctx, "") == ""


def test_the_command_answers_in_the_thread():
    ctx, skill = fresh()
    skill._archive(ctx, "user", "بخصوص الـ search skill")
    assert skill._find(ctx, "/find search") is True
    assert "search skill" in skill.messages[-1]["text"]
    assert skill._find(ctx, "/find nothing-here") is True
    assert "مفيش حاجة" in skill.messages[-1]["text"]


def test_an_empty_query_asks_for_words():
    ctx, skill = fresh()
    assert skill._find(ctx, "/find ") is True
    assert "بعد /find" in skill.messages[-1]["text"]


def test_history_is_capped():
    ctx, skill = fresh()
    skill.HISTORY_LIMIT = 10
    for index in range(40):
        skill._archive(ctx, "user", f"line {index}")
    stored = (ctx.notch.data_dir / "chat-history.jsonl").read_text().splitlines()
    assert len(stored) <= 10
    assert json.loads(stored[-1])["text"] == "line 39"


def test_help_lists_the_commands():
    ctx, skill = fresh()
    assert skill._commands(ctx, "/help") is True
    said = skill.messages[-1]["text"]
    assert "/search" in said and "/find" in said and "/clear" in said


def test_clear_empties_the_screen_but_keeps_the_history():
    ctx, skill = fresh()
    skill._archive(ctx, "user", "قديم خالص")
    skill.messages = [{"role": "user", "text": "قديم خالص"}]
    assert skill._commands(ctx, "/clear") is True
    assert all("قديم خالص" not in m["text"] for m in skill.messages)
    assert "قديم خالص" in skill.find(ctx, "قديم")


def test_a_plain_question_is_not_a_command():
    ctx, skill = fresh()
    assert skill._commands(ctx, "help me with python") is False
