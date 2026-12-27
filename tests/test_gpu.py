"""The graphics card in the third meter: reading nvidia-smi, and the fallback."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


import sys
sys.path.insert(0, str(ROOT / "python"))
from echo import system  # noqa: E402

SKILL = _load("echo_system_test", ROOT / "skills" / "system" / "script" / "main.py")


class Probe:
    def __init__(self, gpu=None, temp=None, name=None, battery=None):
        self.gpu_load = gpu
        self.gpu_temp = temp
        self.gpu_name = name
        self.battery = battery
        self.charging = False
        self.on_battery = False
        self.cpu = 12
        self.memory = 40


class Ctx:
    def __init__(self, probe):
        self.system = probe
        self.notifications = type("N", (), {"data": {"items": [], "dnd": False}})()


def test_a_real_line_is_read():
    name, load, temp = system.parse_gpu("NVIDIA RTX A2000, 7, 41")
    assert (name, load, temp) == ("NVIDIA RTX A2000", 7, 41)


def test_missing_values_are_not_numbers():
    name, load, temp = system.parse_gpu("NVIDIA RTX A2000, [N/A], [N/A]")
    assert name == "NVIDIA RTX A2000"
    assert load is None and temp is None


def test_nothing_at_all():
    assert system.parse_gpu("") == (None, None, None)
    assert system.parse_gpu("garbage") == (None, None, None)


def test_only_the_first_card_is_used():
    text = "NVIDIA RTX A2000, 3, 38\nIntel UHD, 1, 30"
    assert system.parse_gpu(text)[2] == 38


def test_the_meter_shows_the_card_when_there_is_one():
    ctx = Ctx(Probe(gpu=23, temp=44, name="NVIDIA RTX A2000"))
    state = SKILL.Skill().state(ctx)
    assert state["power_label"] == "GPU 44°"
    assert state["power_value"] == 23
    assert state["gpu_name"] == "NVIDIA RTX A2000"


def test_without_a_card_it_stays_a_battery():
    ctx = Ctx(Probe(battery=76))
    state = SKILL.Skill().state(ctx)
    assert state["power_label"] == "Battery"
    assert state["power_value"] == 76


def test_a_card_with_no_readable_temperature_still_shows():
    ctx = Ctx(Probe(gpu=5, temp=None))
    assert SKILL.Skill().state(ctx)["power_label"] == "GPU"


def test_the_view_binds_the_new_meter():
    view = json.loads((ROOT / "skills" / "system" / "view.json").read_text())
    labels = [c.get("label") for c in view["children"][2]["children"]]
    assert "{{power_label}}" in labels
    values = [c.get("value") for c in view["children"][2]["children"]]
    assert "{{power_value}}" in values
