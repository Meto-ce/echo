"""Where echo writes: its own folder when that accepts a write, else %LOCALAPPDATA%\\echo."""
import json

import pytest

from core import paths


@pytest.fixture(autouse=True)
def clean_paths():
    yield
    paths.reset()


def test_a_writable_install_folder_is_used_as_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    paths.reset()
    assert paths.app_root() == tmp_path
    assert paths.is_fallback() is False


def test_an_unwritable_install_folder_falls_back_to_the_user_folder(tmp_path, monkeypatch):
    install = tmp_path / "Program Files" / "echo"
    install.mkdir(parents=True)
    user = tmp_path / "LocalAppData" / "echo"
    monkeypatch.setattr(paths, "install_root", lambda: install)
    monkeypatch.setattr(paths, "_writable", lambda folder: str(folder) != str(install))
    monkeypatch.setattr(paths, "_user_folder", lambda: user)
    paths.reset()
    assert paths.app_root() == user
    assert paths.is_fallback() is True
    assert paths.ensure("data").is_dir()


def test_no_writable_folder_anywhere_still_returns_one(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "_writable", lambda folder: False)
    paths.reset()
    assert paths.app_root() == tmp_path          # the least surprising answer, never a traceback


def test_read_prefers_the_writable_copy_and_then_the_shipped_one(tmp_path, monkeypatch):
    install, root = tmp_path / "install", tmp_path / "root"
    (install / "lang").mkdir(parents=True)
    (install / "lang" / "en.json").write_text("{}", encoding="utf-8")
    root.mkdir()
    monkeypatch.setattr(paths, "install_root", lambda: install)
    monkeypatch.setattr(paths, "_writable", lambda folder: str(folder) == str(root))
    monkeypatch.setattr(paths, "_user_folder", lambda: root)
    paths.reset()
    assert paths.read("lang", "en.json") == install / "lang" / "en.json"      # only the shipped copy exists
    (root / "lang").mkdir()
    (root / "lang" / "en.json").write_text('{"a": 1}', encoding="utf-8")
    assert paths.read("lang", "en.json") == root / "lang" / "en.json"
    assert paths.read("lang", "nope.json") is None


def test_prepare_moves_an_older_install_once_and_seeds_what_ships(tmp_path, monkeypatch):
    install = tmp_path / "install"
    root = tmp_path / "root"
    (install / "config").mkdir(parents=True)
    (install / "config" / "settings.json").write_text(json.dumps({"ui": {"theme": "ember"}}), encoding="utf-8")
    (install / "memory").mkdir()
    (install / "memory" / "pairs.json").write_text(json.dumps({"hi": {"replies": {}, "hits": 1}}), encoding="utf-8")
    (install / "themes").mkdir()
    (install / "themes" / "aurora.json").write_text(json.dumps({"surface": "#000000"}), encoding="utf-8")
    (install / "models" / "vosk" / "x").mkdir(parents=True)                 # big: never copied
    monkeypatch.setattr(paths, "install_root", lambda: install)
    monkeypatch.setattr(paths, "_writable", lambda folder: str(folder) == str(root))
    monkeypatch.setattr(paths, "_user_folder", lambda: root)
    paths.reset()
    report = paths.prepare(root)
    assert (root / "config" / "settings.json").is_file()
    assert json.loads((root / "config" / "settings.json").read_text(encoding="utf-8"))["ui"]["theme"] == "ember"
    assert (root / "memory" / "pairs.json").is_file()
    assert (root / "themes" / "aurora.json").is_file()
    assert not (root / "models" / "vosk" / "x").exists()
    assert "models/vosk" in report["skipped"]
    assert (root / paths.LAYOUT_MARKER).is_file()
    assert (root / "data" / paths.MIGRATION_LOG).is_file()

    (install / "memory" / "pairs.json").unlink()                             # the second run copies nothing again
    paths.reset()
    paths.prepare(root)
    assert (root / "memory" / "pairs.json").is_file()


def test_a_theme_added_after_the_first_run_is_seeded_and_one_already_there_is_kept(tmp_path, monkeypatch):
    install, root = tmp_path / "install", tmp_path / "root"
    (install / "themes").mkdir(parents=True)
    (install / "themes" / "a.json").write_text('{"surface": "#111111"}', encoding="utf-8")
    monkeypatch.setattr(paths, "install_root", lambda: install)
    monkeypatch.setattr(paths, "_writable", lambda folder: str(folder) == str(root))
    monkeypatch.setattr(paths, "_user_folder", lambda: root)
    paths.reset()
    paths.prepare(root)
    (root / "themes" / "a.json").write_text('{"surface": "#222222"}', encoding="utf-8")
    (install / "themes" / "b.json").write_text('{"surface": "#333333"}', encoding="utf-8")
    paths.reset()
    paths.prepare(root)
    assert json.loads((root / "themes" / "a.json").read_text(encoding="utf-8"))["surface"] == "#222222"
    assert (root / "themes" / "b.json").is_file()


def test_skill_folders_are_the_writable_one_then_the_shipped_one(tmp_path, monkeypatch):
    install = tmp_path / "install"
    install.mkdir()
    monkeypatch.setattr(paths, "install_root", lambda: install)
    monkeypatch.setattr(paths, "_writable", lambda folder: str(folder) == str(tmp_path / "root"))
    monkeypatch.setattr(paths, "_user_folder", lambda: tmp_path / "root")
    paths.reset()
    folders = paths.skill_folders()
    assert folders[0] == tmp_path / "root" / "skills"
    assert folders[1] == install / "skills"


def test_describe_names_both_roots(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    paths.reset()
    lines = paths.describe()
    assert any("data root" in line for line in lines)
    assert any("in place" in line for line in lines)
