"""Selection: the hotkey, the text it grabs, and the action it sends to chat."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.notch import Notch                                  # noqa: E402


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-selection-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)
        self.selection = self.notch.ctx.skill("selection")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_skill_is_there_and_says_how_to_use_it(self):
        self.assertIsNotNone(self.selection)
        self.assertIn("Ctrl+Alt+S", self.selection.state(self.notch.ctx)["status"])
        self.assertEqual([action["id"] for action in
                          self.selection.state(self.notch.ctx)["actions"]],
                         ["explain", "translate", "summarize", "rewrite", "fix"])

    def test_the_hotkey_opens_it(self):
        self.notch.command("selection")
        self.assertTrue(self.notch.open)
        self.assertEqual(self.notch.active, "selection")

    def test_nothing_selected_says_so(self):
        # There is no Windows clipboard here, so the grab returns nothing and the
        # skill must say that instead of pretending.
        self.selection._grab_worker(self.notch.ctx)
        self.assertEqual(self.selection.text, "")
        self.assertIn("No text", self.selection.state(self.notch.ctx)["status"])

    def test_an_action_goes_through_chat(self):
        self.selection.text = "hello there"
        chat = self.notch.ctx.skill("chat")
        before = len(chat.messages)
        self.assertTrue(self.selection.action(self.notch.ctx, "selection.explain", 0, 0))
        self.assertEqual(len(chat.messages), before + 1)
        self.assertIn("hello there", chat.messages[-1]["text"])
        self.assertEqual(self.notch.active, "chat")

    def test_copy_and_clear(self):
        self.selection.text = "keep me"
        self.assertTrue(self.selection.action(self.notch.ctx, "selection.clear", 0, 0))
        self.assertEqual(self.selection.text, "")
        self.assertTrue(self.selection.action(self.notch.ctx, "selection.copy", 0, 0))

    def test_an_unknown_action_is_not_taken(self):
        self.assertFalse(self.selection.action(self.notch.ctx, "selection.nonsense", 0, 0))


if __name__ == "__main__":
    unittest.main()
