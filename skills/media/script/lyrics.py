"""Where the words come from, and which one is being sung right now.

Lyrics are fetched from LRCLIB (https://lrclib.net), a free and open database
kept by its users, with a public API that needs no key and no account and
returns both timed lyrics (LRC) and plain ones. The alternatives were looked at
and rejected: Musixmatch wants a key and a paid plan for timed lyrics, and
Genius has no lyrics API at all, so the only way in would be reading their
pages, which their terms forbid and which breaks whenever they redraw them.

Nothing here runs on the drawing thread. Each lookup runs on its own worker,
one request at a time, and publishes its result under a lock; the drawing only
ever reads the last published state. Every answer is cached on disk - including "there is no
such song" - so playing a track again never goes back to the network. With no
network the player behaves exactly as it did before: no lyrics, no waiting.

The rule that decides the visible line is `line_at()`, a plain binary search
over the timestamps, so it is right after a seek in either direction and needs
no memory of where it was a moment ago.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://lrclib.net/api"
AGENT = "echo-notch (+https://github.com/Meto-ce/echo)"
TIMEOUT = 6.0
MAX_BYTES = 512 * 1024
LEAD = 0.12                 # show a line a hair before it is sung
RETRY_AFTER = 45.0          # seconds before trying the network again
GAP = 1.0                   # never more than one request a second
CACHE_LIMIT = 400           # files kept under data/lyrics/

IDLE = "idle"               # nothing is playing
LOADING = "loading"
READY = "ready"             # timed lyrics: a line can follow the music
PLAIN = "plain"             # words, but nobody timed them
INSTRUMENTAL = "instrumental"
NONE = "none"               # asked, no such song in the database
OFFLINE = "offline"         # the network failed; will try again later

TIME = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
WORD = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")     # enhanced LRC word tags
OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.I)
TAG = re.compile(r"\[[a-zA-Z#]+:[^\]]*\]")
SUFFIX = re.compile(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]\s*$")
FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.I)

_lock = threading.Lock()
_last_request = 0.0


class Unavailable(Exception):
    """The network did not answer. Not the same as 'no such song'."""


# -- reading the data we get back -----------------------------------------
def _clean(value) -> str:
    return " ".join(str(value or "").split())


def _seconds(minutes: str, seconds: str) -> float:
    try:
        return max(0.0, int(minutes) * 60.0 + float(str(seconds).replace(":", ".")))
    except (TypeError, ValueError):
        return 0.0


def parse_lrc(text) -> list:
    """[(seconds, line)] from an LRC file, in time order, empty lines dropped.

    One line may carry several timestamps (a repeated chorus), the file may
    carry an overall ``[offset:]`` in milliseconds, and enhanced LRC puts word
    timings inside the line - all three are handled here so the rest of the
    player only ever sees plain (time, text) pairs.
    """
    raw = str(text or "").replace("\r", "")
    if not raw.strip():
        return []
    match = OFFSET.search(raw)
    offset = 0.0
    if match:
        try:
            offset = int(match.group(1)) / 1000.0
        except ValueError:
            offset = 0.0
    found = []
    for line in raw.split("\n"):
        marks = TIME.findall(line)
        if not marks:
            continue
        words = _clean(WORD.sub("", TIME.sub("", line)))
        if not words:
            continue
        for minutes, seconds in marks:
            found.append((max(0.0, _seconds(minutes, seconds) - offset), words))
    found.sort(key=lambda pair: pair[0])
    kept = []
    for moment, words in found:
        if kept and abs(kept[-1][0] - moment) < 0.001 and kept[-1][1] == words:
            continue                      # the same line tagged twice
        kept.append((round(moment, 3), words))
    return kept


def parse_plain(text) -> str:
    """Lyrics with no timing: the text with its [metadata] tags taken out."""
    lines = []
    for line in str(text or "").replace("\r", "").split("\n"):
        clean = _clean(TAG.sub("", line))
        if clean:
            lines.append(clean)
    return "\n".join(lines)


def line_at(lines, position: float, lead: float = LEAD) -> int:
    """The line being sung at `position`; -1 before the first one.

    A binary search, not a cursor: it gives the same answer whether the player
    moved forward, jumped back, or restarted the track.
    """
    if not lines:
        return -1
    target = float(position) + lead
    low, high, best = 0, len(lines) - 1, -1
    while low <= high:
        middle = (low + high) // 2
        if float(lines[middle][0]) <= target:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    return best


def track_key(now: dict) -> str:
    """A stable name for what is playing, or "" when nothing is."""
    if not isinstance(now, dict) or not now.get("has_session"):
        return ""
    title = _clean(now.get("title"))
    if not title:
        return ""
    return f"{_clean(now.get('artist')).lower()}|{title.lower()}"


def search_terms(title: str, artist: str) -> list:
    """(artist, title) pairs to try, best first."""
    title, artist = _clean(title), _clean(artist)
    pairs = []

    def add(who, what):
        who, what = _clean(who), _clean(what)
        if what and (who, what) not in pairs:
            pairs.append((who, what))

    add(artist, title)
    add(artist, SUFFIX.sub("", title))           # "(Remastered 2011)", "[Live]"
    add(artist, FEAT.sub("", title))
    if not artist and " - " in title:
        left, _, right = title.partition(" - ")  # how a browser names a video
        add(left, right)
    return pairs


# -- talking to LRCLIB -----------------------------------------------------
def _json(url: str):
    """The decoded answer, None when the database has no such entry."""
    global _last_request
    with _lock:
        moment = time.monotonic()
        slot = max(moment, _last_request + GAP)
        _last_request = slot
    if slot > moment:
        time.sleep(min(slot - moment, GAP))
    request = urllib.request.Request(url, headers={
        "User-Agent": AGENT, "Accept": "application/json", "Lrclib-Client": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            body = answer.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            return None
        raise Unavailable(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise Unavailable(str(exc)) from exc
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except ValueError as exc:
        raise Unavailable("not json") from exc


def _get(artist: str, title: str, album: str, duration: float):
    params = {"artist_name": artist, "track_name": title}
    if album:
        params["album_name"] = album
    if duration > 0:
        params["duration"] = str(int(round(duration)))
    answer = _json(f"{API}/get?" + urllib.parse.urlencode(params))
    return answer if isinstance(answer, dict) else None


def _best(entries: list, title: str, artist: str, duration: float):
    """The closest search hit: timed lyrics first, then the nearest length."""
    def score(entry):
        found_title = _clean(entry.get("trackName")).lower()
        found_artist = _clean(entry.get("artistName")).lower()
        points = 0.0
        if found_title == title.lower():
            points -= 2.0
        if artist and found_artist == artist.lower():
            points -= 1.0
        if not entry.get("syncedLyrics"):
            points += 1.5
        length = float(entry.get("duration") or 0.0)
        if duration > 0 and length > 0:
            points += min(4.0, abs(length - duration) / 5.0)
        return points

    usable = [entry for entry in entries if isinstance(entry, dict)]
    return min(usable, key=score) if usable else None


def _search(artist: str, title: str, duration: float):
    params = {"track_name": title}
    if artist:
        params["artist_name"] = artist
    answer = _json(f"{API}/search?" + urllib.parse.urlencode(params))
    if isinstance(answer, list):
        return _best(answer, title, artist, duration)
    if isinstance(answer, dict) and answer.get("id"):
        return answer
    return None


def _search_text(query: str, title: str, artist: str, duration: float):
    """Free-text search: the way in when the fields are spelled differently.

    The database files Arabic tracks under both scripts and both spellings, and
    its structured search only finds one of them; the plain query finds either.
    """
    answer = _json(f"{API}/search?" + urllib.parse.urlencode({"q": query}))
    if isinstance(answer, list):
        return _best(answer, title, artist, duration)
    return None


def _result(entry: dict) -> dict:
    """Turn one LRCLIB entry into the small state the player keeps."""
    if entry.get("instrumental"):
        return {"state": INSTRUMENTAL, "source": "lrclib.net"}
    timed = parse_lrc(entry.get("syncedLyrics"))
    if timed:
        return {"state": READY, "lines": [[time, words] for time, words in timed],
                "plain": parse_plain(entry.get("plainLyrics")), "source": "lrclib.net",
                "title": _clean(entry.get("trackName")),
                "artist": _clean(entry.get("artistName"))}
    plain = parse_plain(entry.get("plainLyrics") or entry.get("syncedLyrics"))
    if plain:
        return {"state": PLAIN, "plain": plain, "source": "lrclib.net",
                "title": _clean(entry.get("trackName")),
                "artist": _clean(entry.get("artistName"))}
    return {"state": NONE, "source": "lrclib.net"}


def lookup(now: dict) -> dict:
    """Ask LRCLIB about what is playing. Raises Unavailable with no network.

    Four requests at most, the exact one first: a hit usually costs one, a track
    nobody has written down costs four, and either answer is cached.
    """
    title = _clean(now.get("title"))
    artist = _clean(now.get("artist"))
    album = _clean(now.get("album"))
    try:
        duration = float(now.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    pairs = search_terms(title, artist)
    for who, what in pairs[:2]:
        if not who:
            continue                    # /get needs an artist; /search can do without
        entry = _get(who, what, album, duration)
        if entry:
            return _result(entry)
    entry = _search(artist, title, duration)
    if entry:
        return _result(entry)
    entry = _search_text(" ".join(part for part in (artist, title) if part), title, artist,
                         duration)
    if entry:
        return _result(entry)
    return {"state": NONE, "source": "lrclib.net"}


# -- the state the player keeps -------------------------------------------
class Lyrics:
    """The lyrics of one track, and where the music is inside them.

    `fetch` is the network call; tests replace it. `folder` is where answers are
    cached; without it nothing is written to disk.
    """

    def __init__(self, folder=None, fetch=None, clock=time.monotonic) -> None:
        self.folder = Path(folder) if folder else None
        self._fetch = fetch or lookup
        self._clock = clock
        self._guard = threading.RLock()
        self._token = 0
        self.key = ""
        self.state = IDLE
        self.lines = []
        self.plain = ""
        self.index = -1
        self.text = ""
        self.position = 0.0
        self.detail = ""
        self.source = ""
        self.retry_at = 0.0
        self.fetches = 0            # how many times the network was asked

    # -- following the player ---------------------------------------------
    def follow(self, now: dict, position: float = 0.0) -> None:
        """Called every tick: keeps the lyrics and the line in step with the player."""
        key = track_key(now)
        if not key:
            self.clear()
            return
        with self._guard:
            changed = key != self.key
            stale = self.state == OFFLINE and self._clock() >= self.retry_at
        if changed:
            self.load(now)
        elif stale:
            self.load(now, force=True)
        self.update(position)

    def load(self, now: dict, force: bool = False) -> None:
        """Start over for the track in `now`; a cached answer lands at once."""
        key = track_key(now)
        with self._guard:
            self.key = key
            self._token += 1
            token = self._token
            self.lines, self.plain, self.index, self.text = [], "", -1, ""
            self.detail, self.source = "", ""
            self.position = 0.0
        cached = None if force else self._read_cache(key)
        if cached is not None:
            self._apply(cached)
            return
        with self._guard:
            self.state = LOADING
        worker = threading.Thread(target=self._work, args=(token, dict(now)), daemon=True,
                                  name="echo-lyrics")
        worker.start()

    def retry(self, now: dict) -> None:
        self.load(now, force=True)

    def clear(self) -> None:
        with self._guard:
            if not self.key and self.state == IDLE:
                return
            self.key = ""
            self._token += 1
            self.state = IDLE
            self.lines, self.plain, self.index, self.text = [], "", -1, ""
            self.detail, self.source = "", ""
            self.position = 0.0

    def update(self, position: float) -> None:
        """Move the line cursor to `position` (seconds into the track)."""
        with self._guard:
            self.position = max(0.0, float(position or 0.0))
            if self.state != READY:
                self.index, self.text = -1, ""
                return
            self.index = line_at(self.lines, self.position)
            self.text = self.lines[self.index][1] if self.index >= 0 else ""

    # -- what the drawing asks for ----------------------------------------
    def caption(self) -> str:
        """The one line the closed notch shows; "" when there is nothing to say."""
        with self._guard:
            return self.text if self.state == READY else ""

    def around(self) -> tuple:
        """(line before, the line now, the line after) for the open panel."""
        with self._guard:
            if not self.lines:
                return "", "", ""
            index = self.index
            if index < 0:
                return "", "", self.lines[0][1]
            before = self.lines[index - 1][1] if index > 0 else ""
            after = self.lines[index + 1][1] if index + 1 < len(self.lines) else ""
            return before, self.lines[index][1], after

    def has_words(self) -> bool:
        with self._guard:
            return self.state in (READY, PLAIN)

    # -- the worker --------------------------------------------------------
    def _work(self, token: int, now: dict) -> None:
        self.fetches += 1
        try:
            answer = self._fetch(now)
            failure = ""
        except Unavailable as exc:
            answer, failure = None, str(exc) or "no answer"
        except Exception as exc:                       # noqa: BLE001 - never kill the app
            answer, failure = None, f"{type(exc).__name__}: {exc}"
        with self._guard:
            if token != self._token:
                return                                 # the track changed while we asked
        if answer is None:
            with self._guard:
                self.state = OFFLINE
                self.detail = failure
                self.retry_at = self._clock() + RETRY_AFTER
            return
        # Cache first, then publish: a second play that starts the moment the
        # first answer lands must find the answer on disk, not ask again.
        self._write_cache(self.key, answer)
        self._apply(answer)

    def _apply(self, answer: dict) -> None:
        lines = []
        for moment, words in answer.get("lines") or []:
            try:
                lines.append((float(moment), str(words)))
            except (TypeError, ValueError):
                continue
        lines.sort(key=lambda pair: pair[0])
        state = str(answer.get("state") or NONE)
        if state == READY and not lines:
            state = NONE
        with self._guard:
            self.state = state
            self.lines = lines
            self.plain = str(answer.get("plain") or "")
            self.detail = str(answer.get("detail") or "")
            self.source = str(answer.get("source") or "")
            self.index, self.text = -1, ""
            self.update(self.position)

    # -- the cache ---------------------------------------------------------
    def _path(self, key: str):
        if self.folder is None or not key:
            return None
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
        return self.folder / f"{digest}.json"

    def _read_cache(self, key: str):
        path = self._path(key)
        if path is None or not path.is_file():
            return None
        try:
            if path.stat().st_size > MAX_BYTES:
                return None                    # not worth reading on the drawing thread
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(stored, dict) or stored.get("key") != key:
            return None
        answer = stored.get("result")
        return answer if isinstance(answer, dict) else None

    def _write_cache(self, key: str, answer: dict) -> None:
        path = self._path(key)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"key": key, "at": time.time(), "result": answer},
                                       ensure_ascii=False), encoding="utf-8")
        except OSError:
            return
        try:
            files = sorted(path.parent.glob("*.json"), key=lambda item: item.stat().st_mtime)
            for old in files[:-CACHE_LIMIT]:
                old.unlink(missing_ok=True)
        except OSError:
            pass
