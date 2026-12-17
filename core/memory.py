"""
memory.py - everything echo learns, stored as plain JSON files.

    memory/pairs.json   { normalized_prompt: { "replies": { reply: {count, last} }, "hits": n } }
    memory/log.jsonl    one line per exchange: when, who answered, what was said
    memory/state.json   who is speaking right now (echo or mock)

No database, no dependencies. Readable, diffable, editable by hand.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from core.textnorm import normalize

NORM_VERSION = 2          # bump when core/textnorm.normalize changes how keys are made


class Memory:
    def __init__(self, root: Path) -> None:
        self.dir = Path(root) / "memory"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pairs_path = self.dir / "pairs.json"
        self.log_path = self.dir / "log.jsonl"
        self.state_path = self.dir / "state.json"
        self._lock = threading.Lock()
        self.pairs: dict[str, dict[str, Any]] = self._read_json(self.pairs_path, {})
        self.state: dict[str, Any] = self._read_json(self.state_path, {"speaker": "echo"})
        if not self.state_path.exists():
            self._write_json(self.state_path, self.state)
        self._migrate()

    # ------------------------------------------------------------------ io
    @staticmethod
    def _read_json(path: Path, default):
        try:
            with path.open(encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError):
            return default

    def _write_json(self, path: Path, data) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        tmp.replace(path)

    def save(self) -> None:
        with self._lock:
            self._write_json(self.pairs_path, self.pairs)
            self._write_json(self.state_path, self.state)

    def reload(self) -> None:
        """Read the files again: an imported memory file changed them under us."""
        with self._lock:
            self.pairs = self._read_json(self.pairs_path, {})
            self.state = self._read_json(self.state_path, {"speaker": "echo"})
        self._migrate()

    def merge(self, pairs: dict[str, dict[str, Any]]) -> int:
        """Add another memory file to this one, keeping the higher count for a reply.

        Returns how many prompts were new. Nothing is written until `save()`.
        """
        added = 0
        with self._lock:
            for key, entry in pairs.items():
                if not isinstance(entry, dict):
                    continue
                slot = self.pairs.get(key)
                if slot is None:
                    self.pairs[key] = entry
                    added += 1
                    continue
                slot["hits"] = int(slot.get("hits", 0)) + int(entry.get("hits", 0))
                replies = slot.setdefault("replies", {})
                for reply, meta in (entry.get("replies") or {}).items():
                    count = int((meta or {}).get("count", 0)) if isinstance(meta, dict) else int(meta or 0)
                    current = replies.get(reply)
                    if current is None:
                        replies[reply] = {"count": count, "last": str((meta or {}).get("last", ""))}
                    else:
                        current["count"] = max(int(current.get("count", 0)), count)
                slot["last_speaker"] = entry.get("last_speaker", slot.get("last_speaker", "echo"))
        return added

    def _migrate(self) -> None:
        """Re-key pairs written by an older normalizer so the same sentence stays one entry."""
        if int(self.state.get("norm_version", 1)) >= NORM_VERSION:
            return
        merged: dict[str, dict[str, Any]] = {}
        for key, entry in self.pairs.items():
            fresh = normalize(key)
            if not fresh:
                continue
            target = merged.setdefault(fresh, {"replies": {}, "hits": 0})
            target["hits"] += int(entry.get("hits", 0))
            target["last_speaker"] = entry.get("last_speaker", "echo")
            for reply, meta in entry.get("replies", {}).items():
                slot = target["replies"].setdefault(reply, {"count": 0, "last": ""})
                slot["count"] += int(meta.get("count", 0))
                slot["last"] = max(slot["last"], str(meta.get("last", "")))
        self.pairs = merged
        self.state["norm_version"] = NORM_VERSION
        self.save()

    # --------------------------------------------------------------- pairs
    def record(self, prompt_key: str, reply: str, speaker: str) -> None:
        if not prompt_key or not reply:
            return
        with self._lock:
            entry = self.pairs.setdefault(prompt_key, {"replies": {}, "hits": 0})
            entry["hits"] = int(entry.get("hits", 0)) + 1
            slot = entry["replies"].setdefault(reply, {"count": 0, "last": ""})
            slot["count"] = int(slot.get("count", 0)) + 1
            slot["last"] = time.strftime("%Y-%m-%d %H:%M:%S")
            entry["last_speaker"] = speaker
        self.log(prompt_key, reply, speaker)

    def rate(self, prompt_key: str, reply: str, good: bool) -> bool:
        """A thumbs up makes a reply count for more; a thumbs down removes it once it is spent."""
        with self._lock:
            entry = self.pairs.get(prompt_key)
            slot = (entry or {}).get("replies", {}).get(reply)
            if slot is None:
                return False
            if good:
                slot["count"] = int(slot.get("count", 0)) + 2
            else:
                slot["count"] = int(slot.get("count", 0)) - 2
                if slot["count"] <= 0:
                    del entry["replies"][reply]
                    if not entry["replies"]:
                        del self.pairs[prompt_key]
        self.save()
        return True

    def replies_for(self, prompt_key: str) -> list[tuple[str, int]]:
        entry = self.pairs.get(prompt_key, {})
        replies = entry.get("replies", {})
        return sorted(((text, int(meta.get("count", 0))) for text, meta in replies.items()),
                      key=lambda pair: pair[1], reverse=True)

    def prompts(self) -> list[str]:
        return list(self.pairs.keys())

    # ----------------------------------------------------------------- log
    def log(self, prompt: str, reply: str, speaker: str) -> None:
        line = json.dumps(
            {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "speaker": speaker,
             "prompt": prompt, "reply": reply},
            ensure_ascii=False,
        )
        try:
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass

    # --------------------------------------------------------------- state
    def speaker(self) -> str:
        return str(self.state.get("speaker", "echo"))

    def set_speaker(self, who: str) -> None:
        self.state["speaker"] = who
        self.save()

    # --------------------------------------------------------------- stats
    def growth(self, days: int = 14) -> list[dict[str, Any]]:
        """Per day: how many answers echo gave alone and how many needed the provider."""
        buckets: dict[str, dict[str, int]] = {}
        if self.log_path.exists():
            try:
                with self.log_path.open(encoding="utf-8") as handle:
                    for raw in handle:
                        try:
                            row = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        day = str(row.get("ts", ""))[:10]
                        if not day:
                            continue
                        kind = "local" if str(row.get("speaker", "")).startswith("echo") else "provider"
                        if str(row.get("speaker", "")) not in ("mock", "echo", "echo:generated"):
                            continue
                        slot = buckets.setdefault(day, {"local": 0, "provider": 0})
                        slot[kind] += 1
            except OSError:
                pass
        out = [{"day": day, **counts} for day, counts in sorted(buckets.items())]
        return out[-days:]

    def local_rate(self) -> float:
        """Share of all answers echo gave without asking the provider (0..1)."""
        local = provider = 0
        for row in self.growth(days=3650):
            local += row["local"]
            provider += row["provider"]
        total = local + provider
        return local / total if total else 0.0

    def stats(self) -> dict[str, Any]:
        total_replies = sum(len(entry.get("replies", {})) for entry in self.pairs.values())
        total_hits = sum(int(entry.get("hits", 0)) for entry in self.pairs.values())
        lines = 0
        if self.log_path.exists():
            with self.log_path.open(encoding="utf-8") as handle:
                lines = sum(1 for _ in handle)
        return {
            "prompts": len(self.pairs),
            "distinct_replies": total_replies,
            "exchanges": total_hits,
            "log_lines": lines,
            "speaker": self.speaker(),
        }
