"""Everything mock remembers, on disk and in plain JSON."""
from __future__ import annotations

import json
import time
from pathlib import Path


READ_ONLY = frozenset({"files.list", "files.read", "files.find", "files.stat", "system.status",
                       "apps.windows", "screen.info", "logs.read", "logs.env", "plan.list",
                       "plan.show", "mouse.position"})


class Store:
    """The five files mock lives on.

    pairs.json      every exchange, oldest first (trimmed to a few thousand)
    dictionary.json what echo can say on its own, with the dimensions it fits
                    and how often it landed
    lexicon.json    word -> dimension weights, seeded from the defaults
    actions.json    sentence -> the capability it ran, so mock can do it again
    log.jsonl       an append-only line per event, for looking back
    state.json      counters: how much was learned, how much came from memory
    """

    LIMIT = 2000

    def __init__(self, folder) -> None:
        self.folder = Path(folder)
        self.pairs: list[dict] = []
        self.dictionary: dict[str, dict] = {}
        self.lexicon: dict[str, dict[str, float]] = {}
        self.actions: dict[str, dict] = {}
        self.state: dict = {"learned": 0, "answered": 0, "from_memory": 0, "last": ""}
        self.load()

    # -- files -------------------------------------------------------------
    def _path(self, name: str) -> Path:
        return self.folder / name

    def load(self) -> None:
        self.pairs = _read_json(self._path("pairs.json"), []) or []
        self.dictionary = _read_json(self._path("dictionary.json"), {}) or {}
        self.lexicon = _read_json(self._path("lexicon.json"), {}) or {}
        self.actions = _read_json(self._path("actions.json"), {}) or {}
        state = _read_json(self._path("state.json"), {}) or {}
        if isinstance(state, dict):
            self.state.update(state)
        if not isinstance(self.pairs, list):
            self.pairs = []
        if not isinstance(self.dictionary, dict):
            self.dictionary = {}
        if not isinstance(self.lexicon, dict):
            self.lexicon = {}
        if not isinstance(self.actions, dict):
            self.actions = {}

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_json(self._path("pairs.json"), self.pairs[-self.LIMIT:])
        _write_json(self._path("dictionary.json"), self.dictionary)
        _write_json(self._path("lexicon.json"), self.lexicon)
        _write_json(self._path("actions.json"), self.actions)
        _write_json(self._path("state.json"), self.state)

    def log(self, event: str, **fields) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self._path("log.jsonl"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"t": round(time.time(), 3), "event": event, **fields},
                                        ensure_ascii=False) + "\n")
        except OSError:
            pass

    # -- what it knows -----------------------------------------------------
    def remember(self, said: str, answered: str, dimensions: dict[str, float],
                 source: str) -> None:
        self.pairs.append({"said": said[:400], "answered": answered[:400],
                           "dimensions": _top(dimensions, 4), "source": source,
                           "t": round(time.time(), 3)})
        self.pairs = self.pairs[-self.LIMIT:]
        self.state["learned"] = int(self.state.get("learned", 0)) + 1
        self.state["last"] = said[:120]
        self.save()

    def learn_phrase(self, phrase: str, dimensions: dict[str, float], source: str) -> None:
        phrase = phrase.strip()[:240]
        if not phrase:
            return
        entry = self.dictionary.get(phrase)
        if entry is None:
            self.dictionary[phrase] = {
                "tags": _top(dimensions, 4), "uses": 0, "wins": 0, "losses": 0,
                "source": source, "t": round(time.time(), 3),
            }
        else:
            entry["tags"] = _top(_merge(entry.get("tags") or {}, dimensions), 4)

    # -- what it did, so it can do it again --------------------------------
    def learn_action(self, said: str, cap: str, params: dict, ok: bool,
                     dimensions: dict[str, float]) -> None:
        """One sentence, the capability it ran, and whether it worked."""
        key = _key(said)
        if not key or not cap:
            return
        entry = self.actions.get(key) or {"said": str(said)[:200],
                                          "tags": _top(dimensions, 4), "uses": 0}
        entry["cap"] = str(cap)
        entry["params"] = {str(name): str(value)[:200]
                           for name, value in (params or {}).items()}
        entry["uses"] = int(entry.get("uses", 0)) + 1
        entry["ok"] = bool(ok)
        self.actions[key] = entry
        self.state["actions"] = int(self.state.get("actions", 0)) + 1
        self.save()

    def find_action(self, said: str, dimensions: dict[str, float]):
        """The capability this sentence ran before, or one that felt the same."""
        entry = self.actions.get(_key(said))
        if entry and entry.get("ok") and entry.get("cap"):
            return dict(entry)
        best, score = None, 0.0
        for candidate in self.actions.values():
            tags = candidate.get("tags") or {}
            if not candidate.get("ok") or not candidate.get("cap") or not tags:
                continue
            overlap = sum(min(dimensions.get(k, 0.0), float(v)) for k, v in tags.items())
            if overlap > score:
                best, score = candidate, overlap
        # A sentence that only *feels* the same may repeat a look, never a change.
        if best is not None and score >= 1.2 and best.get("cap") in READ_ONLY:
            return dict(best)
        return None

    def score_phrase(self, phrase: str, positive: bool) -> None:
        entry = self.dictionary.get(phrase)
        if entry is None:
            return
        entry["uses"] = int(entry.get("uses", 0)) + 1
        entry["wins" if positive else "losses"] = int(entry.get("wins" if positive else "losses", 0)) + 1
        if entry["losses"] > 2 + entry["wins"] * 2:
            entry["tags"] = {}                      # it never lands: stop offering it


def _read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def _write_json(path: Path, value) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _key(said) -> str:
    """A sentence as a key: lowercase, no punctuation, one space between words."""
    words = "".join(character if character.isalnum() or character.isspace() else " "
                    for character in str(said or "").lower()).split()
    return " ".join(words)[:200]


def _top(dimensions: dict, count: int) -> dict:
    ordered = sorted(((k, float(v)) for k, v in (dimensions or {}).items() if float(v) > 0),
                     key=lambda item: -item[1])
    return {k: round(v, 2) for k, v in ordered[:count]}


def _merge(first: dict, second: dict) -> dict:
    out = {k: float(v) for k, v in (first or {}).items()}
    for key, value in (second or {}).items():
        out[key] = out.get(key, 0.0) + float(value)
    return out
