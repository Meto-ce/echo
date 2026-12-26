"""Echo Notch - Python entry point.

The C++ host starts this file with ``--host`` and then talks to it over stdin and
stdout, one JSON object per line:

    host -> python   init, tick, pointer, visible, env, command, quit
    python -> host   scene, size, presence, autostart, visible, idle, ack, log, quit

Everything the user sees is decided here; the host only draws.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import shutil
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import echo  # noqa: E402
from echo.notch import CANVAS_H, CANVAS_W, Notch  # noqa: E402


class Channel:
    """Line-delimited JSON over the host's pipes."""

    def __init__(self, reader, writer) -> None:
        self._reader = reader
        self._writer = writer
        self._sized = False

    def read(self):
        line = self._reader.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            return ""
        try:
            message = json.loads(line)
            return message if isinstance(message, dict) else ""
        except ValueError:
            return ""

    def write(self, payload: dict) -> None:
        self.write_raw(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))

    def write_raw(self, text: str) -> None:
        try:
            self._writer.write(text.encode("utf-8", errors="replace"))
            self._writer.write(b"\n")
            self._writer.flush()
        except (OSError, ValueError):
            raise SystemExit(0)

    def size(self, width: int, height: int) -> None:
        if self._sized:
            return
        self._sized = True
        self.write({"t": "size", "w": width, "h": height})

    def log(self, message: str) -> None:
        self.write({"t": "log", "msg": str(message)[:400]})


# Motion runs on a fixed step so the animation looks the same whatever the host's
# frame pacing does; the tick only says how much real time has gone by.
FIXED_STEP = 1.0 / 120.0


def host_loop(channel: "Channel") -> int:
    notch = Notch(ROOT)
    channel.size(CANVAS_W, CANVAS_H)
    last = ""
    last_fps = 0
    system_clock = 0.0
    accumulator = 0.0
    boost = 0.0
    last_state = None

    while True:
        message = channel.read()
        if message is None:
            return 0
        if message == "":
            continue
        kind = message.get("t")
        if kind == "quit":
            return 0
        if kind == "init":
            notch.scale = float(message.get("scale", 1.0) or 1.0)
            notch.font_name = str(message.get("font", "") or notch.font_name)
            continue

        if kind == "env":
            notch.set_env(message)
        elif kind == "command":
            notch.command(str(message.get("name", "")))

        dt = 0.0
        if kind == "pointer" and message.get("kind") == "move":
            # Moves only update the pointer; the next tick draws. Rendering one
            # frame per mouse message would let a fast mouse build a backlog.
            notch.pointer("move", float(message.get("x", 0.0)), float(message.get("y", 0.0)))
            boost = 0.6
            continue
        if kind == "tick":
            dt = float(message.get("dt", 0.016) or 0.016)
            if not 0.0 < dt <= 0.5:
                dt = 0.0
            system_clock += dt
            if system_clock >= 1.0:
                system_clock = 0.0
                notch.system.sample()
        elif kind == "drop":
            notch.dropped([str(path) for path in (message.get("paths") or [])])
        elif kind == "key":
            notch.key(message.get("ch"), str(message.get("code", "") or ""))
        elif kind == "pointer":
            notch.pointer(str(message.get("kind", "move")), float(message.get("x", 0.0)),
                          float(message.get("y", 0.0)), str(message.get("id", "") or ""))
            # Ask for full-rate frames the moment anything is touched: waiting for
            # the next idle frame makes the reaction feel late even when the
            # animation itself is smooth.
            boost = 0.6

        if dt:
            for skill in notch.skills:
                skill.tick(notch.ctx, dt)
            accumulator += dt
            steps = 0
            while accumulator >= FIXED_STEP and steps < 12:
                notch.step(FIXED_STEP)
                accumulator -= FIXED_STEP
                steps += 1
            if accumulator > 0.25:
                accumulator = 0.0

        frame = notch.draw()
        state = notch.window_state()
        if state != last_state:
            last_state = state
            channel.write(state)
        while notch.outbox:
            channel.write(notch.outbox.pop(0))
        wanted = 60 if boost > 0.0 else notch.wanted_fps
        boost = max(0.0, boost - dt) if dt else boost
        if wanted != last_fps:
            last_fps = wanted
            channel.write({"t": "idle", "fps": wanted})
        payload = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
        if payload != last:
            channel.write_raw(payload)
            last = payload
        if kind == "tick":
            # The host paces itself on these. Without an answer for unchanged
            # frames it stopped sending ticks and the whole notch froze.
            channel.write({"t": "ack"})


def render_once(path) -> int:
    """Offline render: build one frame without a host, for tests and screenshots."""
    notch = Notch(ROOT)
    notch.set_open(True)
    for _ in range(120):
        frame = notch.frame(1 / 60.0)
    text = json.dumps(frame, ensure_ascii=False, indent=1)
    if path:
        Path(path).write_text(text, encoding="utf-8")
        print(f"wrote {path} ({len(frame['ops'])} ops, {len(frame['hits'])} hits)")
    else:
        print(text)
    return 0


def check() -> int:
    notch = Notch(ROOT, auto_install=False)
    print(f"echo notch {echo.__version__}")
    print(f"root: {ROOT}")
    print(f"media provider: {notch.media.source}")
    print(f"themes: {', '.join(t.name for t in notch.themes)}")
    print(f"skills: {len(notch.skills)} on, {len(notch.all_skills) - len(notch.skills)} off")
    problems = 0
    for skill in notch.skills:
        status = "ok" if not skill.error else "ERROR"
        print(f"  [{status}] {skill.id} v{skill.version} - {skill.name}")
        if skill.error:
            problems += 1
            print("    " + skill.error.replace("\n", "\n    ")[:800])
    print(f"settings: {notch.settings.path}")
    return 1 if problems else 0


def doctor() -> int:
    """Create a one-file, copyable diagnostic report."""
    notch = Notch(ROOT, auto_install=False)
    report = {
        "echo_notch": echo.__version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "architecture": platform.architecture()[0],
        "executable": sys.executable,
        "root": str(ROOT),
        "settings": str(notch.settings.path),
        "themes": [theme.name for theme in notch.themes],
        "skills": [
            {"id": skill.id, "version": skill.version, "status": "ok" if not skill.error else "error",
             "error": skill.error[:800] if skill.error else ""}
            for skill in notch.skills
        ],
        "host_log": str(ROOT / "data" / "host.log"),
        "python_log": str(ROOT / "data" / "notch.log"),
        "crash_reports": sorted(
            str(path) for path in (ROOT / "data" / "crashes").glob("crash-*.txt")
        )[-10:],
        "disk_free_mb": round(shutil.disk_usage(ROOT).free / (1024 * 1024), 1),
        "env": {
            "PATH": os.environ.get("PATH", ""),
            "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", ""),
        },
    }
    output = notch.data_dir / "doctor.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(output)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Echo Notch")
    parser.add_argument("--host", action="store_true", help="talk to the C++ host over stdio")
    parser.add_argument("--check", action="store_true", help="load everything and report")
    parser.add_argument("--frame", metavar="PATH", nargs="?", const="", help="render one frame")
    parser.add_argument("--doctor", action="store_true", help="write a full diagnostic report")
    args = parser.parse_args()

    if args.doctor:
        return doctor()
    if args.check:
        return check()
    if args.frame is not None:
        return render_once(args.frame or None)

    # Only the channel may write to stdout: a stray print must never corrupt the wire.
    out = sys.stdout.buffer
    sys.stdout = sys.stderr
    channel = Channel(sys.stdin.buffer, out)
    try:
        return host_loop(channel)
    except SystemExit:
        return 0
    except Exception:
        details = traceback.format_exc()
        try:
            crash_dir = ROOT / "data" / "crashes"
            crash_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            crash_path = crash_dir / f"crash-{stamp}.txt"
            crash_path.write_text(details, encoding="utf-8")
        except OSError:
            crash_path = None
        channel.log(details[:400])
        if crash_path:
            channel.log(f"crash report: {crash_path}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
