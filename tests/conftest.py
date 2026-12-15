"""Shared fixtures: a Runtime on a throwaway folder, with the provider replaced by a fake."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import config as config_module  # noqa: E402
from core.runtime import Runtime  # noqa: E402


class FakeProvider:
    """Stands in for the network: records prompts, answers from a queue."""

    def __init__(self):
        self.prompts = []
        self.replies = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if self.replies:
            return True, self.replies.pop(0), ""
        return True, f"reply to: {prompt[:30]}", ""


@pytest.fixture()
def rt(tmp_path):
    settings = copy.deepcopy(config_module.DEFAULTS)
    settings["ai"]["provider"] = "mock"
    shipped = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    settings["conditional"]["rules"] = shipped["conditional"]["rules"]
    settings["skills"] = shipped["skills"]
    runtime = Runtime(tmp_path, settings)
    runtime.fake = FakeProvider()
    runtime.providers.ask_sync = runtime.fake
    yield runtime
    runtime.stop()


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory, monkeypatch):
    """Tests must never write the real config/settings.json (the island saves on toggles)."""
    import shutil
    copy_path = tmp_path_factory.mktemp("settings") / "settings.json"
    if config_module.SETTINGS_PATH.exists():
        shutil.copy(config_module.SETTINGS_PATH, copy_path)
    monkeypatch.setattr(config_module, "SETTINGS_PATH", copy_path)
    # load() and save() go through settings_path(), so point that at the copy too
    monkeypatch.setattr(config_module, "settings_path", lambda: copy_path)
