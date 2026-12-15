"""Where the person's files live: next to the app when it is writable, in their own folder when it is not."""
import os
import stat
from pathlib import Path

import pytest

from core import paths


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    paths.forget()
    monkeypatch.setenv("ECHO_USER_DIR", str(tmp_path / "user"))
    yield
    paths.forget()


def read_only(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o555)
    return folder


def writable_again(folder: Path) -> None:
    try:
        folder.chmod(0o755)
    except OSError:
        pass


# -- the two cases -------------------------------------------------------------
def test_a_writable_app_folder_keeps_data_next_to_the_exe(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    data = paths.user("data", app)
    assert data == app / "data" and data.is_dir()
    assert paths.notes() == []                          # nothing to explain


def test_a_read_only_app_folder_moves_data_to_the_person(tmp_path):
    app = read_only(tmp_path / "app")
    try:
        data = paths.user("data", app)
        assert data == tmp_path / "user" / "data" and data.is_dir()
        assert any("does not accept writes" in line for line in paths.notes())
        probe = data / "written.txt"
        probe.write_text("ok", encoding="utf-8")
        assert probe.read_text(encoding="utf-8") == "ok"
    finally:
        writable_again(app)


def test_memory_and_data_resolve_the_same_way(tmp_path):
    app = read_only(tmp_path / "app")
    try:
        assert paths.user("memory", app) == tmp_path / "user" / "memory"
        assert paths.user("data", app) == tmp_path / "user" / "data"
    finally:
        writable_again(app)


def test_a_folder_that_exists_and_is_writable_is_used_even_in_a_read_only_app(tmp_path):
    """setup.iss grants users-modify on the data folder, so this is the normal Program Files case."""
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    read_only(app)
    try:
        assert paths.user("data", app) == app / "data"
    finally:
        writable_again(app)


# -- bringing the old files along ----------------------------------------------
def test_old_files_are_copied_over_and_the_old_folder_is_left_alone(tmp_path):
    app = tmp_path / "app"
    (app / "data" / "shots").mkdir(parents=True)
    (app / "data" / "chat.json").write_text('["old"]', encoding="utf-8")
    (app / "data" / "shots" / "one.png").write_bytes(b"png")
    (app / "data").chmod(0o555)                     # readable, not writable: the shipped case
    read_only(app)
    try:
        data = paths.user("data", app)
        assert data == tmp_path / "user" / "data"
        assert (data / "chat.json").read_text(encoding="utf-8") == '["old"]'
        assert (data / "shots" / "one.png").read_bytes() == b"png"
        assert (app / "data" / "chat.json").exists()            # never deleted
        assert any("moved 2 old file" in line for line in paths.notes())
    finally:
        writable_again(app / "data")
        writable_again(app)


def test_an_existing_new_folder_is_not_overwritten(tmp_path):
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "data" / "chat.json").write_text("old", encoding="utf-8")
    fresh = tmp_path / "user" / "data"
    fresh.mkdir(parents=True)
    (fresh / "chat.json").write_text("newer", encoding="utf-8")
    (app / "data").chmod(0o555)
    read_only(app)
    try:
        data = paths.user("data", app)
        assert (data / "chat.json").read_text(encoding="utf-8") == "newer"
    finally:
        writable_again(app / "data")
        writable_again(app)


def test_old_files_that_cannot_be_read_are_reported_and_skipped(tmp_path):
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "data" / "chat.json").write_text("old", encoding="utf-8")
    (app / "data").chmod(0o000)
    read_only(app)
    try:
        data = paths.user("data", app)                          # must not raise
        assert data == tmp_path / "user" / "data"
        assert list(data.iterdir()) == []                        # started fresh
        assert any("could not read" in line for line in paths.notes())
    finally:
        writable_again(app / "data")
        writable_again(app)


def test_with_nowhere_to_write_it_still_answers(tmp_path, monkeypatch):
    app = read_only(tmp_path / "app")
    monkeypatch.setenv("ECHO_USER_DIR", str(read_only(tmp_path / "user")))
    try:
        data = paths.user("data", app)                           # must not raise
        assert data.is_dir()                                     # a temp folder, but a folder
        assert any("nowhere" in line or "could not write" in line for line in paths.notes())
    finally:
        writable_again(tmp_path / "user")
        writable_again(app)


# -- the app itself ------------------------------------------------------------
def test_the_runtime_starts_from_a_read_only_folder(tmp_path):
    """This is the crash he hit: a Program Files install, no write permission, traceback at start."""
    from core.runtime import Runtime

    app = tmp_path / "app"
    app.mkdir()
    read_only(app)
    try:
        rt = Runtime(app, {})                                    # must not raise
        assert str(tmp_path / "user") in str(rt.memory.dir)
        assert (tmp_path / "user" / "memory").is_dir()
    finally:
        writable_again(app)


def test_the_updater_backs_up_the_resolved_folder_not_the_install_folder(tmp_path):
    from core import updater

    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "data" / "chat.json").write_text("history", encoding="utf-8")
    (app / "data").chmod(0o555)
    read_only(app)
    try:
        data = paths.user("data", app)
        assert str(data).startswith(str(tmp_path / "user"))      # the files moved
        backup = updater._backup(app)
        assert backup is not None
        assert (Path(backup) / "data" / "chat.json").read_text(encoding="utf-8") == "history"
        assert updater._restore(backup, app) is True
        assert (data / "chat.json").read_text(encoding="utf-8") == "history"
    finally:
        writable_again(app / "data")
        writable_again(app)


def test_the_installer_grants_write_permission_as_a_safety_net():
    iss = (Path(__file__).resolve().parents[1] / "setup.iss").read_text(encoding="utf-8")
    assert 'Name: "{app}\\data"; Permissions: users-modify' in iss
    assert 'Name: "{app}\\memory"; Permissions: users-modify' in iss


def test_settings_that_cannot_be_saved_do_not_raise(tmp_path):
    from core import config

    assert config.save({"a": 1}, tmp_path / "readonly" / "settings.json") is True
    folder = read_only(tmp_path / "closed")
    try:
        assert config.save({"a": 1}, folder / "settings.json") is False
    finally:
        writable_again(folder)
