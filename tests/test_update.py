"""GitHub releases: the version maths and the apply script."""
from pathlib import Path

from echo.update import Updater, _apply_script, _single_root, newer, pick_asset, version_of


def test_version_maths():
    assert version_of("v2.19.0") == (2, 19, 0)
    assert version_of("2.18") == (2, 18, 0)
    assert version_of("") == (0, 0, 0)
    assert newer("2.19.0", "2.18.0")
    assert not newer("2.18.0", "2.18.0")
    assert not newer("2.9.0", "2.18.0")


def test_pick_asset_prefers_a_zip():
    release = {"assets": [{"name": "notes.txt", "browser_download_url": "u1"},
                          {"name": "echo_2.19.0.zip", "browser_download_url": "u2",
                           "size": 1234}]}
    assert pick_asset(release)["browser_download_url"] == "u2"
    assert pick_asset({"assets": []}) is None


def test_single_root_unwraps_a_folder(tmp_path):
    inner = tmp_path / "echo_2.19.0"
    (inner / "python").mkdir(parents=True)
    assert _single_root(tmp_path) == inner
    (tmp_path / "VERSION").write_text("2.19.0")
    assert _single_root(tmp_path) == tmp_path


def test_apply_script_keeps_data(tmp_path):
    script = _apply_script(Path(r"C:\Temp\echo_2.19.0"), Path(r"C:\Apps\echo"))
    assert "robocopy" in script and "/XD data" in script
    assert r"C:\Apps\echo\echo.exe" in script
    assert "del \"%~f0\"" in script


def test_available_follows_latest(tmp_path):
    (tmp_path / "VERSION").write_text("2.18.0", encoding="utf-8")
    updater = Updater(tmp_path, tmp_path / "data", "Meto-ce/echo")
    assert updater.current == "2.18.0"
    assert not updater.available
    updater.latest = {"version": "v2.19.0"}
    assert updater.available
    updater.latest = {"version": "v2.18.0"}
    assert not updater.available


def test_a_new_release_is_announced_once(tmp_path):
    (tmp_path / "VERSION").write_text("2.18.0", encoding="utf-8")
    updater = Updater(tmp_path, tmp_path / "data", "Meto-ce/echo")
    heard = []
    updater.on_found = heard.append
    updater.latest = {"version": "v2.19.0"}
    updater._announce()
    updater._announce()
    assert [item["version"] for item in heard] == ["v2.19.0"]
    # The same release must stay quiet across a restart.
    again = Updater(tmp_path, tmp_path / "data", "Meto-ce/echo")
    again.latest = {"version": "v2.19.0"}
    assert again._notified == "v2.19.0"
    heard.clear()
    again.on_found = heard.append
    again._announce()
    assert heard == []


def test_nothing_is_announced_when_we_are_current(tmp_path):
    (tmp_path / "VERSION").write_text("2.19.0", encoding="utf-8")
    updater = Updater(tmp_path, tmp_path / "data", "Meto-ce/echo")
    heard = []
    updater.on_found = heard.append
    updater.latest = {"version": "v2.19.0"}
    updater._announce()
    assert heard == []
