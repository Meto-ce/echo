"""Render one frame per view for a quick visual check.

    python tools/frames.py out_folder
    python tools/preview.py out_folder/media.json out_folder/media.png
"""
import json
import sys
from pathlib import Path
import os
import tempfile

# Never read or write the user's own settings.
os.environ["ECHO_NOTCH_DATA"] = tempfile.mkdtemp(prefix="echo-notch-test-")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.notch import Notch  # noqa: E402


def run(notch, steps=140):
    frame = None
    for _ in range(steps):
        frame = notch.frame(1 / 60.0)
    return frame


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/frames")
    out.mkdir(parents=True, exist_ok=True)
    notch = Notch(ROOT)

    jobs = [("collapsed", None, False, None, False)]
    for tab in [s.id for s in notch.skills]:
        jobs.append((tab, tab, True, None, False))
    jobs.append(("island", "media", True, "island", False))
    jobs.append(("settings", None, False, None, True))
    jobs.append(("satellite", None, False, None, False))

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
            notch.notify("", "", "media", "media")
        frame = run(notch)
        path = out / f"{name}.json"
        path.write_text(json.dumps(frame, ensure_ascii=False), encoding="utf-8")
        print(f"{name}: {len(frame['ops'])} ops, {len(frame['hits'])} hits, "
              f"shapes={len(frame.get('shapes', []))}")
    notch.settings.set("mode", "notch")


if __name__ == "__main__":
    main()
