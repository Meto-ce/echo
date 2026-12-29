"""Skills as packages: import, export, signatures and updates."""
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(ROOT / "tools"))

import skill_sign                                            # noqa: E402
from echo import skillstore                                  # noqa: E402
from echo.skills import discover                             # noqa: E402


def a_skill(folder: Path, ident: str = "demo", version: str = "1.0.0") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(
        {"id": ident, "name": ident.title(), "version": version, "icon": "circle",
         "entry": "script/main.py", "permissions": ["media.read"]}), encoding="utf-8")
    (folder / "script").mkdir(exist_ok=True)
    (folder / "script" / "main.py").write_text("def create(ctx):\n    return {}\n",
                                              encoding="utf-8")
    return folder


def zipped(folder: Path, target: Path, prefix: str = "") -> Path:
    with zipfile.ZipFile(target, "w") as bundle:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                name = f"{prefix}/{path.relative_to(folder).as_posix()}" if prefix \
                    else path.relative_to(folder).as_posix()
                bundle.write(path, name)
    return target


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-skill-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_export_then_install(self):
        source = a_skill(self.tmp / "source")
        package = skillstore.export_package(source, self.tmp / "out")
        self.assertTrue(package.name.endswith("demo-1.0.0.zip"))
        manifest, prefix = skillstore.read_package(package)
        self.assertEqual(manifest["id"], "demo")
        self.assertEqual(prefix, "demo")
        result = skillstore.install_package(package, self.tmp / "skills",
                                            self.tmp / "backups")
        self.assertEqual(result["id"], "demo")
        self.assertEqual(result["kind"], "unofficial")
        self.assertTrue((self.tmp / "skills" / "demo" / "manifest.json").is_file())

    def test_install_keeps_the_old_version(self):
        package = skillstore.export_package(a_skill(self.tmp / "one"), self.tmp / "out")
        skillstore.install_package(package, self.tmp / "skills", self.tmp / "backups")
        package = skillstore.export_package(
            a_skill(self.tmp / "two", version="2.0.0"), self.tmp / "out2")
        result = skillstore.install_package(package, self.tmp / "skills", self.tmp / "backups")
        self.assertEqual(result["previous"], "1.0.0")
        self.assertTrue(any("demo-1.0.0" in path.name
                            for path in (self.tmp / "backups").iterdir()))
        self.assertEqual(json.loads((self.tmp / "skills" / "demo" / "manifest.json")
                                    .read_text())["version"], "2.0.0")

    def test_a_bad_id_is_refused(self):
        folder = a_skill(self.tmp / "evil", ident="../escape")
        package = zipped(folder, self.tmp / "evil.zip")
        with self.assertRaises(skillstore.PackageError):
            skillstore.install_package(package, self.tmp / "skills", self.tmp / "backups")
        self.assertFalse((self.tmp / "escape").exists())

    def test_a_zip_that_climbs_out_is_refused(self):
        package = self.tmp / "climb.zip"
        with zipfile.ZipFile(package, "w") as bundle:
            bundle.writestr("manifest.json", json.dumps({"id": "climb", "version": "1.0.0"}))
            bundle.writestr("../outside.txt", "nope")
        with self.assertRaises(skillstore.PackageError):
            skillstore.install_package(package, self.tmp / "skills", self.tmp / "backups")

    def test_what_counts_as_a_skill(self):
        package = zipped(a_skill(self.tmp / "yes"), self.tmp / "yes.zip")
        self.assertTrue(skillstore.looks_like_skill(package))
        plain = self.tmp / "no.zip"
        with zipfile.ZipFile(plain, "w") as bundle:
            bundle.writestr("readme.txt", "hello")
        self.assertFalse(skillstore.looks_like_skill(plain))


class SignatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-sign-test-"))
        self.key = skill_sign.generate(1024)
        self.trusted = {"test-1": {"n": self.key["n"], "e": self.key["e"]}}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_signing_makes_it_official(self):
        folder = a_skill(self.tmp / "signed")
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(skillstore.verify(folder, manifest, self.trusted)["kind"], "unofficial")
        skill_sign.sign(folder, self.key, "test-1")
        manifest = json.loads((folder / "manifest.json").read_text())
        verdict = skillstore.verify(folder, manifest, self.trusted)
        self.assertEqual(verdict["kind"], "official")
        self.assertEqual(verdict["key"], "test-1")

    def test_changing_a_file_breaks_the_signature(self):
        folder = a_skill(self.tmp / "tampered")
        skill_sign.sign(folder, self.key, "test-1")
        (folder / "script" / "main.py").write_text("def create(ctx):\n    return {'x': 1}\n")
        manifest = json.loads((folder / "manifest.json").read_text())
        verdict = skillstore.verify(folder, manifest, self.trusted)
        self.assertEqual(verdict["kind"], "unofficial")
        self.assertIn("does not match", verdict["reason"])

    def test_an_unknown_key_is_not_official(self):
        folder = a_skill(self.tmp / "stranger")
        skill_sign.sign(folder, self.key, "someone-else")
        manifest = json.loads((folder / "manifest.json").read_text())
        verdict = skillstore.verify(folder, manifest, self.trusted)
        self.assertEqual(verdict["kind"], "unofficial")
        self.assertIn("not trusted", verdict["reason"])


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-folders-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_both_folders_load_and_imported_is_not_builtin(self):
        shipped = self.tmp / "skills"
        imported = self.tmp / "data" / "skills"
        a_skill(shipped / "media", ident="media")
        a_skill(imported / "mine", ident="mine")
        skills = discover([shipped, imported], None)
        by_id = {skill.id: skill for skill in skills}
        self.assertEqual(set(by_id), {"media", "mine"})
        self.assertTrue(by_id["media"].builtin)
        self.assertFalse(by_id["mine"].builtin)

    def test_the_first_folder_wins(self):
        shipped = self.tmp / "skills"
        imported = self.tmp / "data" / "skills"
        a_skill(shipped / "same", ident="same", version="1.0.0")
        a_skill(imported / "same", ident="same", version="9.0.0")
        skills = discover([shipped, imported], None)
        self.assertEqual(len(skills), 1)
        self.assertEqual(skills[0].version, "1.0.0")


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-skill-update-"))
        self.skills = self.tmp / "skills"
        self.folder = a_skill(self.skills / "demo", version="1.0.0")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_skill_says_where_its_updates_come_from(self):
        skill = discover(self.skills, None)[0]
        self.assertEqual(skillstore.SkillUpdates(self.skills, self.tmp / "d")
                         .source_of(skill), {})
        skill.manifest["update"] = {"repo": "Meto-ce/echo-skill-demo"}
        self.assertEqual(skillstore.SkillUpdates(self.skills, self.tmp / "d")
                         .source_of(skill)["repo"], "Meto-ce/echo-skill-demo")

    def test_without_a_source_it_looks_for_its_own_zip_in_the_app_releases(self):
        skill = discover(self.skills, None)[0]
        updates = skillstore.SkillUpdates(self.skills, self.tmp / "d",
                                          default_repo="Meto-ce/echo")
        source = updates.source_of(skill)
        self.assertEqual(source["repo"], "Meto-ce/echo")
        self.assertEqual(source["asset"], "demo.zip")
        release = {"assets": [{"name": "echo_2.0.0.zip",
                               "browser_download_url": "wrong"},
                              {"name": "demo.zip", "browser_download_url": "right"}]}
        self.assertEqual(updates._asset(release, "demo.zip", exact=True), ("demo.zip", "right"))
        self.assertEqual(updates._asset({"assets": release["assets"][:1]}, "demo.zip",
                                        exact=True), ("", ""))

    def test_only_a_newer_version_is_offered(self):
        updates = skillstore.SkillUpdates(self.skills, self.tmp / "data")
        skill = discover(self.skills, None)[0]
        updates.found["demo"] = {"version": "1.0.0"}
        self.assertIsNone(updates.available(skill))
        updates.found["demo"] = {"version": "1.2.0", "zip": "u"}
        self.assertEqual(updates.available(skill)["version"], "1.2.0")

    def test_a_json_source_is_read(self):
        manifest = self.tmp / "latest.json"
        manifest.write_text(json.dumps({"version": "2.0.0", "zip": "https://x/y.zip"}))
        updates = skillstore.SkillUpdates(self.skills, self.tmp / "data")
        found = updates._from_json(manifest.as_uri())
        self.assertEqual(found["version"], "2.0.0")
        self.assertEqual(found["zip"], "https://x/y.zip")


class ManagerTests(unittest.TestCase):
    """The skills page: drop a zip, install it, export it, see its badge."""

    def setUp(self):
        from echo.notch import Notch
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-manager-test-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_dropped_skill_zip_asks_first(self):
        package = skillstore.export_package(a_skill(self.tmp / "src", ident="extra"),
                                            self.tmp / "out")
        self.notch.dropped([str(package)])
        self.assertIsNotNone(self.notch.pending_skill)
        self.assertEqual(self.notch.pending_skill["name"], "Extra")
        self.assertEqual(self.notch.settings_page, "skills")
        self.assertNotIn("extra", [skill.id for skill in self.notch.all_skills])

    def test_install_then_export_round_trip(self):
        package = skillstore.export_package(a_skill(self.tmp / "src", ident="extra"),
                                            self.tmp / "out")
        self.notch.dropped([str(package)])
        self.notch._settings_action("settings.skillinstall")
        self.assertIsNone(self.notch.pending_skill)
        skills = {skill.id: skill for skill in self.notch.all_skills}
        self.assertIn("extra", skills)
        self.assertFalse(skills["extra"].builtin)
        self.assertEqual(skills["extra"].trust["kind"], "unofficial")
        self.notch._settings_action("settings.skillexport:extra")
        self.assertTrue((self.notch.data_dir / "skills-export" / "extra-1.0.0.zip").is_file())

    def test_an_installed_version_runs_without_a_restart(self):
        package = skillstore.export_package(a_skill(self.tmp / "src", ident="extra"),
                                            self.tmp / "out")
        self.notch.dropped([str(package)])
        self.notch._settings_action("settings.skillinstall")
        self.assertEqual({s.id: s for s in self.notch.all_skills}["extra"].version, "1.0.0")
        newer_package = skillstore.export_package(
            a_skill(self.tmp / "src2", ident="extra", version="3.1.0"), self.tmp / "out2")
        self.notch.dropped([str(newer_package)])
        self.notch._settings_action("settings.skillinstall")
        self.assertEqual({s.id: s for s in self.notch.all_skills}["extra"].version, "3.1.0")

    def test_a_built_in_skill_is_not_replaced(self):
        package = skillstore.export_package(a_skill(self.tmp / "src", ident="media",
                                                    version="9.0.0"), self.tmp / "out")
        self.notch.dropped([str(package)])
        self.notch._settings_action("settings.skillinstall")
        self.assertIsNone(self.notch.pending_skill)
        media = {skill.id: skill for skill in self.notch.all_skills}["media"]
        shipped = json.loads((ROOT / "skills" / "media" / "manifest.json")
                             .read_text(encoding="utf-8"))["version"]
        self.assertEqual(media.version, shipped)
        self.assertNotEqual(media.version, "9.0.0")
        self.assertTrue(media.builtin)

    def test_cancel_leaves_the_app_alone(self):
        package = skillstore.export_package(a_skill(self.tmp / "src", ident="extra"),
                                            self.tmp / "out")
        self.notch.dropped([str(package)])
        self.notch._settings_action("settings.skillcancel")
        self.assertIsNone(self.notch.pending_skill)
        self.assertNotIn("extra", [skill.id for skill in self.notch.all_skills])

    def test_an_update_is_offered_and_installed(self):
        package = skillstore.export_package(a_skill(self.tmp / "src", ident="extra"),
                                            self.tmp / "out")
        self.notch.dropped([str(package)])
        self.notch._settings_action("settings.skillinstall")
        skill = {s.id: s for s in self.notch.all_skills}["extra"]
        newer_package = skillstore.export_package(
            a_skill(self.tmp / "src2", ident="extra", version="1.4.0"), self.tmp / "out2")
        self.notch.skill_updates.found["extra"] = {"version": "1.4.0",
                                                   "zip": newer_package.as_uri()}
        self.assertEqual(self.notch.skill_updates.available(skill)["version"], "1.4.0")
        self.notch._settings_action("settings.skillupdate:extra")
        for _ in range(200):
            if self.notch._reload_pending or not self.notch.skill_updates.found:
                break
            import time as _time
            _time.sleep(0.02)
        self.notch.step(0.016)
        skill = {s.id: s for s in self.notch.all_skills}["extra"]
        self.assertEqual(skill.version, "1.4.0")

    def test_the_page_draws_in_every_state(self):
        from echo import panel

        class Canvas:
            def __init__(self):
                self.calls = []

            def __getattr__(self, name):
                def call(*args, **kwargs):
                    self.calls.append(name)
                return call

        self.notch.settings_page = "skills"
        for setup in ("plain", "update", "pending"):
            if setup == "update":
                skill = self.notch.all_skills[0]
                self.notch.skill_updates.found[skill.id] = {"version": "99.0.0", "zip": "u"}
            if setup == "pending":
                self.notch.pending_skill = {"zip": "x.zip", "name": "Extra", "version": "1.0"}
            canvas = Canvas()
            panel.draw(self.notch, canvas, 0, 0, 404, 556, 1.0)
            self.assertIn("text", canvas.calls)


if __name__ == "__main__":
    unittest.main()


class ManifestCoverageTests(unittest.TestCase):
    """The permissions a skill declares are part of what was signed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-sign-manifest-"))
        self.key = skill_sign.generate(1024)
        self.trusted = {"test-1": {"n": self.key["n"], "e": self.key["e"]}}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_editing_the_permissions_breaks_the_signature(self):
        folder = a_skill(self.tmp / "perms")
        skill_sign.sign(folder, self.key, "test-1")
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(skillstore.verify(folder, manifest, self.trusted)["kind"], "official")
        manifest["permissions"] = ["audio.input", "network"]
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(skillstore.verify(folder, manifest, self.trusted)["kind"], "unofficial")

    def test_signing_twice_gives_the_same_signature(self):
        folder = a_skill(self.tmp / "resign")
        first = skill_sign.sign(folder, self.key, "test-1")
        second = skill_sign.sign(folder, self.key, "test-1")
        self.assertEqual(first, second)


def test_a_skill_zip_is_found_by_its_versioned_name():
    release = {"tag_name": "v2.23.2", "assets": [
        {"name": "echo_2.23.2.zip", "browser_download_url": "app"},
        {"name": "media-1.0.1.zip", "browser_download_url": "media"}]}
    name, url = skillstore.SkillUpdates._asset(release, "media.zip", True)
    assert (name, url) == ("media-1.0.1.zip", "media")
    assert skillstore.SkillUpdates._asset(release, "chat.zip", True) == ("", "")
    assert skillstore.SkillUpdates._asset(release, "", False)[0] == "echo_2.23.2.zip"
    assert skillstore._version_in_name("media-1.0.1.zip") == "1.0.1"
    assert skillstore._version_in_name("media.zip") == ""
