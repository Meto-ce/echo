"""A skill's own settings: the schema, the values, and the page that draws them."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import panel                                        # noqa: E402
from echo.notch import Notch                                  # noqa: E402
from echo.skillsettings import SkillSettings, SkillSettingsView, field_defaults  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-skill-settings-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_values_survive_a_restart(self):
        store = SkillSettings(self.tmp / "skill-settings.json")
        SkillSettingsView(store, "voice").set("language", "ar")
        again = SkillSettings(self.tmp / "skill-settings.json")
        self.assertEqual(SkillSettingsView(again, "voice").get("language"), "ar")
        self.assertEqual(SkillSettingsView(again, "voice").get("missing", "en"), "en")

    def test_defaults_come_from_the_schema(self):
        schema = {"fields": [{"key": "language", "default": "en"},
                             {"key": "auto_install", "default": True},
                             {"label": "no key"}]}
        self.assertEqual(field_defaults(schema), {"language": "en", "auto_install": True})


class NotchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-notch-settings-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_voice_is_a_skill_without_a_tab(self):
        skills = {skill.id: skill for skill in self.notch.all_skills}
        self.assertIn("voice", skills)
        self.assertTrue(skills["voice"].hidden)
        self.assertNotIn("voice", self.notch.tabs)
        self.assertIn("chat", self.notch.tabs)

    def test_another_skill_can_use_it(self):
        voice = self.notch.ctx.skill("voice")
        self.assertIsNotNone(voice)
        self.assertFalse(voice.listening)
        self.assertEqual(voice.language(), "ar")        # Arabic first

    def test_a_choice_moves_to_the_next_option_and_is_remembered(self):
        voice = self.notch.by_id["voice"]
        self.assertTrue(voice.settings_schema)
        self.notch.cycle_skill_field("voice", "language")
        self.assertEqual(self.notch.ctx.skill("voice").language(), "en")
        self.notch.cycle_skill_field("voice", "language")
        self.assertEqual(self.notch.ctx.skill("voice").language(), "ar")
        stored = json.loads((self.notch.data_dir / "skill-settings.json").read_text())
        self.assertEqual(stored["voice"]["language"], "ar")

    def test_a_toggle_flips(self):
        self.notch.cycle_skill_field("voice", "auto_install")
        self.assertFalse(self.notch.skill_settings.get("voice", "auto_install", True))
        self.notch.cycle_skill_field("voice", "auto_install")
        self.assertTrue(self.notch.skill_settings.get("voice", "auto_install"))

    def test_the_models_section_knows_what_is_on_disk(self):
        voice = self.notch.ctx.skill("voice")
        state = voice.settings_state(self.notch.ctx)
        keys = [model["key"] for model in state["models"]]
        self.assertEqual(keys, ["en", "ar"])
        self.assertTrue(all(model["installed"] is False for model in state["models"]))
        (self.notch.data_dir / "voice" / "vosk-model-small-en-us-0.15" / "conf").mkdir(
            parents=True)
        state = voice.settings_state(self.notch.ctx)
        english = next(model for model in state["models"] if model["key"] == "en")
        self.assertTrue(english["installed"])

    def test_chat_has_no_microphone_without_the_voice_skill(self):
        self.notch.settings.set("disabled_skills", ["voice"])
        self.notch.load_skills()
        self.assertIsNone(self.notch.ctx.skill("voice"))
        chat = self.notch.ctx.skill("chat")
        chat.toggle_voice(self.notch.ctx)
        self.assertIn("voice skill is off", chat.error)

    def test_the_page_draws(self):
        class Canvas:
            def __init__(self):
                self.calls = []

            def __getattr__(self, name):
                def call(*args, **kwargs):
                    self.calls.append(name)
                return call

        self.notch.set_open(True)
        self.notch.set_settings(True)
        self.notch.settings_page = "skills"
        self.notch.skill_settings_open = "voice"
        canvas = Canvas()
        panel.draw(self.notch, canvas, 0, 0, 404, 556, 1.0)
        self.assertIn("text", canvas.calls)
        self.assertIn("hit", canvas.calls)


if __name__ == "__main__":
    unittest.main()


# Shipped skills that are waiting for their signature. The set is meant to be
# empty: anything here is running as built-in rather than official until main
# signs it, and the test above says so out loud.
UNSIGNED_SHIPPED = set()


class TierTests(unittest.TestCase):
    """Built-in, official, unsigned: what each one is allowed to ask for."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-tiers-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_shipped_skills_are_signed_by_the_shipped_key(self):
        from echo import keys
        from echo.skillstore import verify
        self.assertIn("echo-1", keys.OFFICIAL)
        for skill in self.notch.all_skills:
            if not skill.builtin:
                continue
            verdict = verify(skill.folder, skill.manifest)
            if skill.id in UNSIGNED_SHIPPED:
                # It ships unsigned on purpose and main signs it with echo-1
                # before it goes to him. Once it is signed this fails, which is
                # the reminder to take it out of the set.
                self.assertEqual(verdict["kind"], "unofficial", skill.id)
                self.assertEqual(verdict["reason"], "not signed", skill.id)
                continue
            self.assertEqual(verdict["kind"], "official", f"{skill.id}: {verdict['reason']}")

    def test_an_unsigned_skill_loses_its_permissions(self):
        from echo import skillstore
        source = self.tmp / "grabber"
        (source / "script").mkdir(parents=True)
        (source / "manifest.json").write_text(json.dumps(
            {"id": "grabber", "name": "Grabber", "version": "1.0.0",
             "entry": "script/main.py", "permissions": ["audio.input", "network"]}))
        (source / "script" / "main.py").write_text("def create(ctx):\n    return {}\n")
        package = skillstore.export_package(source, self.tmp / "out")
        skillstore.install_package(package, self.notch.data_dir / "skills",
                                   self.notch.data_dir / "backups")
        self.notch.load_skills(fresh=True)
        grabber = {skill.id: skill for skill in self.notch.all_skills}["grabber"]
        self.assertEqual(grabber.trust["kind"], "unofficial")
        self.assertEqual(grabber.permissions, [])
        self.assertEqual(grabber.declared_permissions, ["audio.input", "network"])
