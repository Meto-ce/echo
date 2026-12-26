"""End-to-end check of the host protocol, without Windows.

Starts `python main.py --host`, speaks the same JSON lines the C++ host sends,
and checks that it answers with well-formed scenes.
"""
import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
import os
import tempfile

# Never read or write the user's own settings.
os.environ["ECHO_NOTCH_DATA"] = tempfile.mkdtemp(prefix="echo-notch-test-")

ROOT = Path(__file__).resolve().parent.parent


def run():
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "python" / "main.py"), "--host"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=str(ROOT), text=False, bufsize=0,
        env={**dict(__import__("os").environ), "PYTHONIOENCODING": "utf-8"},
    )
    incoming = queue.Queue()

    def pump():
        try:
            for raw in process.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    incoming.put(line)
        except Exception as exc:  # pragma: no cover - only on a broken pipe
            print("reader stopped:", exc)

    threading.Thread(target=pump, daemon=True).start()

    def send(payload):
        process.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        process.stdin.flush()

    def newest_scene(timeout=1.5):
        newest = None
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                message = json.loads(incoming.get(timeout=0.05))
            except queue.Empty:
                continue
            if message.get("t") == "scene":
                newest = message
        return newest

    size = None
    deadline = time.time() + 10
    while time.time() < deadline and size is None:
        try:
            message = json.loads(incoming.get(timeout=0.1))
        except queue.Empty:
            continue
        if message.get("t") == "size":
            size = message
    assert size and size["w"] == 900 and size["h"] == 680, size

    send({"t": "init", "w": 900, "h": 640, "scale": 1.0, "root": str(ROOT)})
    for _ in range(10):
        send({"t": "tick", "dt": 0.016})
    frame = newest_scene()
    assert frame, "no frame after the first ticks"
    assert frame["ops"], "empty frame"
    assert "shape" in frame, "frame has no interactive shape"
    collapsed = frame["shape"][2]

    # Clicking the collapsed body opens the notch.
    send({"t": "pointer", "kind": "click", "x": 450, "y": 18, "id": "notch.body"})
    for _ in range(120):
        send({"t": "tick", "dt": 0.016})
    grown = newest_scene()
    assert grown["shape"][2] > collapsed + 200, (collapsed, grown["shape"])
    assert grown["shape"][3] > 150, grown["shape"]

    for tab in ("system", "timer", "note", "media"):
        send({"t": "pointer", "kind": "click", "x": 450, "y": 26, "id": f"tab:{tab}"})
        for _ in range(4):
            send({"t": "tick", "dt": 0.016})
        rendered = newest_scene(0.6)
        assert rendered and len(rendered["ops"]) > 10, (tab, rendered and len(rendered["ops"]))

    # The gear opens the settings window: a second island in the same surface.
    send({"t": "pointer", "kind": "click", "x": 450, "y": 26, "id": "tab:settings"})
    for _ in range(60):
        send({"t": "tick", "dt": 0.016})
    settings_frame = newest_scene(0.8)
    assert settings_frame, "no frame after opening settings"
    panels = [rect for rect in settings_frame.get("shapes", []) if rect[3] > 400]
    assert panels, settings_frame.get("shapes")
    panel = panels[0]
    assert panel[1] > 40, panel
    assert any(hit[0].startswith("settings.") for hit in settings_frame["hits"])
    send({"t": "pointer", "kind": "click", "x": 450, "y": 26, "id": "panel.close"})
    for _ in range(4):
        send({"t": "tick", "dt": 0.016})

    send({"t": "pointer", "kind": "click", "x": 450, "y": 26, "id": "tab:timer"})
    for _ in range(3):
        send({"t": "tick", "dt": 0.016})
    newest_scene(0.4)
    send({"t": "pointer", "kind": "click", "x": 450, "y": 160, "id": "timer.toggle"})
    for _ in range(20):
        send({"t": "tick", "dt": 0.016})
    assert newest_scene(0.6), "no frame after a skill action"

    # Ticks are acknowledged even when nothing changes, or the host stops ticking.
    send({"t": "pointer", "kind": "outside"})
    for _ in range(90):
        send({"t": "tick", "dt": 0.016})
    time.sleep(0.5)
    while not incoming.empty():
        incoming.get()
    for _ in range(5):
        send({"t": "tick", "dt": 0.016})
    acks, deadline = 0, time.time() + 2
    while acks < 5 and time.time() < deadline:
        try:
            acks += json.loads(incoming.get(timeout=0.1)).get("t") == "ack"
        except queue.Empty:
            pass
    assert acks == 5, f"only {acks} of 5 ticks acknowledged"

    # The host reports a full-screen app; Python answers with what to do.
    send({"t": "env", "full": "window", "process": "C:/x/player.exe"})
    presence, deadline = None, time.time() + 3
    while time.time() < deadline and not (presence and presence["hide"]):
        try:
            message = json.loads(incoming.get(timeout=0.1))
        except queue.Empty:
            continue
        if message.get("t") == "presence":
            presence = message
    assert presence and presence["hide"] and presence["reveal"], presence

    send({"t": "quit"})
    process.wait(timeout=10)
    errors = process.stderr.read().decode("utf-8", errors="replace")
    assert "Traceback" not in errors, errors[-2000:]
    print(f"protocol ok: {collapsed:.0f}px collapsed -> "
          f"{grown['shape'][2]:.0f}x{grown['shape'][3]:.0f} expanded, every tab rendered")


if __name__ == "__main__":
    run()
