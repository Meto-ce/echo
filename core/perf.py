"""
perf.py - finding out *why* something felt slow, instead of guessing.

`StallWatch` notices when the UI thread has not run for a while (a window freezing while it
opens, a click that hangs) and writes where that thread was stuck - the Python stack at the
moment - to data/perf.log. It costs a 100 ms timer and one sleeping thread, and it writes only
when there really was a stall, so the log is a short list of real problems, each with its cause.

`timed("name")` is the same idea for code you suspect: it logs the call if it took too long.
"""
from __future__ import annotations

import sys
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

MAX_LOG_BYTES = 200_000


class StallWatch:
    def __init__(self, log_path: Path | None, threshold_ms: int = 250, clock=time.monotonic) -> None:
        self.log_path = Path(log_path) if log_path else None
        self.threshold = threshold_ms / 1000.0
        self._clock = clock
        self._beat = clock()
        self._main_id = threading.main_thread().ident
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._timer = None
        self._reported_beat = 0.0
        self.stalls: list[dict] = []                     # newest last, capped; handy in tests and diagnostics

    def start(self, qtimer_parent=None) -> None:
        """Begin watching. `qtimer_parent` is the Qt object that owns the heartbeat timer (the UI thread's)."""
        from PySide6.QtCore import QTimer
        self._timer = QTimer(qtimer_parent)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self.beat)
        self._timer.start()
        self._thread = threading.Thread(target=self._watch, name="echo-stallwatch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._timer is not None:
            self._timer.stop()

    def beat(self) -> None:
        self._beat = self._clock()

    def _watch(self) -> None:
        while not self._stop.wait(0.1):
            self.check()

    def check(self) -> dict | None:
        """One look: if the heartbeat is overdue, record where the UI thread is. Reports each stall once."""
        late = self._clock() - self._beat
        if late < self.threshold or self._beat == self._reported_beat:
            return None
        self._reported_beat = self._beat
        frame = sys._current_frames().get(self._main_id)
        where = "".join(traceback.format_stack(frame, limit=12)) if frame is not None else "(no frame)"
        entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "late_ms": int(late * 1000), "stack": where}
        self.stalls.append(entry)
        del self.stalls[:-50]
        self._write(f"[{entry['at']}] UI thread stalled for {entry['late_ms']} ms while:\n{where}\n")
        return entry

    def _write(self, text: str) -> None:
        if self.log_path is None:
            return
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists() and self.log_path.stat().st_size > MAX_LOG_BYTES:
                self.log_path.replace(self.log_path.with_suffix(".log.old"))
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(text)
        except OSError:
            pass


@contextmanager
def timed(name: str, limit_ms: float = 100.0, log_path: Path | None = None):
    """`with timed("open settings"):` - writes a line to perf.log if the block took longer than limit_ms."""
    started = time.perf_counter()
    try:
        yield
    finally:
        took = (time.perf_counter() - started) * 1000
        if took > limit_ms and log_path is not None:
            try:
                Path(log_path).parent.mkdir(parents=True, exist_ok=True)
                with Path(log_path).open("a", encoding="utf-8") as handle:
                    handle.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {name} took {took:.0f} ms\n")
            except OSError:
                pass
