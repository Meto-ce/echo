from pathlib import Path

from core import startup


def test_startup_command_uses_python_and_main_for_source_run(monkeypatch):
    monkeypatch.setattr(startup.sys, "frozen", False, raising=False)
    command = startup.command(Path("D:/echo"))
    assert "main.py" in command
    assert command.startswith('"')


def test_startup_command_uses_executable_for_frozen_run(monkeypatch):
    monkeypatch.setattr(startup.sys, "frozen", True, raising=False)
    command = startup.command(Path("D:/echo"))
    assert "main.py" not in command
    assert command.startswith('"')
