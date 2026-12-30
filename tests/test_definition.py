"""echo in one document: what it can do, and the rules it follows.

The point is that a fresh Instinct, one that has never seen this machine, can
read the document and drive echo without guessing: the block protocol, the
levels, the confirm words, every capability, every command and every setting.
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import commands, definition                 # noqa: E402
from echo.canvas import Canvas                        # noqa: E402
from echo.notch import Notch                          # noqa: E402
from echo.view import Box                             # noqa: E402


@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


def test_the_definition_covers_what_actually_runs(notch):
    control = notch.by_id["control"].instance
    document = definition.build(notch)
    assert set(document["capabilities"]) == set(control.catalogue()["capabilities"])
    assert {row["id"] for row in document["commands"]} == {c.ident for c in commands.CATALOGUE}
    assert document["blocks"]["limits"]["steps_per_message"] == notch.hands.budget
    assert document["blocks"]["fence"] == "```echo"
    assert "تاكيد" in document["confirm"]["words"]
    assert document["tiers"]["confirm"].startswith("waits")


def test_the_definition_carries_every_level_and_what_it_lets_run(notch):
    document = definition.build(notch)
    levels = {row["id"]: row for row in document["levels"]}
    assert list(levels) == ["ask", "auto", "full"]
    assert levels["ask"]["runs_unasked"] == []
    assert "shell.run" in levels["full"]["runs_unasked"]
    assert levels["full"]["steps"] > levels["auto"]["steps"] >= levels["ask"]["steps"]


def test_the_definition_carries_the_settings_of_every_skill(notch):
    document = definition.build(notch)
    pages = document["settings"]["skills"]
    assert {"instinct", "voice", "chat"} <= set(pages)
    fields = {field["key"] for field in pages["instinct"]["fields"]}
    assert {"name", "language", "speak", "watch_hours"} <= fields
    assert {"agent_autonomy", "agent_full_ack", "agent_hands"} <= set(document["settings"]["core"])


def test_every_setting_the_instinct_skill_reads_is_declared():
    """A fresh install gets a working page, not blanks where a value is read."""
    declared = {field["key"] for field in json.loads(
        (ROOT / "skills" / "instinct" / "settings.json").read_text(encoding="utf-8"))["fields"]}
    source = "\n".join(path.read_text(encoding="utf-8")
                       for path in (ROOT / "skills" / "instinct" / "script").glob("*.py"))
    read = set(re.findall(r'setting\("([a-z_0-9]+)"', source))
    assert read and read <= declared, read - declared


def test_the_definition_is_written_where_anything_can_read_it(notch):
    path = definition.write(notch)
    assert Path(path).is_file()
    loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    assert loaded["app"]["protocol"] == definition.PROTOCOL
    assert loaded["capabilities"] and loaded["commands"]


def test_the_command_writes_it_and_the_teach_mentions_it(notch):
    instance = notch.by_id["instinct"].instance
    instance.signed_in, instance.next_poll = True, time.time() + 3600
    posted = []
    instance.queue_message = lambda text, files, reply=None: posted.append(text)
    notch.commands.invoke("definition.dump")
    assert (Path(notch.data_dir) / "definition.json").is_file()
    assert any("تعريف" in line or "definition" in line for line in posted), posted
    posted.clear()
    notch.commands.invoke("instinct.teach")
    assert any("definition.json" in line for line in posted), posted
    assert notch.hands.turn is None                    # teaching still arms nothing


def test_the_definition_explains_how_sure_the_engine_has_to_be(notch):
    document = definition.build(notch)
    engine = document["understanding"]
    assert engine["engine"].startswith("offline")
    assert engine["thresholds"]["ask"] < engine["thresholds"]["run"]
    assert "صح" in engine["answers"]["yes"] and "غلط" in engine["answers"]["no"]
    assert "confirm-tier capabilities" in engine["never_asks_about"]
    assert engine["review_pending"] == 0
