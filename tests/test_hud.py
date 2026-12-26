"""HUD: the volume key, the level it reports, and the bar in the closed pill."""
import shutil
import sys
import tempfile
import time
from unittest import mock
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.notch import Notch                                  # noqa: E402


class HudTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-hud-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_hud_is_a_skill_with_no_tab(self):
        self.assertIsNotNone(self.notch.ctx.skill("hud"))
        self.assertTrue(self.notch.by_id["hud"].hidden)
        self.assertNotIn("hud", self.notch.tabs)

    def test_a_volume_key_shows_the_bar(self):
        self.notch.command("volume_up")
        for _ in range(40):
            if self.notch.hud["left"] > 0:
                break
            time.sleep(0.02)
        self.assertGreater(self.notch.hud["left"], 0)
        self.assertEqual(self.notch.hud["kind"], "volume")

    def test_the_bar_fades_by_itself(self):
        self.notch.show_hud("volume", 0.5, seconds=0.2)
        for _ in range(30):
            self.notch.step(1 / 60.0)
        self.assertEqual(self.notch.hud["left"], 0.0)

    def test_mute_says_muted(self):
        self.notch.show_hud("volume", None, muted=True)
        self.assertTrue(self.notch.hud["muted"])

    def test_switching_it_off_keeps_the_key_quiet(self):
        self.notch.skill_settings.set("hud", "volume", False)
        self.notch.command("volume_down")
        time.sleep(0.4)
        self.assertEqual(self.notch.hud["left"], 0.0)

    def test_brightness_shows_the_level_the_display_reports(self):
        with mock.patch("echo.brightness.level", return_value=0.4):
            self.notch.command("brightness_up")
            time.sleep(0.3)
        self.assertEqual(self.notch.hud["kind"], "brightness")
        self.assertAlmostEqual(self.notch.hud["value"], 0.4)

    def test_brightness_without_a_level_shows_no_number(self):
        # A display that cannot report its brightness must not invent one.
        with mock.patch("echo.brightness.level", return_value=None):
            self.notch.command("brightness_up")
            time.sleep(0.3)
        self.assertEqual(self.notch.hud["kind"], "brightness")
        self.assertIsNone(self.notch.hud["value"])

    def test_a_new_release_shows_up_as_a_notification(self):
        self.notch.update_found({"version": "v9.9.9", "url": "u"})
        titles = [item["title"] for item in self.notch.notifications.data["items"]]
        self.assertTrue(any("v9.9.9" in title for title in titles))
        self.assertIn("v9.9.9", self.notch.flash[0])

    def test_an_update_notification_carries_its_own_install_button(self):
        self.notch.update_found({"version": "v9.9.9"})
        item = self.notch.notifications.data["items"][0]
        self.assertEqual(item["actions"], ["update"])
        skill = self.notch.by_id["notifications"].instance
        # No release asset here, so this must refuse politely instead of raising.
        self.assertTrue(skill.action(self.notch.ctx, f"install:{item['id']}", 0, 0))
        self.assertTrue(item["read"])

    def test_flipping_a_skill_setting_tells_that_skill_now(self):
        skill = self.notch.by_id["voice"]
        heard = []
        skill.instance.on_settings = lambda ctx: heard.append(True)
        self.notch.cycle_skill_field("voice", "wake_word")
        self.assertTrue(heard)

    def test_a_finished_update_check_says_what_it_found(self):
        self.notch.update_checked("Up to date", False)
        self.assertIn("Up to date", self.notch.flash[0])

    def test_an_official_skill_update_installs_itself(self):
        class FakeUpdates:
            busy = False
            found = {"media": {"version": "9.0.0"}}

            def available(self, skill):
                return self.found.get(skill.id)

        self.notch.skill_updates = FakeUpdates()
        installed = []
        self.notch.install_skill_update = lambda ident: installed.append(ident)
        media = self.notch.by_id["media"]
        media.trust = {"kind": "official"}
        self.notch.all_skills = [media]
        self.notch.auto_install_skill_updates()
        self.assertEqual(installed, ["media"])

    def test_an_unsigned_skill_update_waits_for_the_user(self):
        class FakeUpdates:
            busy = False
            found = {"media": {"version": "9.0.0"}}

            def available(self, skill):
                return self.found.get(skill.id)

        self.notch.skill_updates = FakeUpdates()
        installed = []
        self.notch.install_skill_update = lambda ident: installed.append(ident)
        media = self.notch.by_id["media"]
        media.trust = {"kind": "unofficial"}
        self.notch.all_skills = [media]
        self.notch.auto_install_skill_updates()
        self.assertEqual(installed, [])

    def test_a_media_key_still_changes_the_volume_once(self):
        # The host lets the key through; echo must never press it again.
        system = self.notch.ctx.system
        pressed = []
        original = system.volume_step
        system.volume_step = lambda direction: pressed.append(direction)
        try:
            self.notch.command("volume_up")
            time.sleep(0.3)
        finally:
            system.volume_step = original
        self.assertEqual(pressed, [])


if __name__ == "__main__":
    unittest.main()
