"""
selftune.py - echo getting better at *your* use of it.

Two small, honest mechanisms (no model, no network, nothing leaves the machine):

* `Usage` counts which sections you open and what you search for, in data/usage.json.
* `advise` / `apply` turn those counts into a few performance settings: poll the media
  session faster if you live in the media tab, slower if you never open it; the same for
  system controls. Every change is logged in data/selftune.json with its reason and is
  only ever made to settings the person has not tuned away from the defaults... and can be
  switched off (selftune.auto) or undone (`revert`).

Engine health (resting blocked search engines) lives in core.websearch.EngineHealth.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

MIN_OPENS = 30                 # opens of any section before the tuner has an opinion
FLUSH_EVERY = 30.0             # seconds between disk writes


def _read(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


class Usage:
    """Counters per (feature, key). hit() is cheap and thread safe; the disk is touched at most every 30 s."""

    def __init__(self, path: Path, clock=time.time) -> None:
        self.path, self._clock = Path(path), clock
        self._lock = threading.Lock()
        self._counts: dict[str, dict[str, int]] = {
            f: {k: int(v) for k, v in keys.items()} for f, keys in (_read(self.path).get("counts") or {}).items()
            if isinstance(keys, dict)}
        self._dirty = False
        self._saved = clock()

    def hit(self, feature: str, key: str = "") -> None:
        key = (key or "-").strip().lower()[:80]
        with self._lock:
            bucket = self._counts.setdefault(feature, {})
            bucket[key] = bucket.get(key, 0) + 1
            if len(bucket) > 200:                                  # keep the long tail from growing forever
                for k, _ in sorted(bucket.items(), key=lambda kv: kv[1])[:50]:
                    bucket.pop(k, None)
            self._dirty = True
            due = self._clock() - self._saved >= FLUSH_EVERY
        if due:
            self.flush()

    def count(self, feature: str, key: str | None = None) -> int:
        with self._lock:
            bucket = self._counts.get(feature, {})
            return sum(bucket.values()) if key is None else bucket.get(key.lower(), 0)

    def top(self, feature: str, n: int = 5) -> list[tuple[str, int]]:
        with self._lock:
            return sorted(self._counts.get(feature, {}).items(), key=lambda kv: -kv[1])[:n]

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            data = {"counts": self._counts}
            self._dirty, self._saved = False, self._clock()
        _write(self.path, data)

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()
            self._dirty = True
        self.flush()

    def merge(self, counts: dict[str, dict[str, int]]) -> int:
        """Add counters from another machine, keeping the higher count for each key."""
        merged = 0
        with self._lock:
            for feature, keys in (counts or {}).items():
                if not isinstance(keys, dict):
                    continue
                bucket = self._counts.setdefault(str(feature), {})
                for key, value in keys.items():
                    try:
                        number = int(value)
                    except (TypeError, ValueError):
                        continue
                    bucket[str(key)] = max(bucket.get(str(key), 0), number)
                    merged += 1
            self._dirty = True
        self.flush()
        return merged


# (setting, default, if the section is heavily used, if it is never used)
RULES = (
    ("media", "ui.media.poll_ms", 2000, 1500, 4000),
    ("system", "ui.system.poll_ms", 2500, 2000, 5000),
)


def _get(settings: dict, path: str, default: Any = None) -> Any:
    node: Any = settings
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def _set(settings: dict, path: str, value: Any) -> None:
    node = settings
    parts = path.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def advise(settings: dict, usage: Usage) -> list[dict]:
    """[{path, old, new, reason}] - only for settings still sitting on their default value."""
    total = usage.count("section")
    if total < MIN_OPENS:
        return []
    out = []
    for section, path, default, busy, unused in RULES:
        current = _get(settings, path, default)
        if current != default:                                       # the person (or an earlier tune) chose it
            continue
        opened = usage.count("section", section)
        share = opened / total
        if share >= 0.25:
            new, why = busy, f"{section} is {share:.0%} of your opens"
        elif opened == 0:
            new, why = unused, f"you never open {section}"
        else:
            continue
        out.append({"path": path, "old": current, "new": new, "reason": why})
    return out


def apply(settings: dict, usage: Usage, log_path: Path) -> list[dict]:
    """Make the advised changes if selftune.auto is on, and write them to the log."""
    cfg = settings.get("selftune") or {}
    if not cfg.get("enabled", True) or not cfg.get("auto", True):
        return []
    changes = advise(settings, usage)
    if not changes:
        return []
    for change in changes:
        _set(settings, change["path"], change["new"])
    log = _read(log_path)
    log.setdefault("applied", []).extend({**c, "at": time.strftime("%Y-%m-%d %H:%M")} for c in changes)
    log["applied"] = log["applied"][-50:]
    _write(log_path, log)
    return changes


def revert(settings: dict, log_path: Path) -> int:
    """Put every logged change back to its old value and empty the log; returns how many."""
    log = _read(log_path)
    applied = log.get("applied") or []
    for change in reversed(applied):
        _set(settings, change["path"], change["old"])
    _write(log_path, {"applied": []})
    return len(applied)
