"""Where the person's files live: next to the app when it is writable, in their own folder when it is not.

The read-only cases are simulated by taking the writability probe away for one folder, because
chmod does not make a folder read-only on Windows (it only sets a flag Windows ignores for
directories), and the behaviour has to be the same on both.
"""
import stat
import sys
from pathlib import Path

import pytest

from core import paths


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    paths.forget()
    monkeypatch.setenv("ECHO_USER_DIR", str(tmp_path / "user"))
    yield
    paths.forget()


def closed(monkeypatch, *folders: Path) -> None:
    """Make the writability probe say no for these folders, and keep the real answer for the rest."""
    blocked = {Path(folder) for folder in folders}
    real = paths._writable

    def fake(folder, create):
        if Path(folder) in blocked:
            return False
        return real(folder, create)

    monkeypatch.setattr(paths, "_writable", fake)


# -- the two cases -------------------------------------------------------------
def test_a_writable_app_folder_keeps_data_next_to_the_exe(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    data = paths.user("data", app)
    assert data == app / "data" and data.is_dir()
    assert paths.notes() == []                          # nothing to explain


def test_a_read_only_app_folder_moves_data_to_the_person(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    closed(monkeypatch, app / "data")
    data = paths.user("data", app)
    assert data == tmp_path / "user" / "data" and data.is_dir()
    assert any("does not accept writes" in line for line in paths.notes())
    probe = data / "written.txt"
    probe.write_text("ok", encoding="utf-8")
    assert probe.read_text(encoding="utf-8") == "ok"


def test_memory_and_data_resolve_the_same_way(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    closed(monkeypatch, app / "memory", app / "data")
    assert paths.user("memory", app) == tmp_path / "user" / "memory"
    assert paths.user("data", app) == tmp_path / "user" / "data"


def test_a_folder_that_exists_and_is_writable_is_used_even_in_a_read_only_app(tmp_path):
    """setup.iss grants users-modify on the data folder, so this is the normal Program Files case."""
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    assert paths.user("data", app) == app / "data"


def test_a_blocked_folder_name_falls_back_without_any_simulation(tmp_path):
    """Real filesystem, both platforms: the name is taken by a file, so the folder cannot be made."""
    app = tmp_path / "app"
    app.mkdir()
    (app / "data").write_text("not a folder", encoding="utf-8")
    assert paths.user("data", app) == tmp_path / "user" / "data"


@pytest.mark.skipif(sys.platform == "win32", reason="chmod does not make a folder read-only on Windows")
def test_a_real_read_only_folder_on_a_system_that_has_them(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    app.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        assert paths.user("data", app) == tmp_path / "user" / "data"
    finally:
        app.chmod(0o755)


# -- bringing the old files along ----------------------------------------------
def test_old_files_are_copied_over_and_the_old_folder_is_left_alone(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "data" / "shots").mkdir(parents=True)
    (app / "data" / "chat.json").write_text('["old"]', encoding="utf-8")
    (app / "data" / "shots" / "one.png").write_bytes(b"png")
    closed(monkeypatch, app / "data")                   # readable, not writable: the shipped case
    data = paths.user("data", app)
    assert data == tmp_path / "user" / "data"
    assert (data / "chat.json").read_text(encoding="utf-8") == '["old"]'
    assert (data / "shots" / "one.png").read_bytes() == b"png"
    assert (app / "data" / "chat.json").exists()        # never deleted
    assert any("moved 2 old file" in line for line in paths.notes())


def test_an_existing_new_folder_is_not_overwritten(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "data" / "chat.json").write_text("old", encoding="utf-8")
    fresh = tmp_path / "user" / "data"
    fresh.mkdir(parents=True)
    (fresh / "chat.json").write_text("newer", encoding="utf-8")
    closed(monkeypatch, app / "data")
    assert paths.user("data", app) == fresh
    assert (fresh / "chat.json").read_text(encoding="utf-8") == "newer"


def test_old_files_that_cannot_be_read_are_reported_and_skipped(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "data" / "chat.json").write_text("old", encoding="utf-8")
    closed(monkeypatch, app / "data")

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(paths.shutil, "copy2", refuse)
    data = paths.user("data", app)                      # must not raise
    assert data == tmp_path / "user" / "data"
    assert list(data.iterdir()) == []                    # started fresh
    assert any("could not read" in line for line in paths.notes())


def test_with_nowhere_to_write_it_still_answers(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    closed(monkeypatch, app / "data", tmp_path / "user" / "data")
    data = paths.user("data", app)                       # must not raise
    assert data.is_dir()                                 # a temp folder, but a folder
    assert any("nowhere" in line or "could not write" in line for line in paths.notes())


# -- the app itself ------------------------------------------------------------
def test_the_runtime_starts_when_neither_folder_accepts_writes(tmp_path, monkeypatch):
    """This is the crash he hit: an install folder with no write permission, traceback at start."""
    from core.runtime import Runtime

    app = tmp_path / "app"
    app.mkdir()
    (app / "data").write_text("in the way", encoding="utf-8")
    (app / "memory").write_text("in the way", encoding="utf-8")
    rt = Runtime(app, {})                                # must not raise
    assert str(tmp_path / "user") in str(rt.memory.dir)
    assert (tmp_path / "user" / "memory").is_dir()
    assert (tmp_path / "user" / "data" / "notifications.json").parent.is_dir()


def test_the_updater_backs_up_the_resolved_folder_not_the_install_folder(tmp_path, monkeypatch):
    from core import updater

    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "data" / "chat.json").write_text("history", encoding="utf-8")
    closed(monkeypatch, app / "data")
    data = paths.user("data", app)
    assert str(data).startswith(str(tmp_path / "user"))   # the files moved
    backup = updater._backup(app)
    assert backup is not None
    assert (Path(backup) / "data" / "chat.json").read_text(encoding="utf-8") == "history"
    assert updater._restore(backup, app) is True
    assert (data / "chat.json").read_text(encoding="utf-8") == "history"


def test_the_installer_grants_write_permission_as_a_safety_net():
    iss = (Path(__file__).resolve().parents[1] / "setup.iss").read_text(encoding="utf-8")
    assert 'Name: "{app}\\data"; Permissions: users-modify' in iss
    assert 'Name: "{app}\\memory"; Permissions: users-modify' in iss


def test_settings_that_cannot_be_saved_do_not_raise(tmp_path):
    from core import config

    assert config.save({"a": 1}, tmp_path / "fine" / "settings.json") is True
    blocker = tmp_path / "blocker"
    blocker.write_text("", encoding="utf-8")             # a file where the folder should be
    assert config.save({"a": 1}, blocker / "settings.json") is False
