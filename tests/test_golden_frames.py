"""Golden frame checks for stable visual output."""
import hashlib
import json
import sys
from pathlib import Path
import os
import tempfile

# Never read or write the user's own settings.
os.environ["ECHO_DATA"] = tempfile.mkdtemp(prefix="echo-notch-test-")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.media import Provider
from echo.notch import Notch

GOLDEN = ROOT / "tests" / "golden" / "frames.json"


def seed_conversation():
    """A fixed conversation, so the chat frame pictures the same chat everywhere."""
    data = Path(os.environ["ECHO_DATA"])
    data.mkdir(parents=True, exist_ok=True)
    (data / "chat.json").write_text(json.dumps([
        {"role": "assistant", "text": "evening.", "source": "mock"},
        {"role": "user", "text": "hey"},
        {"role": "assistant", "text": "what are we building?", "source": "echo"},
        {"role": "user", "text": "the shelf"},
    ]), encoding="utf-8")


def render_jobs():
    seed_conversation()
    notch = Notch(ROOT)
    # Same picture on every machine: no real player and no live sensor readings.
    notch.media.provider = Provider()
    notch.system.sample = lambda: None
    notch.system.cpu = notch.system.memory = notch.system.battery = None
    notch.system.on_battery = False
    notch.settings.set("mode", "notch")
    notch.settings.set("theme", "Black")
    notch.settings.set("accent", "")
    notch.apply_settings()
    jobs = [("collapsed", None, False, None, False)]
    for skill in notch.skills:
        if skill.hidden:              # no view of its own, so no frame of its own
            continue
        jobs.append((skill.id, skill.id, True, None, False))
    jobs.extend([
        ("island", "media", True, "island", False),
        ("settings", None, False, None, True),
        ("satellite", None, False, None, False),
    ])
    rendered = {}
    for name, tab, is_open, mode, panel in jobs:
        notch.settings.set("mode", mode or "notch")
        notch.settings_open = False
        notch.satellites.clear()
        if tab:
            notch.active = tab
        if panel:
            notch.set_settings(True)
        notch.set_open(is_open)
        if name == "satellite":
            notch.notify("", "", "media")
        for _ in range(140):
            frame = notch.frame(1 / 60)
        normalized = {
            "kinds": [op[0] for op in frame.get("ops", []) if op],
            "shape": frame.get("shape"),
        }
        rendered[name] = {
            "sha256": hashlib.sha256(
                json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "ops": len(frame.get("ops", [])),
            "hits": len(frame.get("hits", [])),
            "shape": frame.get("shape"),
        }
    return rendered


def main():
    write = "--write" in sys.argv
    rendered = render_jobs()
    if write:
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(rendered, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {GOLDEN}")
        return 0
    if not GOLDEN.is_file():
        print(f"Missing golden manifest: {GOLDEN}")
        print("Run: py tests/test_golden_frames.py --write")
        return 1
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    failures = []
    for name in sorted(set(expected) | set(rendered)):
        if expected.get(name) != rendered.get(name):
            failures.append(f"{name}: expected={expected.get(name)}, rendered={rendered.get(name)}")
    if failures:
        print("Golden frame mismatch: " + ", ".join(failures))
        return 1
    print(f"golden frames ok: {len(rendered)} scenes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
