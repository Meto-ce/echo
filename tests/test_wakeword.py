"""The wake word: what counts as hearing it, and what the skill does about it."""
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.notch import Notch                                  # noqa: E402


def _voice_module():
    spec = importlib.util.spec_from_file_location(
        "test_voice_engine", ROOT / "skills" / "voice" / "script" / "voice.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.voice = _voice_module()

    def test_the_phrase_has_to_be_there(self):
        self.assertTrue(self.voice.matches("echo", "echo"))
        self.assertTrue(self.voice.matches("hey echo", "echo"))
        self.assertTrue(self.voice.matches("hey echo there", "hey echo"))

    def test_noise_is_not_a_wake(self):
        self.assertFalse(self.voice.matches("", "echo"))
        self.assertFalse(self.voice.matches("[unk]", "echo"))
        self.assertFalse(self.voice.matches("[unk] [unk]", "echo"))
        self.assertFalse(self.voice.matches("echo", "hey echo"))

    def test_case_and_spacing_do_not_matter(self):
        self.assertTrue(self.voice.matches("  Hey   ECHO  ", "hey echo"))


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-wake-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)
        self.voice = self.notch.ctx.skill("voice")

    def tearDown(self):
        if self.voice.watcher is not None:
            self.voice.watcher.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_it_is_off_until_he_turns_it_on(self):
        self.assertIsNone(self.voice.watcher)
        self.assertFalse(self.notch.skill_settings.get("voice", "wake_word", False))

    def test_turning_it_on_starts_a_listener_for_the_phrase(self):
        self.notch.skill_settings.set("voice", "wake_word", True)
        self.voice.sync_wake_word(self.notch.ctx)
        self.assertIsNotNone(self.voice.watcher)
        self.assertEqual(self.voice.watcher.phrase, "يا صديقي")      # Arabic first

    def test_the_phrase_can_be_the_longer_one(self):
        self.notch.skill_settings.set("voice", "wake_word", True)
        self.notch.skill_settings.set("voice", "language", "en")
        self.notch.skill_settings.set("voice", "phrase", "hey echo")
        self.voice.sync_wake_word(self.notch.ctx)
        self.assertEqual(self.voice.watcher.phrase, "hey echo")

    def test_turning_it_off_stops_the_listener(self):
        self.notch.skill_settings.set("voice", "wake_word", True)
        self.voice.sync_wake_word(self.notch.ctx)
        watcher = self.voice.watcher
        self.notch.skill_settings.set("voice", "wake_word", False)
        self.voice.sync_wake_word(self.notch.ctx)
        self.assertIsNone(self.voice.watcher)
        self.assertFalse(watcher.running)

    def test_it_goes_quiet_while_echo_is_listening(self):
        self.notch.skill_settings.set("voice", "wake_word", True)
        self.voice.sync_wake_word(self.notch.ctx)
        self.voice.voice.listening = True
        self.voice.tick(self.notch.ctx, 1 / 60.0)
        self.assertTrue(self.voice.watcher.paused)
        self.voice.voice.listening = False
        self.voice.tick(self.notch.ctx, 1 / 60.0)
        self.assertFalse(self.voice.watcher.paused)

    def test_hearing_it_listens_without_opening_the_notch(self):
        self.notch.skill_settings.set("voice", "wake_word", True)
        self.voice.sync_wake_word(self.notch.ctx)
        started = []
        self.voice.start = lambda language="": started.append(language)
        self.voice.woken(self.notch.ctx)
        self.assertEqual(started, [""])
        self.assertTrue(self.notch.voiceloop.active)
        self.assertFalse(self.notch.open)


if __name__ == "__main__":
    unittest.main()
