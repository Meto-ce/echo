"""The recipes behind «اعمل سكربت ...»: what they make, and what it does when run.

Every recipe is generated, compiled and then actually run against a throwaway
folder, because the point of a generated script is that he can read it and run
it without surprises: the ones that change files must print first and do
nothing until they are told ``--go``.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.notch import Notch                                # noqa: E402

RECIPES = ROOT / "skills" / "control" / "script" / "recipes.py"


def load(name: str = "echo_recipes_test"):
    spec = importlib.util.spec_from_file_location(name, RECIPES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def recipes():
    return load()


@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


@pytest.fixture
def control(notch):
    return notch.by_id["control"].instance


def build(recipes, text: str, folder: Path):
    found = recipes._find(text)
    assert found is not None, text
    params = dict(found["params"])
    params["folder"] = str(folder)
    return recipes._build(found["recipe"], params), found["recipe"]["id"], params["name"]


def run(script: Path, *args) -> str:
    done = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True,
                          timeout=90)
    assert done.returncode == 0, done.stderr
    return done.stdout


SENTENCES = (
    ("نضف مجلد التنزيلات من 60 يوم", "clean_folder"),
    ("خد نسخة من المستندات", "backup_folder"),
    ("اكبر الملفات في الديسكتوب", "big_files"),
    ("دور على ملف «تقرير» في التنزيلات", "find_file"),
    ("رتب مجلد التنزيلات", "organize_folder"),
)


@pytest.mark.parametrize("text,ident", SENTENCES)
def test_every_recipe_makes_a_script_that_reads_as_python(recipes, text, ident):
    found = recipes.make(None, None, text)
    assert found["ok"] and found["recipe"] == ident, found
    compile(found["code"], found["name"], "exec")
    assert found["code"].startswith('"""')          # it says what it does, at the top


def test_a_sentence_with_no_recipe_makes_nothing(recipes):
    assert recipes.make(None, None, "اعمل سكربت يفتح يوتيوب")["ok"] is False


def test_find_file_finds_one_by_name_and_changes_nothing(recipes, tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "report.txt").write_text("x", encoding="utf-8")
    (folder / "other.txt").write_text("y", encoding="utf-8")
    code, _, name = build(recipes, "دور على ملف «report» في التنزيلات", folder)
    script = tmp_path / name
    script.write_text(code, encoding="utf-8")
    out = run(script)
    assert "report.txt" in out and "other.txt" not in out
    assert sorted(p.name for p in folder.iterdir()) == ["other.txt", "report.txt"]


def test_organize_shows_the_plan_and_moves_nothing_until_go(recipes, tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for name in ("a.png", "b.pdf", "c.mp3", "d.unknown"):
        (folder / name).write_text("x", encoding="utf-8")
    code, _, name = build(recipes, "رتب مجلد التنزيلات", folder)
    script = tmp_path / name
    script.write_text(code, encoding="utf-8")

    plan = run(script)
    assert "a.png" in plan and "صور" in plan and "--go" in plan
    assert sorted(p.name for p in folder.iterdir()) == ["a.png", "b.pdf", "c.mp3", "d.unknown"]

    run(script, "--go")
    assert (folder / "صور" / "a.png").is_file()
    assert (folder / "مستندات" / "b.pdf").is_file()
    assert (folder / "صوت" / "c.mp3").is_file()
    assert (folder / "تاني" / "d.unknown").is_file()


def test_the_cleaner_counts_before_it_deletes(recipes, tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    old = folder / "old.txt"
    old.write_text("x", encoding="utf-8")
    stamp = time.time() - 10 * 86400                 # ten days old, so the day count bites
    os.utime(old, (stamp, stamp))
    code, _, name = build(recipes, "نضف مجلد التنزيلات من 1 يوم", folder)
    script = tmp_path / name
    script.write_text(code, encoding="utf-8")
    plan = run(script)
    assert "1 ملف" in plan and "--go" in plan
    assert old.is_file()                       # nothing happened yet
    run(script, "--go")
    assert not old.is_file()


def test_the_saved_list_carries_what_each_script_does(control):
    assert control.call("scripts.create", {
        "name": "sort.py",
        "code": '"""Sorts a folder into kinds.\n\nMore words here."""\n'})["ok"]
    assert control.call("scripts.create", {"name": "bare.py", "code": "print(1)"})["ok"]
    listed = control.call("scripts.list")
    assert listed["count"] == 2
    rows = {row["name"]: row["does"] for row in listed["rows"]}
    assert rows["sort.py"] == "Sorts a folder into kinds."
    assert rows["bare.py"] == ""                       # nothing to claim, so nothing said
    assert "sort.py" in listed["out"]                  # the line the router reads stays
