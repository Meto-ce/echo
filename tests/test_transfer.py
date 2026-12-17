"""Importing and exporting: themes, skills, memory, models, learning data and a full backup."""
import copy
import json
import zipfile
from pathlib import Path

import pytest

from core import config as config_module
from core.chatlog import ChatLog
from core.runtime import Runtime
from core.transfer import LEARNING_FORMAT, BACKUP_FORMAT, Transfer, normalise_memory

GOOD_SKILL = '''
NAME = "ping_test"
DESCRIPTION = "A skill that came from a file"
ARGS = {}
def run(context, **kwargs):
    return "pong"
'''


@pytest.fixture()
def machine(rt, tmp_path):
    """A running echo on a throwaway folder, with its themes and chat log."""
    from ui.theme import Themes
    themes = Themes(tmp_path)
    themes.load()
    (tmp_path / "themes").mkdir(exist_ok=True)
    log = ChatLog(tmp_path)
    return Transfer(rt, themes=themes, chat_log=log)


def another_machine(tmp_path) -> Transfer:
    settings = copy.deepcopy(config_module.DEFAULTS)
    settings["ai"]["provider"] = "mock"
    runtime = Runtime(tmp_path, settings)
    from ui.theme import Themes
    themes = Themes(tmp_path)
    themes.load()
    (tmp_path / "themes").mkdir(exist_ok=True)
    return Transfer(runtime, themes=themes, chat_log=ChatLog(tmp_path))


# -- memory -------------------------------------------------------------------
def test_a_flat_memory_file_is_merged_and_echo_answers_from_it(machine):
    source = Path(machine.root) / "flat.json"
    source.write_text(json.dumps({"إزيك يا عمر": "أهلاً بيك"}, ensure_ascii=False), encoding="utf-8")
    ok, message = machine.import_memory(source)
    assert ok and "سطر" in message
    assert machine.rt.learner.lookup("إزيك يا عمر")
    assert machine.rt.memory.pairs["ازيك يا عمر"]["replies"]["أهلاً بيك"]["count"] == 1


def test_a_pairs_file_with_counts_keeps_the_counts(machine):
    source = Path(machine.root) / "pairs.json"
    source.write_text(json.dumps({"hello": {"replies": {"hi": {"count": 4, "last": "x"}}, "hits": 4}}),
                      encoding="utf-8")
    ok, _ = machine.import_memory(source)
    assert ok
    assert machine.rt.memory.replies_for("hello") == [("hi", 4)]


def test_a_list_of_rows_is_accepted_too(machine):
    source = Path(machine.root) / "rows.json"
    source.write_text(json.dumps([{"prompt": "a b", "reply": "c"}, {"prompt": "d", "reply": "e", "count": 3}]),
                      encoding="utf-8")
    ok, _ = machine.import_memory(source)
    assert ok and machine.rt.memory.replies_for("d") == [("e", 3)]


@pytest.mark.parametrize("payload", ["not json at all", "[1, 2, 3]", '{"only": 5}', '{"a": {"replies": {}}}'])
def test_a_file_that_is_not_memory_is_refused_and_nothing_changes(machine, payload):
    before = dict(machine.rt.memory.pairs)
    source = Path(machine.root) / "bad.json"
    source.write_text(payload, encoding="utf-8")
    ok, message = machine.import_memory(source)
    assert not ok and message
    assert machine.rt.memory.pairs == before


def test_normalise_memory_accepts_a_wrapped_file():
    pairs, problem = normalise_memory({"memory": {"x": {"reply": "y", "count": 2}}})
    assert problem == "" and pairs["x"]["replies"]["y"]["count"] == 2


# -- skills -------------------------------------------------------------------
def test_a_skill_file_is_checked_then_loaded_without_a_restart(machine):
    source = Path(machine.root) / "ping.py"
    source.write_text(GOOD_SKILL, encoding="utf-8")
    ok, message = machine.import_skill(source)
    assert ok, message
    assert "ping_test" in machine.rt.skills.names()
    assert (Path(machine.root) / "skills" / "ping.py").is_file()
    assert machine.rt.skills.run("ping_test", approved=True)[1] == "pong"


@pytest.mark.parametrize("text", ["def run(: pass",
                                  "NAME = ''\nDESCRIPTION = ''\nARGS = {}\ndef run(context): pass",
                                  "NAME = 'x'\nDESCRIPTION = 'y'"])
def test_a_broken_skill_is_refused_and_leaves_no_file(machine, text):
    source = Path(machine.root) / "broken.py"
    source.write_text(text, encoding="utf-8")
    ok, message = machine.import_skill(source)
    assert not ok and message
    folder = Path(machine.root) / "skills"
    assert not list(folder.glob("*.py")) if folder.is_dir() else True


def test_a_skill_that_raises_while_loading_is_refused(machine):
    source = Path(machine.root) / "boom.py"
    source.write_text("raise RuntimeError('nope')\n", encoding="utf-8")
    ok, message = machine.import_skill(source)
    assert not ok and "nope" in message
    assert not list((Path(machine.root) / "skills").glob("*.py"))


# -- themes -------------------------------------------------------------------
def test_a_theme_is_imported_and_listed(machine):
    source = Path(machine.root) / "aurora.json"
    source.write_text(json.dumps({"surface": "#000000", "accent": "#00FF00"}), encoding="utf-8")
    ok, message = machine.import_theme(source)
    assert ok and "aurora" in machine.themes.ids()


def test_a_file_that_is_not_a_theme_is_refused(machine):
    source = Path(machine.root) / "notatheme.json"
    source.write_text(json.dumps({"name": "x"}), encoding="utf-8")
    ok, _ = machine.import_theme(source)
    assert not ok
    assert "notatheme" not in machine.themes.ids()


# -- models -------------------------------------------------------------------
def test_a_vosk_zip_is_installed_and_a_junk_zip_is_refused(machine):
    good = Path(machine.root) / "model.zip"
    with zipfile.ZipFile(good, "w") as archive:
        archive.writestr("am/final.mdl", b"x")
        archive.writestr("conf/model.conf", b"y")
    ok, message = machine.import_model(good)
    assert ok and (Path(machine.root) / "models" / "vosk" / "custom" / "am").is_dir(), message

    bad = Path(machine.root) / "photos.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("holiday.jpg", b"jpeg")
    ok, message = machine.import_model(bad)
    assert not ok and "Vosk" in message


def test_a_face_model_is_copied_and_a_text_file_is_refused(machine):
    tiny = Path(machine.root) / "small.task"
    tiny.write_bytes(b"\x00" * 500)
    assert machine.import_model(tiny)[0] is False

    text = Path(machine.root) / "notes.task"
    text.write_bytes(b'{"not": "a model"}' + b" " * 200_000)
    assert machine.import_model(text)[0] is False

    real = Path(machine.root) / "face_landmarker.task"
    real.write_bytes(b"\x08\x04" + b"\x00" * 200_000)
    ok, message = machine.import_model(real)
    assert ok, message
    assert (Path(machine.root) / "models" / "face_landmarker.task").is_file()


# -- learning data ------------------------------------------------------------
def test_learning_data_travels_to_another_machine(machine, tmp_path):
    machine.rt.learner.learn("اشرحلي بايثون", "لغة برمجة سهلة", "echo")
    machine.rt.memory.save()
    machine.rt.lexicon.add("برمجة", {"joy": 0.2})
    machine.rt.lexicon.save()
    machine.rt.usage.hit("media", "spotify")

    ok, message, archive = machine.export_learning()
    assert ok and archive.is_file() and archive.parent.name == "exports"

    other = another_machine(tmp_path / "second")
    ok, message = other.import_learning(archive)
    assert ok, message
    assert other.rt.memory.replies_for("اشرحلي بايثون")[0][0] == "لغة برمجة سهلة"
    assert other.rt.lexicon.has("برمجة")
    assert other.rt.usage.count("media", "spotify") == 1


def test_a_learning_archive_from_another_program_is_refused(machine, tmp_path):
    fake = tmp_path / "fake.zip"
    with zipfile.ZipFile(fake, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"format": BACKUP_FORMAT, "version": 1}))
        archive.writestr("memory/pairs.json", "{}")
    ok, message = machine.import_learning(fake)
    assert not ok and "نوع تاني" in message


def test_a_learning_archive_from_a_newer_format_is_refused(machine, tmp_path):
    newer = tmp_path / "newer.zip"
    with zipfile.ZipFile(newer, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"format": LEARNING_FORMAT, "version": 99}))
        archive.writestr("memory/pairs.json", json.dumps({"a": "b"}))
    ok, message = machine.import_learning(newer)
    assert not ok and "v99" in message


def test_a_zip_that_is_not_an_archive_at_all_is_refused(machine, tmp_path):
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    ok, message = machine.import_learning(broken)
    assert not ok and "ZIP" in message


# -- everything ---------------------------------------------------------------
def test_a_full_backup_restores_settings_themes_skills_memory_and_chat(machine, tmp_path):
    root = Path(machine.root)
    (root / "skills").mkdir(exist_ok=True)
    machine.rt.settings["ui"]["theme"] = "aurora"
    config_module.save(machine.rt.settings, root / "config" / "settings.json")
    (root / "themes" / "aurora.json").write_text(json.dumps({"surface": "#010203", "accent": "#00FF00"}),
                                                 encoding="utf-8")
    (root / "skills" / "ping.py").write_text(GOOD_SKILL, encoding="utf-8")
    machine.rt.learner.learn("سؤال", "جواب", "echo")
    machine.rt.memory.save()
    machine.chat_log.add("user", "أهلاً")
    machine.rt.lexicon.add("كلمة_من_النسخة", {"joy": 0.5})
    machine.rt.lexicon.save()

    ok, message, archive = machine.export_everything()
    assert ok and archive.is_file()

    other = another_machine(tmp_path / "target")
    ok, message = other.import_everything(archive)
    assert ok, message
    assert other.rt.settings["ui"]["theme"] == "aurora"
    assert "aurora" in other.themes.ids()
    assert "ping_test" in other.rt.skills.names()
    assert any(reply == "جواب" for entry in other.rt.memory.pairs.values()
               for reply in entry["replies"])
    assert other.rt.lexicon.has("كلمة_من_النسخة")
    assert any(m.get("text") == "أهلاً" for m in other.chat_log.messages)
    assert "الإعدادات" in message


def test_importing_a_backup_twice_does_not_duplicate_the_conversation(machine, tmp_path):
    machine.chat_log.add("user", "رسالة واحدة")
    ok, _, archive = machine.export_everything()
    assert ok
    other = another_machine(tmp_path / "target")
    assert other.import_everything(archive)[0]
    assert other.import_everything(archive)[0]
    assert [m["text"] for m in other.chat_log.messages].count("رسالة واحدة") == 1


def test_a_backup_with_a_corrupt_part_is_refused_before_anything_is_written(machine, tmp_path):
    archive = tmp_path / "half.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("manifest.json", json.dumps({"format": BACKUP_FORMAT, "version": 1}))
        handle.writestr("config/settings.json", json.dumps({"ui": {"theme": "sand"}}))
        handle.writestr("themes/broken.json", "{not json")
    before = dict(machine.rt.settings)
    ok, message = machine.import_everything(archive)
    assert not ok and "ثيم" in message
    assert dict(machine.rt.settings) == before
    assert "sand" not in machine.themes.ids()


def test_a_backup_missing_its_marker_is_refused(machine, tmp_path):
    archive = tmp_path / "plain.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("config/settings.json", "{}")
    ok, message = machine.import_everything(archive)
    assert not ok and "manifest" in message


def test_an_archive_member_that_escapes_the_folder_is_ignored(machine, tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("manifest.json", json.dumps({"format": BACKUP_FORMAT, "version": 1}))
        handle.writestr("../../escaped.txt", "boom")
        handle.writestr("memory/pairs.json", json.dumps({"ok": "yes"}))
    ok, message = machine.import_everything(archive)
    assert ok, message
    assert not (tmp_path.parent / "escaped.txt").exists()
    assert machine.rt.memory.replies_for("ok")[0][0] == "yes"


def test_import_file_dispatches_by_kind_and_refuses_an_unknown_one(machine):
    assert machine.import_file("nonsense", "x")[0] is False
    source = Path(machine.root) / "flat.json"
    source.write_text(json.dumps({"a": "b"}), encoding="utf-8")
    assert machine.import_file("memory", source)[0] is True


# -- the settings window ------------------------------------------------------
def test_the_data_page_imports_a_memory_file_and_exports_a_backup(tmp_path, monkeypatch):
    """The buttons a person actually presses: the file picker is the only thing faked."""
    import shutil

    import main
    from ui.settings_window import PAGES

    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, runtime, *_ = main._make_app()
    island.open_settings()
    window = island.settings_window
    index = [key for key, _, _ in PAGES].index("data")
    window.show_page(index)

    memory_file = tmp_path / "memory-import.json"
    memory_file.write_text(json.dumps({"إزيك": "أهلاً"}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr("ui.settings_window.QFileDialog.getOpenFileName",
                        lambda *args, **kwargs: (str(memory_file), ""))
    window._import_file("memory")
    assert runtime.learner.lookup("إزيك")
    assert window.data_note.text()

    target = tmp_path / "backup.zip"
    monkeypatch.setattr("ui.settings_window.QFileDialog.getSaveFileName",
                        lambda *args, **kwargs: (str(target), ""))
    window._export_archive("everything")
    assert target.is_file()
    assert str(target) in window.data_note.text()

    window._import_archive("everything")          # the same archive, back in: nothing breaks
    assert window.data_note.text()
    window.close_bubble()
    island.shutdown()


def test_a_skill_imported_from_the_skills_page_appears_in_the_list(tmp_path, monkeypatch):
    import shutil

    import main
    from PySide6.QtTest import QTest
    from ui.settings_window import PAGES

    monkeypatch.setattr(main, "ROOT", tmp_path)
    here = main.Path(__file__).resolve().parents[1]
    shutil.copytree(here / "themes", tmp_path / "themes")
    shutil.copytree(here / "config", tmp_path / "config")
    app, island, runtime, *_ = main._make_app()
    island.open_settings()
    window = island.settings_window
    window.show_page([key for key, _, _ in PAGES].index("skills"))
    before = len(window._skill_rows)

    skill = tmp_path / "extra.py"
    skill.write_text(GOOD_SKILL, encoding="utf-8")
    monkeypatch.setattr("ui.settings_window.QFileDialog.getOpenFileName",
                        lambda *args, **kwargs: (str(skill), ""))
    window._import_file("skill")
    QTest.qWait(50)
    assert len(window._skill_rows) == before + 1
    assert "ping_test" in runtime.skills.names()
    window.close_bubble()
    island.shutdown()
