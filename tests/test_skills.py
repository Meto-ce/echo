"""Skills are plain files in the skills folder: the folder wins, and a new file is picked up."""
import copy

from core import config as config_module
from skills import SkillRegistry

SHOUT = '''
"""A skill the person wrote after installing echo."""
NAME = "shout"
DESCRIPTION = "say it louder"
ARGS = {}


def run(context, **_) -> str:
    return "HELLO"
'''

BROKEN = "def nope(:\n"


def registry(root, *auto):
    settings = copy.deepcopy(config_module.DEFAULTS)
    settings["skills"] = {"enabled": True, "auto_approve": list(auto), "ask_before": []}
    return SkillRegistry(settings, root)


def test_a_skill_added_to_the_folder_is_loaded(tmp_path):
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "shout.py").write_text(SHOUT, encoding="utf-8")
    skills = registry(tmp_path, "shout")
    assert "shout" in skills.names()
    ok, text = skills.run("shout")
    assert ok and text == "HELLO"


def test_the_folder_wins_over_the_copy_packed_in_the_exe(tmp_path):
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "clock.py").write_text(
        'NAME = "clock"\nDESCRIPTION = "mine"\nARGS = {}\n\n\n'
        'def run(context, **_) -> str:\n    return "my own clock"\n', encoding="utf-8")
    skills = registry(tmp_path, "clock")
    assert skills.run("clock") == (True, "my own clock")


def test_a_broken_file_is_skipped_and_the_others_still_load(tmp_path):
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "broken.py").write_text(BROKEN, encoding="utf-8")
    (folder / "shout.py").write_text(SHOUT, encoding="utf-8")
    skills = registry(tmp_path, "shout")
    assert "shout" in skills.names() and "broken" not in skills.names()


def test_without_a_folder_the_skills_packed_with_the_app_are_used(tmp_path):
    skills = registry(tmp_path, "clock")
    assert "clock" in skills.names() and "media_control" in skills.names()
    assert skills.run("clock")[0]


def test_a_file_that_is_not_a_skill_is_ignored(tmp_path):
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (folder / "shout.py").write_text(SHOUT, encoding="utf-8")
    skills = registry(tmp_path, "shout")
    assert skills.names() == ["shout"]
