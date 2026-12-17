"""
lexicon.py - the vocabulary file: memory/lexicon.json.

Every entry is a word, an expression or a sentence part, with a vector in the
24-dimension space from vectors.py. It is the file that lets echo build
sentences it never heard, instead of replaying whole ones.

    "سعيد": {
        "vector":   {"joy": 0.9, "energy": 0.5},
        "synonyms": ["مبسوط", "فرحان"],
        "antonyms": ["زعلان", "حزين"],
        "kind":     "word",             # word | expression | part
        "source":   "seed",             # seed | ai | sentence
        "count":    4
    }

A "part" also carries "role" (opener / core / closer) and "need". The generator
chains parts into new sentences; mock adds more of them from the provider.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from core import seed, vectors
from core.textnorm import NEGATORS, normalize, stems, tokens

KINDS = ("word", "expression", "part")
ROLES = ("opener", "core", "closer")

# words that carry no feeling and are not worth asking mock about
STOPWORDS = frozenset(normalize(w) for w in (
    "في من على الى إلى انا أنا انت أنت هو هي احنا إحنا هما ده دي دا دول ان إن كان كانت مع عن او أو يا بس لو ايه إيه "
    "ليه كده كدا اللي الي ده دلوقتي النهارده اي أي كل حاجة حاجه عايز عاوز عاوزه عايزه هل ممكن لازم "
    "جدا قوي اوي خالص بجد فعلا كتير شوية لسه برضه كمان اوى تماما "
    "the a an is are was to of and or in on it for you me my i this that with be at as very so"
).split())

POSITIVE = ("joy", "calm", "love", "pride", "hope", "energy")
NEGATIVE = ("sadness", "anger", "fear", "anxiety", "shame", "despair", "stress",
            "fatigue", "loneliness", "boredom")


def negate(vector: list[float]) -> list[float]:
    """'not happy' is not just 'minus happy': what is left behind is sadness."""
    flipped = vectors.invert(vector)
    positive = sum(max(0.0, vector[vectors.INDEX[d]]) for d in POSITIVE)
    negative = sum(max(0.0, vector[vectors.INDEX[d]]) for d in NEGATIVE)
    if positive > negative:
        flipped[vectors.INDEX["sadness"]] += 0.5 * min(1.0, positive)
    elif negative > 0:
        flipped[vectors.INDEX["calm"]] += 0.5 * min(1.0, negative)
        flipped[vectors.INDEX["hope"]] += 0.2 * min(1.0, negative)
    return flipped


class Lexicon:
    def __init__(self, root: Path) -> None:
        self.path = Path(root) / "memory" / "lexicon.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.entries: dict[str, dict[str, Any]] = {}
        self._index: dict[str, str] = {}
        self._longest = 1
        self._load()

    # -- io --------------------------------------------------------------------
    def _load(self) -> None:
        try:
            with self.path.open(encoding="utf-8") as handle:
                self.entries = json.load(handle)
        except (OSError, json.JSONDecodeError):
            self.entries = {}
        added = 0
        for word, weights in seed.WORDS.items():
            added += self._seed_one(word, weights, "word")
        for phrase, weights in seed.EXPRESSIONS.items():
            added += self._seed_one(phrase, weights, "expression")
        for role, need, text, weights in seed.PARTS:
            added += self._seed_one(text, weights, "part", role=role, need=need)
        self._reindex()
        if added:
            self.save()

    def _seed_one(self, key: str, weights: dict[str, float], kind: str, **extra: Any) -> int:
        existing = self.entries.get(key)
        if existing is not None:
            if "kind" not in existing:               # an entry from an older version
                existing["kind"] = "expression" if " " in key.strip() else "word"
            return 0
        entry = {"vector": dict(weights), "synonyms": [], "antonyms": [],
                 "kind": kind, "source": "seed", "count": 1}
        entry.update(extra)
        self.entries[key] = entry
        return 1

    def reload(self) -> None:
        """Read memory/lexicon.json again, keeping the seeds, and rebuild the word index."""
        with self._lock:
            self.entries = {}
            self._index = {}
            self._longest = 1
        self._load()

    def absorb(self, entries: dict[str, Any]) -> int:
        """Take another lexicon's entries: words echo does not have are added, the rest merge.

        Returns how many words are new. Only entries that look like a lexicon entry
        (a dict with a non-empty vector) are taken, so a wrong file adds nothing.
        """
        added = 0
        with self._lock:
            for word, entry in (entries or {}).items():
                if not isinstance(entry, dict) or not isinstance(entry.get("vector"), dict) or not entry["vector"]:
                    continue
                word = str(word).strip()
                if not word:
                    continue
                existing = self.entries.get(word)
                if existing is None:
                    fresh = dict(entry)
                    fresh.setdefault("kind", "expression" if " " in word else "word")
                    fresh.setdefault("source", "import")
                    fresh["synonyms"] = sorted({str(s) for s in fresh.get("synonyms") or [] if str(s).strip()})
                    fresh["antonyms"] = sorted({str(s) for s in fresh.get("antonyms") or [] if str(s).strip()})
                    self.entries[word] = fresh
                    added += 1
                    continue
                existing["count"] = max(int(existing.get("count", 0)), int(entry.get("count", 0)))
                for field in ("synonyms", "antonyms"):
                    bucket = set(existing.get(field) or [])
                    bucket.update(str(s) for s in entry.get(field) or [] if str(s).strip())
                    if bucket:
                        existing[field] = sorted(bucket)
                if existing.get("kind") == "part" and not existing.get("role"):
                    existing.update({k: entry[k] for k in ("role", "need") if k in entry})
        if added:
            self._reindex()
        return added

    def _reindex(self) -> None:
        index: dict[str, str] = {}
        longest = 1
        for key, entry in self.entries.items():
            if entry.get("kind") == "part":
                continue
            norm = normalize(key)
            if not norm:
                continue
            index.setdefault(norm, key)
            longest = max(longest, norm.count(" ") + 1)
        self._index = index
        self._longest = min(4, longest)

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".json.tmp")
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(self.entries, handle, ensure_ascii=False, indent=1, sort_keys=True)
            tmp.replace(self.path)

    # -- reading ---------------------------------------------------------------
    def resolve(self, word: str) -> str | None:
        """The stored key that this word (in any spelling, with any prefix) points at."""
        norm = normalize(word)
        for candidate in stems(norm) if " " not in norm else (norm,):
            key = self._index.get(candidate)
            if key is not None:
                return key
        return None

    def has(self, word: str) -> bool:
        return self.resolve(word) is not None

    def vector(self, word: str) -> list[float] | None:
        key = self.resolve(word)
        if key is None:
            return None
        return vectors.from_dict(self.entries[key]["vector"])

    def parts(self, role: str | None = None, need: str | None = None) -> list[tuple[str, list[float], dict]]:
        found = []
        for text, entry in self.entries.items():
            if entry.get("kind") != "part":
                continue
            if role and entry.get("role") != role:
                continue
            if need and entry.get("need") != need:
                continue
            found.append((text, vectors.from_dict(entry["vector"]), entry))
        return found

    def stats(self) -> dict[str, Any]:
        by_source: dict[str, int] = {}
        kinds = {kind: 0 for kind in KINDS}
        for entry in self.entries.values():
            source = str(entry.get("source", "?"))
            by_source[source] = by_source.get(source, 0) + 1
            kinds[entry.get("kind", "word")] = kinds.get(entry.get("kind", "word"), 0) + 1
        vocab = [e for e in self.entries.values() if e.get("kind") != "part"]
        return {
            "words": kinds["word"],
            "expressions": kinds["expression"],
            "parts": kinds["part"],
            "by_source": by_source,
            "with_synonyms": sum(1 for e in vocab if e.get("synonyms")),
            "with_antonyms": sum(1 for e in vocab if e.get("antonyms")),
        }

    # -- writing ---------------------------------------------------------------
    def add(self, word: str, weights: dict[str, float] | None = None, *,
            synonyms: list[str] | None = None, antonyms: list[str] | None = None,
            source: str = "ai", kind: str | None = None, **extra: Any) -> bool:
        word = (word or "").strip()
        if not word:
            return False
        with self._lock:
            key = self.resolve(word) if kind != "part" else (word if word in self.entries else None)
            entry = self.entries.get(key) if key else None
            if entry is None:
                if not weights:
                    return False
                entry = {"vector": dict(weights), "synonyms": [], "antonyms": [],
                         "kind": kind or ("expression" if " " in word else "word"),
                         "source": source, "count": 0}
                entry.update(extra)
                self.entries[word] = entry
                key = word
                if entry["kind"] != "part":
                    norm = normalize(word)
                    if norm:
                        self._index.setdefault(norm, word)
                        self._longest = max(self._longest, min(4, norm.count(" ") + 1))
            entry["count"] = int(entry.get("count", 0)) + 1
            for field, values in (("synonyms", synonyms), ("antonyms", antonyms)):
                bucket = set(entry.get(field, []))
                for value in values or []:
                    value = str(value).strip()
                    if value and value != key:
                        bucket.add(value)
                entry[field] = sorted(bucket)
        return True

    def add_part(self, role: str, need: str, text: str, weights: dict[str, float], source: str = "ai") -> bool:
        text = (text or "").strip()
        if role not in ROLES or not text or not weights or text in self.entries:
            return False
        return self.add(text, weights, source=source, kind="part", role=role, need=need)

    def inherit(self, new_word: str, from_word: str, *, opposite: bool = False) -> bool:
        """A synonym copies the vector, an antonym flips it."""
        base = self.vector(from_word)
        if base is None or self.has(new_word):
            return False
        target = vectors.invert(base) if opposite else list(base)
        weights = {name: round(value, 3) for name, value in zip(vectors.NAMES, target) if abs(value) >= 0.05}
        if not weights:
            return False
        return self.add(new_word, weights, source="ai")

    # -- sentences -------------------------------------------------------------
    @staticmethod
    def tokenize(text: str) -> list[str]:
        return tokens(text)

    def read(self, text: str) -> tuple[list[tuple[str, list[float]]], list[str]]:
        """Walk the sentence once: the vocabulary it knows (negation applied) and the rest."""
        words = tokens(text)
        found: list[tuple[str, list[float]]] = []
        unknown: list[str] = []
        i = 0
        while i < len(words):
            hit = None
            for size in range(min(self._longest, len(words) - i), 0, -1):
                chunk = " ".join(words[i:i + size])
                key = self.resolve(chunk)
                if key is not None:
                    hit = (key, size)
                    break
            if hit is None:
                if words[i] not in STOPWORDS and words[i] not in NEGATORS:
                    unknown.append(words[i])
                i += 1
                continue
            key, size = hit
            vector = vectors.from_dict(self.entries[key]["vector"])
            if i > 0 and words[i - 1] in NEGATORS and size == 1:
                vector = negate(vector)
            found.append((key, vector))
            i += size
        return found, unknown

    def sentence_vector(self, text: str) -> tuple[list[float], float]:
        """Mean of the vectors of what it knows, plus how much of the sentence that was."""
        words = [w for w in tokens(text) if w not in NEGATORS and w not in STOPWORDS]
        if not words:
            return [0.0] * vectors.SIZE, 0.0
        found, _ = self.read(text)
        if not found:
            return [0.0] * vectors.SIZE, 0.0
        covered = sum(max(1, k.count(" ") + 1) for k, _ in found)
        return vectors.blend([v for _, v in found]), min(1.0, covered / len(words))

    def unknown_words(self, text: str) -> list[str]:
        return self.read(text)[1]

    # -- words echo met but does not know yet ---------------------------------
    @property
    def pending_path(self) -> Path:
        return self.path.with_name("pending.json")

    def _read_pending(self) -> dict[str, int]:
        try:
            with self.pending_path.open(encoding="utf-8") as handle:
                data = json.load(handle)
            return {str(k): int(v) for k, v in data.items()}
        except (OSError, json.JSONDecodeError, ValueError, AttributeError):
            return {}

    def note_unknown(self, words: list[str]) -> int:
        """Remember words seen in conversation that the lexicon cannot place yet."""
        fresh = [w for w in words if w and not self.has(w) and w not in STOPWORDS and not w.isdigit()]
        if not fresh:
            return 0
        with self._lock:
            pending = self._read_pending()
            for word in fresh:
                pending[word] = pending.get(word, 0) + 1
            if len(pending) > 600:                     # keep the most repeated ones
                pending = dict(sorted(pending.items(), key=lambda kv: kv[1], reverse=True)[:400])
            tmp = self.pending_path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(pending, handle, ensure_ascii=False, indent=1, sort_keys=True)
            tmp.replace(self.pending_path)
        return len(fresh)

    def pending(self, limit: int = 8) -> list[str]:
        items = sorted(self._read_pending().items(), key=lambda kv: kv[1], reverse=True)
        return [w for w, _ in items if not self.has(w)][:limit]

    def clear_pending(self, words: list[str]) -> None:
        with self._lock:
            pending = self._read_pending()
            for word in words:
                pending.pop(word, None)
            tmp = self.pending_path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(pending, handle, ensure_ascii=False, indent=1, sort_keys=True)
            tmp.replace(self.pending_path)

    def merge_pending(self, counts: dict[str, int]) -> int:
        """Add another machine's words echo met but does not know yet, keeping the higher count."""
        merged = 0
        with self._lock:
            pending = self._read_pending()
            for word, count in (counts or {}).items():
                try:
                    number = int(count)
                except (TypeError, ValueError):
                    continue
                word = str(word).strip()
                if not word or self.has(word):
                    continue
                pending[word] = max(pending.get(word, 0), number)
                merged += 1
            if merged:
                if len(pending) > 600:
                    pending = dict(sorted(pending.items(), key=lambda kv: kv[1], reverse=True)[:400])
                tmp = self.pending_path.with_suffix(".tmp")
                with tmp.open("w", encoding="utf-8") as handle:
                    json.dump(pending, handle, ensure_ascii=False, indent=1, sort_keys=True)
                tmp.replace(self.pending_path)
        return merged
