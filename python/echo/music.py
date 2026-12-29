"""Find a song on YouTube Music, then open it.

No API key and no account: ``ytmusicapi`` talks to the same endpoints the
YouTube Music page itself uses, unauthenticated, and returns the ``videoId`` of
a real track. A browser opened at ``music.youtube.com/watch?v=<id>`` starts
playing it, which is what "شغّل <اسم الأغنية>" promises.

YouTube Music answers almost any search with twenty fuzzy matches, so a result
is only taken when one of the words he typed actually appears in its title or
artist. When nothing matches - no library, no network, a name nothing is called
- ``resolve()`` returns nothing and the caller opens YouTube Music's own search
page for the name instead of a random song.
"""
from __future__ import annotations

import importlib
import math
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

from .win import IS_WINDOWS, NO_WINDOW

PACKAGE = "ytmusicapi"
MARKER = "song-install.txt"          # what the last install attempt did
RETRY_AFTER = 6 * 3600.0             # a failed install waits this long before another try
INSTALL_TIMEOUT = 240.0
LOCK_WAIT = 5.0                      # how long a second command waits for a running install

WATCH = "https://music.youtube.com/watch?v={video}"
SEARCH = "https://music.youtube.com/search?q={query}"
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
TIMEOUT = 12.0

_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي",
                       "ؤ": "و", "ة": "ه"})
_DIACRITICS = dict.fromkeys(
    map(ord, "\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652\u0653\u0654\u0655\u0670\u0640"), None)


def fold(text) -> str:
    """Lowercased, spelling-folded text, for comparing a name with a title."""
    folded = str(text or "").translate(_DIACRITICS).translate(_ALEF).lower()
    return re.sub(r"\s+", " ", folded).strip()


def available() -> bool:
    """Whether the search library is installed at all."""
    try:
        import ytmusicapi                                        # noqa: F401
        return True
    except Exception:                                            # noqa: BLE001
        return False


_install_lock = threading.Lock()


def _external_python() -> list:
    """A Python on PATH that can run pip, for a build that cannot pip into itself."""
    for candidate in (["py", "-3"], ["python"], ["python3"]):
        found = shutil.which(candidate[0])
        if found:
            return [found] + candidate[1:]
    return []


def _mark(marker, worked: bool, detail: str) -> None:
    """Remember what the last attempt did, so a failure is not retried per command."""
    if marker is None:
        return
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(("ok" if worked else "failed") + "\n" + str(detail) + "\n",
                          encoding="utf-8")
    except OSError:
        pass


def _recent_failure(marker: Path) -> bool:
    try:
        first = marker.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        return bool(first) and first[0].strip() == "failed" \
            and time.time() - marker.stat().st_mtime < RETRY_AFTER
    except OSError:
        return False


def install(data_dir=None, timeout: float = INSTALL_TIMEOUT,
            wait: float = LOCK_WAIT) -> tuple:
    """Install the search library with the interpreter echo runs under.

    ``(True, "")`` once it imports, else ``(False, why)`` where why is "frozen"
    (a built echo bundles its dependencies and cannot pip into itself), "busy"
    (another install is running), "recent" (one failed a moment ago), "timeout"
    or "pip". Never raises, never shows a traceback: the caller says it in
    Arabic and opens the search page instead.
    """
    if available():
        return True, ""
    if not _install_lock.acquire(timeout=max(0.0, float(wait))):
        return (True, "") if available() else (False, "busy")
    try:
        if available():
            return True, ""
        marker = Path(data_dir) / MARKER if data_dir else None
        if marker is not None and _recent_failure(marker):
            return False, "recent"
        # A built echo cannot pip into itself, so the library goes beside its
        # data and onto sys.path; a source run installs into its own Python.
        target = None
        if getattr(sys, "frozen", False):
            python = _external_python()
            if not python or data_dir is None:
                _mark(marker, False, "no python on PATH to install with")
                return False, "frozen"
            target = Path(data_dir) / "pylibs"
            command = python + ["-m", "pip", "install", "--quiet",
                                "--disable-pip-version-check", "--target", str(target), PACKAGE]
        else:
            command = [sys.executable, "-m", "pip", "install", "--quiet",
                       "--disable-pip-version-check", PACKAGE]
        why, detail = "", ""
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                  creationflags=NO_WINDOW if IS_WINDOWS else 0)
            detail = ((done.stdout or "") + (done.stderr or "")).strip()[-400:]
            if done.returncode != 0:
                why = "pip"
        except subprocess.TimeoutExpired:
            why, detail = "timeout", "timed out"
        except (OSError, subprocess.SubprocessError) as exc:
            why, detail = "pip", str(exc)
        if target is not None and target.is_dir() and str(target) not in sys.path:
            sys.path.insert(0, str(target))
        importlib.invalidate_caches()
        worked = available()
        _mark(marker, worked, detail)
        return worked, ("" if worked else why or ("frozen" if target is not None else "pip"))
    finally:
        _install_lock.release()


def watch_url(video_id: str) -> str:
    return WATCH.format(video=video_id)


def search_url(name: str) -> str:
    return SEARCH.format(query=urllib.parse.quote(" ".join(str(name or "").split())))


# What he says instead of a name when he is pointing at something the chat was
# already about: «شغل دي», "play it", "same one". None of it names a song, so a
# query made only of these is a question, not a request.
EMPTY = frozenset({
    "it", "its", "this", "that", "these", "those", "same", "one", "ones", "song", "songs",
    "track", "tracks", "tune", "thing", "stuff", "again", "one", "more",
    # folded: أ إ آ -> ا, ى ئ -> ي, ؤ -> و, ة -> ه
    "دي", "ده", "دا", "ديه", "دول", "كده", "كدا", "ذي",
    "الحاجه", "حاجه", "الشي", "شي",
    "اللي", "الي", "فاتت", "الفاتت", "اللي فاتت",
    "نفسها", "نفسه", "نفس", "هما",
    "الاغنيه", "اغنيه", "الاغنيات", "اغاني",
    "الموسيقي", "موسيقي", "التاني", "تاني", "تانيه",
})

# Words that say nothing about which song he means. "track" is in here because
# it is also in the title of a song, and a query of nothing but these is a
# search, not a request to play the first thing that comes back.
STOPWORDS = frozenset({
    "the", "a", "an", "and", "of", "by", "with", "music", "video",
    "audio", "official", "lyrics", "feat", "ft",
    "من", "في", "علي", "مع", "عن", "موسيقي", "فيديو",
    "رسمي", "كلمات", "لي",
})

# A word of one or two letters decides nothing: "it", "me", "دي", "هو". The
# guard used to accept them, which is how «play it» played a Melanie Martinez
# song because "it" is a whole word in «Tag, You're It».
SHORT = 3

# Said back when the words he typed cannot name a song. One line, no search.
ASK = "أغنية إيه؟ اكتب اسمها بعد «شغّل»"


def tokens(name: str) -> list:
    """The words worth matching on: three letters or more, and never a pronoun."""
    words = []
    for word in words_of(name):
        if len(word) >= SHORT and word not in STOPWORDS and word not in EMPTY:
            words.append(word)
        # «الليلة» and «ليلة» are the same song title as far as matching goes.
        rest = word[2:] if word.startswith("ال") else ""
        if len(rest) >= SHORT and rest not in STOPWORDS and rest not in EMPTY:
            words.append(rest)
    return words


def starts_like_a_sentence(name: str) -> bool:
    """Whether what he typed opens with a pronoun or a demonstrative.

    «it عايزك أذكى» opens with "it" and is a sentence; «love me» opens with a
    word that could be a title. A name almost never begins with one of these,
    and the one that does - "It's My Life" - is a round trip through Instinct,
    not a wrong song.
    """
    words = words_of(name)
    return bool(words) and words[0] in EMPTY


def meaningful(name: str) -> bool:
    """Whether what he typed could name a song at all.

    «love me» can - "love" is a word to look for. «play it», «شغل دي» and
    «شغل الحاجة دي» cannot: every word in them is a pronoun, a demonstrative or
    filler, so there is nothing to look for and nothing to ask YouTube Music.
    """
    return bool(tokens(name))


_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def words_of(text: str) -> list:
    """The words of a title or a query, folded, punctuation dropped."""
    return _WORD.findall(fold(text))


def relevant(name: str, item: dict) -> bool:
    """Whether a search hit has anything to do with what he typed.

    Whole words, not substrings: "track" must not be satisfied by "soundtrack",
    which is how a nonsense query would otherwise play Let It Go.
    """
    haystack = words_of(" ".join([str(item.get("title") or "")]
                                 + [str(artist.get("name") or "")
                                    for artist in item.get("artists") or []
                                    if isinstance(artist, dict)]))
    words = tokens(name)
    if not words:
        return False                      # nothing to judge by: a search, not a song
    for word in words:
        for candidate in haystack:
            if candidate == word or (len(word) >= 3 and candidate.startswith(word)):
                return True
    return False


def _search(name: str, filter: str | None = "songs", limit: int = 10) -> list:
    from ytmusicapi import YTMusic
    return YTMusic().search(name, filter=filter, limit=limit) or []


def _ask(query: str, timeout: float, filtered: bool = True) -> list:
    """One search, on its own thread, so a stuck endpoint cannot hold the caller.

    The request library has no timeout of its own, so the wait is the join.
    """
    box = {}

    def work() -> None:
        try:
            box["items"] = _search(query, filter="songs" if filtered else None,
                                   limit=10 if filtered else 20)
        except BaseException as exc:                             # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=work, name="echo-song", daemon=True)
    worker.start()
    worker.join(max(1.0, float(timeout)))
    if worker.is_alive():
        return []
    return [item for item in box.get("items") or [] if isinstance(item, dict)]


# "1.2B views", "45M views", "1,234,567 views" - the forms YouTube Music prints.
_COUNT = re.compile(r"(\d[\d.,]*)\s*([kmb])?")
_SCALE = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def plays(value) -> int:
    """How many plays a search hit reports, or -1 when it does not say."""
    if isinstance(value, bool):
        return -1
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip().lower()
    if not text:
        return -1
    match = _COUNT.search(text)
    if match is None:
        return -1
    number, suffix = match.group(1), match.group(2) or ""
    if suffix:
        try:
            return int(float(number.replace(",", "")) * _SCALE[suffix])
        except (ValueError, KeyError):
            return -1
    digits = number.replace(",", "").replace(".", "")
    return int(digits) if digits.isdigit() else -1


def _artists(item: dict) -> list:
    return [str(artist.get("name") or "") for artist in item.get("artists") or []
            if isinstance(artist, dict) and str(artist.get("name") or "").strip()]


def _same_title(query: str, item: dict) -> bool:
    """Whether the title is exactly what he typed.

    Exact on purpose: «Love Me» is a different song from «Love Me (feat. Drake
    & Future)», and the one with the feature in its name usually carries the
    bigger play count. He typed a title, so the song whose title that is comes
    first.
    """
    return fold(item.get("title")) == fold(query)


def _covered(query: str, item: dict) -> int:
    """How many of the words he typed appear in the title or the artists."""
    haystack = set(words_of(" ".join([str(item.get("title") or "")] + _artists(item))))
    hits = 0
    for word in tokens(query):
        if word in haystack or (len(word) >= 3
                                and any(candidate.startswith(word) for candidate in haystack)):
            hits += 1
    return hits


def _named_artist(query: str, candidates: list) -> list:
    """The candidates whose artist he typed himself, in search order.

    Naming the artist is his own ranking: play count is not consulted at all,
    and a hit whose artist he did not name does not get in the way of the one
    whose artist he did.
    """
    words = tokens(query)
    matched = []
    for entry in candidates:
        spoken = set(words_of(" ".join(_artists(entry[1]))))
        if any(word in spoken or (len(word) >= 3
                                  and any(candidate.startswith(word) for candidate in spoken))
               for word in words):
            matched.append(entry)
    return matched


# A hit is "prominent enough to be the song he means" when it has at least a
# hundredth of the plays the best match has. Below that it is a different
# song that happens to share the name - a cover, a demo, a track nobody plays -
# and it is not taken just because the search put it first.
PROMINENCE = 100


def _best(query: str, candidates: list, views: dict) -> tuple:
    """The match he probably means, not the first one the search happened to rank.

    Two signals, in this order:

    * play count, as a floor rather than a ranking. Sorting by plays outright
      picked «Love Me (feat. Drake & Future)» (1.1B) over «Love Me» by JMSN
      (70M) when checked against the live service, and that is not the song he
      meant. What the count is good for is throwing out the hits nobody plays:
      his machine played «Love Me» by Moon Rocket (13K) because it came first.
    * the search's own order, among the hits that clear the floor - and among
      those, a title that is exactly what he typed first, because
      «Love Me» and «Love Me (feat. ...)» are two different songs.

    With no play count anywhere in the response, nothing is guessed: the
    search's order stands, which is what the command did before.
    """
    counts = {str(item.get("videoId")): views.get(str(item.get("videoId")), -1)
              for _, item in candidates}
    known = [count for count in counts.values() if count > 0]
    if not known:
        return candidates[0]
    floor = max(1, max(known) // PROMINENCE)
    prominent = [entry for entry in candidates if counts[str(entry[1].get("videoId"))] >= floor]
    exact = [entry for entry in prominent if _same_title(query, entry[1])]
    pool = exact or prominent or candidates
    return min(pool, key=lambda entry: entry[0])


def _view_counts(items: list) -> dict:
    """videoId -> plays, and (title, first artist) -> plays, from one search."""
    counts = {}
    for item in items:
        count = plays(item.get("views"))
        if count < 0:
            continue
        video_id = str(item.get("videoId") or "")
        if video_id:
            counts[video_id] = count
        artists = _artists(item)
        if artists:
            counts[(fold(item.get("title")), fold(artists[0]))] = count
    return counts


def _plays_for(item: dict, counts: dict) -> int:
    video_id = str(item.get("videoId") or "")
    if video_id in counts:
        return counts[video_id]
    artists = _artists(item)
    if artists:
        return counts.get((fold(item.get("title")), fold(artists[0])), -1)
    return -1


def _track(item: dict, confident: bool = True) -> dict:
    video_id = str(item.get("videoId") or "")
    return {"video_id": video_id, "url": watch_url(video_id),
            "title": str(item.get("title") or "").strip(),
            "artist": ", ".join(name for name in _artists(item) if name),
            "confident": bool(confident)}


def _title_matches(query: str, item: dict) -> bool:
    """Whether the title itself carries one of the words he typed."""
    haystack = set(words_of(item.get("title")))
    for word in tokens(query):
        if word in haystack or (len(word) >= 3
                                and any(candidate.startswith(word) for candidate in haystack)):
            return True
    return False


def _confident(query: str, candidates: list, views: dict, named: bool, pick: tuple) -> bool:
    """Whether the pick is the song he named, not just the first plausible hit.

    Confident when the title carries one of the words he typed and he either
    named the artist, typed the title exactly, or the pick carries at least a
    tenth of the plays the best relevant hit has. A hit that only matched on the
    artist - «it is a trend» once met a song by an artist called TREND - is a
    guess, and with no play counts anywhere there is nothing to judge by: a
    short name that cannot be confirmed goes to Instinct instead of opening
    something random.
    """
    if not _title_matches(query, pick[1]):
        return False           # only the artist matched: that is a guess, not a name
    if named:
        return True
    if _same_title(query, pick[1]):
        return True
    known = [count for count in (views.get(str(item.get("videoId")), -1)
                                 for _, item in candidates) if count > 0]
    if not known:
        return False
    return views.get(str(pick[1].get("videoId")), -1) >= max(known) / 10


def resolve(name: str, timeout: float = TIMEOUT) -> dict | None:
    """The song that is really about ``name``, or None.

    The word-match guard is the floor: a hit that has nothing to do with what he
    typed is never played, however many plays it has. Above that floor, a query
    with no artist in it goes to the most prominent match - play count when the
    response carries one, the search's own order when it does not - because the
    same name belongs to many songs and YouTube Music ranks for his region, not
    for which one he means.
    """
    query = " ".join(str(name or "").split())
    if not query:
        return None
    candidates = []
    for index, item in enumerate(_ask(query, timeout)):
        video_id = str(item.get("videoId") or "")
        if VIDEO_ID.match(video_id) and relevant(query, item):
            candidates.append((index, item))
    if not candidates:
        return None
    named = _named_artist(query, candidates)
    ranked = {}
    if named:
        candidates = named                     # he named the artist: no play count
    else:
        counts = {}
        for _, item in candidates:
            count = plays(item.get("views"))
            if count >= 0:
                counts[str(item.get("videoId"))] = count
        if len(candidates) > 1 and any(_plays_for(item, counts) < 0 for _, item in candidates):
            # The songs list carries no play count; the wider search does, so
            # one more request decides between two songs with the same name.
            counts.update(_view_counts(_ask(query, min(4.0, max(1.0, timeout / 3.0)), False)))
        ranked = {str(item.get("videoId")): _plays_for(item, counts) for _, item in candidates}
        candidates = [_best(query, candidates, ranked)]
    pick = candidates[0]
    return _track(pick[1], confident=_confident(query, candidates, ranked, bool(named), pick))


def open_url(url: str) -> bool:
    """Hand a URL to the default browser."""
    try:
        webbrowser.open(str(url))
        return True
    except Exception:                                            # noqa: BLE001 - no browser
        return False
