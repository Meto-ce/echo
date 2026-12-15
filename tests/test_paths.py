"""Where the person's files live: next to the app when it is writable, in their own folder when it is not.

The read-only cases are simulated by taking the writability probe away for one folder, because
chmod does not make a folder read-only on Windows (it only sets a flag Windows ignores for
directories), and the behaviour has to be the same on both.
"""
import re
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


def test_the_installer_installs_per_user_so_echo_can_edit_itself():
    iss = (Path(__file__).resolve().parents[1] / "setup.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss                   # no UAC; {autopf} = %LOCALAPPDATA%\Programs
    assert "ArchitecturesInstallIn64BitMode" not in iss         # that only matters for an admin install
    assert "Permissions: users-modify" not in iss               # nothing to grant: the person owns it
    assert "InitializeSetup" in iss and "echo_is1" in iss       # refuses a second copy next to an old one


def test_settings_that_cannot_be_saved_do_not_raise(tmp_path):
    from core import config

    assert config.save({"a": 1}, tmp_path / "fine" / "settings.json") is True
    blocker = tmp_path / "blocker"
    blocker.write_text("", encoding="utf-8")             # a file where the folder should be
    assert config.save({"a": 1}, blocker / "settings.json") is False

# -- so this cannot come back ---------------------------------------------------
WRITE = re.compile(
    r"(\.write_text\(|\.write_bytes\(|\.mkdir\(|json\.dump\(|shutil\.copy2?\(|shutil\.move\("
    r"|\.open\(\s*[\"'][wa]|os\.rename\(|shutil\.rmtree\()"
)
RESOLVED = ("paths.user(", "paths.content(", "paths.under(", "context.data_dir(")
EXEMPT = {
    "core/paths.py": "it is the resolver",
    "core/notify.py": "writes to the path its caller resolved",
    "senses/notifications.py": "writes next to the notifications file it was handed",
    "skills/create_note.py": "writes under context.data_dir(), which is paths.user('data')",
    "model_downloader.py": "writes into a system temp dir, and models through face/stt",
}
ROOTS = ("core", "ui", "senses", "skills", "providers", "mock")


def test_every_file_that_writes_resolves_where_it_writes():
    """Nothing writes next to the exe unless that folder is writable, and only core/paths.py knows.

    A new module that opens a file for writing without going through the resolver fails here,
    which is how the three startup crashes (memory, data, themes) are kept from coming back.
    """
    repo = Path(__file__).resolve().parents[1]
    offenders = []
    for root in ROOTS:
        folder = repo / root
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.py")):
            rel = path.relative_to(repo).as_posix()
            if rel in EXEMPT:
                continue
            text = path.read_text(encoding="utf-8")
            if WRITE.search(text) and not any(token in text for token in RESOLVED):
                offenders.append(rel)
    for name in ("main.py", "model_downloader.py"):
        if name in EXEMPT:
            continue
        text = (repo / name).read_text(encoding="utf-8")
        if WRITE.search(text) and not any(token in text for token in RESOLVED):
            offenders.append(name)
    assert offenders == [], (
        "these files write without resolving the folder through core/paths.py: "
        + ", ".join(offenders)
        + " - use paths.user() / paths.content() / paths.under(), or add a reason to EXEMPT"
    )


def test_the_folders_that_used_to_crash_go_through_the_resolver():
    repo = Path(__file__).resolve().parents[1]
    assert 'paths.content("themes"' in (repo / "ui" / "theme.py").read_text(encoding="utf-8")
    assert 'paths.content("config"' in (repo / "core" / "config.py").read_text(encoding="utf-8")
    assert 'paths.content("skills"' in (repo / "skills" / "__init__.py").read_text(encoding="utf-8")
    assert 'paths.under(root, "models/vosk/custom")' in (repo / "senses" / "stt.py").read_text(encoding="utf-8")
    assert 'paths.under(root, f"models/cv2/' in (repo / "senses" / "face.py").read_text(encoding="utf-8")



def test_echo_runs_in_a_folder_where_nothing_can_be_written(tmp_path, monkeypatch):
    """The bar: an install folder that refuses every write, and echo starts with no exception.

    This is the crash that came back three times (memory/, data/, themes/) as "Permission denied"
    on a Program Files install. Everything echo reads or edits now resolves to the person's own
    folder, and the install folder is left exactly as it was.
    """
    import copy
    import json
    import shutil

    from core import config as config_module
    from core.runtime import Runtime
    from core.workshop import Workshop
    from ui.theme import Themes

    repo = Path(__file__).resolve().parents[1]
    app = tmp_path / "Program Files" / "echo"
    for name in ("config", "themes", "skills"):
        (app / name).mkdir(parents=True)
    shutil.copy2(repo / "config" / "settings.json", app / "config" / "settings.json")
    for pattern, folder in (("*.json", "themes"), ("*.py", "skills")):
        for item in (repo / folder).glob(pattern):
            shutil.copy2(item, app / folder / item.name)
    before = sorted(item.relative_to(app).as_posix() for item in app.rglob("*"))

    user = tmp_path / "localappdata" / "echo"
    monkeypatch.setenv("ECHO_USER_DIR", str(user))
    real = paths._writable

    def install_folder_is_read_only(folder, create=False):
        folder = Path(folder)
        if folder == app or app in folder.parents:
            return False                    # what Windows says about Program Files for a normal user
        return real(folder, create)

    monkeypatch.setattr(paths, "_writable", install_folder_is_read_only)
    paths.forget()

    settings = copy.deepcopy(config_module.DEFAULTS)
    settings["ai"]["provider"] = "mock"
    shipped = json.loads((app / "config" / "settings.json").read_text(encoding="utf-8"))
    settings["conditional"]["rules"] = shipped["conditional"]["rules"]
    settings["skills"] = shipped["skills"]

    runtime = Runtime(app, settings)
    try:
        assert paths.user("data", app) == user / "data"
        assert paths.user("memory", app) == user / "memory"
        assert runtime.notifications.path.parent == user / "data"

        assert paths.content("config", app) == user / "config"
        assert (user / "config" / "settings.json").is_file()       # the shipped file came along
        assert config_module.save(settings) is True                # saving settings works

        assert paths.content("themes", app) == user / "themes"
        assert sorted(item.name for item in (user / "themes").glob("*.json")) == sorted(
            item.name for item in (app / "themes").glob("*.json"))
        themes = Themes(app)
        themes.load()
        themes.watch(lambda: None)                                 # the settings page watch
        assert themes.dir == user / "themes"
        assert themes.ids()

        assert paths.content("skills", app) == user / "skills"
        assert runtime.skills.folder == user / "skills"
        assert sorted(item.name for item in (user / "skills").glob("*.py")) == sorted(
            item.name for item in (app / "skills").glob("*.py"))

        workshop = Workshop(app)                                   # snapshots and edits
        assert workshop.snapshots.parent == user / "data"
        label = workshop.snapshot()
        assert (workshop.snapshots / label / "skills").is_dir()

        runtime.providers.ask_sync = lambda prompt: (True, "أهلاً", "")   # the network, faked
        answer = runtime.respond("ازيك")                            # and a sentence still goes through
        assert set(answer) == {"text", "source", "meta"}
        assert paths.notes(), "echo should say where it put the person's files"
    finally:
        runtime.stop()
        paths.forget()

    after = sorted(item.relative_to(app).as_posix() for item in app.rglob("*"))
    assert after == before, "echo wrote inside its own folder even though that folder refuses writes"
