"""Official and Unofficial: the two words a skill's badge uses, and its colour.

The words follow the signature, not the folder a skill came from, so a skill
that ships with echo and carries no signature says so instead of borrowing the
word "Official".
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(ROOT / "tools"))

import skill_sign                                            # noqa: E402
from echo import panel, skillstore                            # noqa: E402
from echo.canvas import Canvas, fade                          # noqa: E402
from echo.notch import Notch                                  # noqa: E402


def note_for(canvas, word: str):
    """The op that draws a skill's second line, the one with the badge on it."""
    for op in canvas.ops:
        if op[0] == "text" and str(op[1]).startswith(word):
            return op
    return None


class WordTests(unittest.TestCase):
    def test_a_signed_skill_is_official_and_everything_else_is_not(self):
        self.assertEqual(skillstore.tier("official"), "official")
        self.assertEqual(skillstore.tier("unofficial"), "unofficial")
        self.assertEqual(skillstore.tier("built-in"), "unofficial")
        self.assertEqual(skillstore.tier(""), "unofficial")
        self.assertEqual(skillstore.tier(None), "unofficial")

    def test_the_words_exist_in_both_languages(self):
        self.assertEqual(skillstore.tier_label("official"), "Official")
        self.assertEqual(skillstore.tier_label("unofficial"), "Unofficial")
        self.assertEqual(skillstore.tier_label("built-in"), "Unofficial")
        self.assertEqual(skillstore.tier_label("official", "ar"), "رسمي")
        self.assertEqual(skillstore.tier_label("built-in", "ar-EG"), "غير رسمي")
        self.assertEqual(skillstore.tier_label("official", "en-GB"), "Official")

    def test_the_old_words_are_gone_from_the_interface(self):
        for name in ("panel.py", "skillstore.py", "notch.py"):
            text = (ROOT / "python" / "echo" / name).read_text(encoding="utf-8")
            self.assertNotIn('"Built-in"', text, name)
            self.assertNotIn('"Unsigned"', text, name)


class BadgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-tiers-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def page(self) -> Canvas:
        canvas = Canvas()
        self.notch.set_open(True)
        self.notch.set_settings(True)
        self.notch.settings_page = "skills"
        self.notch.pending_skill = None
        self.notch.skill_settings_open = ""
        self.notch.skill_page = 0
        panel.draw(self.notch, canvas, 0, 0, 404, 556, 1.0)
        return canvas

    def first_skill(self):
        return self.notch.all_skills[0]

    def test_a_signed_skill_reads_official_in_green(self):
        skill = self.first_skill()
        skill.trust = {"kind": "official", "reason": "signed by echo-1", "key": "echo-1"}
        note = note_for(self.page(), "Official")
        self.assertIsNotNone(note)
        self.assertEqual(note[7], fade(self.notch.theme.color("success"), 1.0))

    def test_a_skill_that_ships_unsigned_reads_unofficial_in_red(self):
        skill = self.first_skill()
        skill.trust = {"kind": "built-in", "reason": "not signed", "key": ""}
        note = note_for(self.page(), "Unofficial")
        self.assertIsNotNone(note)
        self.assertIn("ships with echo, not signed", note[1])
        self.assertEqual(note[7], fade(self.notch.theme.color("danger"), 1.0))

    def test_an_imported_unsigned_skill_reads_unofficial_in_red(self):
        skill = self.first_skill()
        skill.builtin = False                       # as an imported zip arrives
        skill.trust = {"kind": "unofficial", "reason": "not signed", "key": ""}
        skill.declared_permissions = list(skill.permissions)
        note = note_for(self.page(), "Unofficial")
        self.assertIsNotNone(note)
        self.assertIn("its permissions are ignored", note[1])
        self.assertEqual(note[7], fade(self.notch.theme.color("danger"), 1.0))


class TrustTests(unittest.TestCase):
    """What each tier is allowed to do, after the badge started telling the truth."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-trust-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_shipped_skill_keeps_its_permissions_even_unsigned(self):
        skill = self.notch.all_skills[0]
        manifest = json.loads((skill.folder / "manifest.json").read_text(encoding="utf-8"))
        manifest.pop("signature", None)
        (skill.folder / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        self.notch.load_skills(fresh=True)          # the manifest on disk changed
        again = self.notch.by_id[skill.id]
        self.assertEqual(skillstore.tier(again.trust["kind"]), "unofficial")
        self.assertEqual(again.permissions, again.declared_permissions)
        self.assertTrue(again.permissions)

    def test_a_shipped_skill_that_is_signed_becomes_official(self):
        skill = self.notch.all_skills[0]
        key = skill_sign.generate(1024)
        skill_sign.sign(skill.folder, key, "test-1")
        self.notch.settings.set("trusted_keys", {"test-1": {"n": key["n"], "e": key["e"]}})
        self.notch.load_skills(fresh=True)          # the manifest on disk changed
        again = self.notch.by_id[skill.id]
        self.assertEqual(again.trust["kind"], "official")
        self.assertEqual(skillstore.tier(again.trust["kind"]), "official")

    def test_an_imported_unsigned_skill_loses_its_permissions(self):
        source = self.tmp / "grabber"
        (source / "script").mkdir(parents=True)
        (source / "manifest.json").write_text(json.dumps(
            {"id": "grabber", "name": "Grabber", "version": "1.0.0", "entry": "script/main.py",
             "permissions": ["audio.input", "network"]}), encoding="utf-8")
        (source / "script" / "main.py").write_text("def create(ctx):\n    return {}\n",
                                                   encoding="utf-8")
        package = skillstore.export_package(source, self.tmp / "out")
        skillstore.install_package(package, self.notch.data_dir / "skills",
                                   self.notch.data_dir / "backups")
        self.notch.load_skills(fresh=True)
        grabber = self.notch.by_id["grabber"]
        self.assertEqual(grabber.trust["kind"], "unofficial")
        self.assertEqual(grabber.permissions, [])
        self.assertEqual(grabber.declared_permissions, ["audio.input", "network"])


if __name__ == "__main__":
    unittest.main()
