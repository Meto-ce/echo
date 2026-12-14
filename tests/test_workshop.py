import json

import pytest

from core.workshop import NotAllowed, Workshop


@pytest.fixture
def shop(tmp_path):
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "brain.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "clock.py").write_text("NAME = 'clock'\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.json").write_text('{"a": 1}', encoding="utf-8")
    (tmp_path / "themes").mkdir()
    return Workshop(tmp_path, runner=lambda: {"ok": True, "problems": []})


def test_core_is_off_limits(shop):
    for path in ("core/brain.py", "ui/island.py", "senses/camera.py", "main.py", "../outside.py"):
        with pytest.raises(NotAllowed):
            shop.relative(path)


def test_edges_are_allowed(shop):
    assert shop.relative("skills/new_skill.py") == "skills/new_skill.py"
    assert shop.relative("themes/neon.json") == "themes/neon.json"
    assert shop.relative("config/settings.json") == "config/settings.json"


def test_only_python_and_json(shop):
    with pytest.raises(NotAllowed):
        shop.relative("skills/run.bat")


def test_snapshot_then_restore_puts_it_back(shop):
    label = shop.snapshot("before")
    (shop.root / "skills" / "clock.py").write_text("NAME = 'broken'\n", encoding="utf-8")
    assert shop.restore(label)["ok"]
    assert (shop.root / "skills" / "clock.py").read_text(encoding="utf-8") == "NAME = 'clock'\n"


def test_baseline_is_created_once(shop):
    assert shop.ensure_baseline() == "baseline"
    (shop.root / "skills" / "clock.py").write_text("NAME = 'changed'\n", encoding="utf-8")
    shop.ensure_baseline()
    assert shop.restore()["ok"]
    assert (shop.root / "skills" / "clock.py").read_text(encoding="utf-8") == "NAME = 'clock'\n"


def test_a_broken_skill_is_rolled_back(shop):
    before = (shop.root / "skills" / "clock.py").read_text(encoding="utf-8")
    result = shop.apply("skills/clock.py", "def broken(:\n")
    assert result["ok"] is False and result["rolled_back"] is True
    assert (shop.root / "skills" / "clock.py").read_text(encoding="utf-8") == before


def test_a_failing_test_suite_rolls_back(shop):
    shop.runner = lambda: {"ok": False, "problems": ["FAILED tests/test_x.py::test_y"]}
    before = (shop.root / "skills" / "clock.py").read_text(encoding="utf-8")
    result = shop.apply("skills/clock.py", "NAME = 'fine'\n")
    assert result["ok"] is False and result["rolled_back"]
    assert (shop.root / "skills" / "clock.py").read_text(encoding="utf-8") == before


def test_bad_json_is_refused(shop):
    result = shop.apply("config/settings.json", "{not json")
    assert result["ok"] is False
    assert json.loads((shop.root / "config" / "settings.json").read_text(encoding="utf-8")) == {"a": 1}


def test_preview_shows_a_diff_and_writes_nothing(shop):
    preview = shop.preview("skills/clock.py", "NAME = 'clock2'\n")
    assert preview["changed"] and "-NAME = 'clock'" in preview["diff"]
    assert (shop.root / "skills" / "clock.py").read_text(encoding="utf-8") == "NAME = 'clock'\n"


def test_history_records_every_change(shop):
    shop.apply("skills/clock.py", "NAME = 'clock3'\n")
    actions = [entry["action"] for entry in shop.history()]
    assert "snapshot" in actions and "apply" in actions
