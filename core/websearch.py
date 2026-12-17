"""
Web search with no API key, from several engines at once.

DuckDuckGo's HTML page alone is fragile: it answers scripted requests with a CAPTCHA page often enough
that "no results" became the usual outcome. So the engines run side by side and whatever answers
is merged and ranked by `core.searchsmart`:

  ddg        html.duckduckgo.com (POST)            web results
  ddg_lite   lite.duckduckgo.com                   web results, a second chance when ddg is blocked
  bing       bing.com (GET)                        web results, usually the one that always works
  wikipedia  <lang>.wikipedia.org API              encyclopedia hits + a summary for the answer card
  instant    api.duckduckgo.com                    a direct answer / definition when one exists

`search()` still returns a plain list (the notch and the tests use that). `search_full()` returns the
whole picture: results, a direct answer, suggestions, which engines answered, how long it took.

Every parser is pure (HTML in, results out) and the network is one function, `fetch`, so all of it is
tested offline. Answers are cached for ten minutes: asking again, or switching a filter, is instant.
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from typing import Callable

from core import searchsmart

ENDPOINT = "https://html.duckduckgo.com/html/"
LITE_ENDPOINT = "https://lite.duckduckgo.com/lite/"
BING_ENDPOINT = "https://www.bing.com/search"
INSTANT_ENDPOINT = "https://api.duckduckgo.com/"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36 echo/2.4")
MAX_BYTES = 1_500_000
CACHE_TTL = 600.0
CACHE_MAX = 64
DEFAULT_ENGINES = ("ddg", "bing", "wikipedia", "instant")


class SearchError(Exception):
    pass


class Blocked(SearchError):
    """The engine answered with a CAPTCHA / rate-limit page instead of results."""


# -- network: one function, replaceable in tests ---------------------------------------------
def fetch(url: str, data: dict | None = None, timeout: float = 8.0, headers: dict | None = None) -> str:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, headers={
        "User-Agent": USER_AGENT, "Accept-Language": "ar,en;q=0.8", **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, errors="replace")


# -- DuckDuckGo html ---------------------------------------------------------------------------
class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._mode: str | None = None
        self._buffer: list[str] = []
        self._current: dict | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            self._current = {"title": "", "url": unwrap(attrs.get("href") or ""), "snippet": ""}
            self._mode, self._buffer = "title", []
        elif tag in ("a", "div", "td") and "result__snippet" in classes and self._current is not None:
            self._mode, self._buffer = "snippet", []

    def handle_data(self, data):
        if self._mode:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if self._mode == "title" and tag == "a":
            self._current["title"] = " ".join("".join(self._buffer).split())
            self._mode = None
            if self._current["url"] and self._current["title"]:
                self.results.append(self._current)
            else:
                self._current = None
        elif self._mode == "snippet" and tag in ("a", "div", "td"):
            self._current["snippet"] = " ".join("".join(self._buffer).split())
            self._mode = None


def unwrap(href: str) -> str:
    """DuckDuckGo wraps links as //duckduckgo.com/l/?uddg=<real url>; ad links stay wrapped so they can be dropped."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        real = urllib.parse.parse_qs(parsed.query).get("uddg", [""])[0]
        href = real or href
    return href if href.startswith(("http://", "https://")) else ""


def parse(html: str, limit: int = 8) -> list[dict]:
    parser = _Parser()
    parser.feed(html)
    out = []
    for item in parser.results:
        host = urllib.parse.urlparse(item["url"]).netloc.removeprefix("www.")
        out.append({**item, "host": host})
        if len(out) >= limit:
            break
    return out


def looks_blocked(html: str) -> bool:
    flat = html.lower()
    return ("anomaly-modal" in flat or "unusual traffic" in flat or "captcha" in flat
            or "if this error persists" in flat or "challenge-form" in flat)


# -- DuckDuckGo lite ---------------------------------------------------------------------------
class _LiteParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._current: dict | None = None
        self._mode: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "a" and "result-link" in classes:
            self._current = {"title": "", "url": unwrap(attrs.get("href") or ""), "snippet": ""}
            self._mode, self._buffer = "title", []
        elif tag == "td" and "result-snippet" in classes and self._current is not None:
            self._mode, self._buffer = "snippet", []

    def handle_data(self, data):
        if self._mode:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if self._mode == "title" and tag == "a":
            self._current["title"] = " ".join("".join(self._buffer).split())
            self._mode = None
            if self._current["url"] and self._current["title"]:
                self.results.append(self._current)
        elif self._mode == "snippet" and tag == "td":
            self._current["snippet"] = " ".join("".join(self._buffer).split())
            self._mode = None


def parse_lite(html: str, limit: int = 10) -> list[dict]:
    parser = _LiteParser()
    parser.feed(html)
    return parser.results[:limit]


# -- Bing --------------------------------------------------------------------------------------
class _BingParser(HTMLParser):
    """<li class="b_algo"><h2><a href=..>title</a></h2> ... <p>snippet</p>; ads are <li class="b_ad">."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._in_item = False
        self._depth = 0
        self._current: dict | None = None
        self._mode: str | None = None
        self._buffer: list[str] = []
        self._h2 = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "li" and "b_algo" in classes:
            self._in_item, self._current = True, {"title": "", "url": "", "snippet": ""}
            return
        if not self._in_item or self._current is None:
            return
        if tag == "h2":
            self._h2 = True
        elif tag == "a" and self._h2 and not self._current["url"]:
            self._current["url"] = bing_unwrap(attrs.get("href") or "")
            self._mode, self._buffer = "title", []
        elif tag == "p" and not self._current["snippet"] and self._mode is None:
            self._mode, self._buffer = "snippet", []

    def handle_data(self, data):
        if self._mode:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if self._current is None:
            return
        if tag == "a" and self._mode == "title":
            self._current["title"] = " ".join("".join(self._buffer).split())
            self._mode = None
        elif tag == "h2":
            self._h2 = False
        elif tag == "p" and self._mode == "snippet":
            self._current["snippet"] = " ".join("".join(self._buffer).split())
            self._mode = None
        elif tag == "li" and self._in_item:
            if self._current["url"] and self._current["title"]:
                self.results.append(self._current)
            self._in_item, self._current = False, None


def bing_unwrap(href: str) -> str:
    """Bing result links go through /ck/a?...&u=a1<base64url of the real link>."""
    parsed = urllib.parse.urlparse(href)
    if parsed.netloc.endswith("bing.com") and parsed.path.startswith("/ck/"):
        value = urllib.parse.parse_qs(parsed.query).get("u", [""])[0]
        if value.startswith("a1"):
            payload = value[2:]
            try:
                href = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8", "replace")
            except Exception:
                return ""
    return href if href.startswith(("http://", "https://")) else ""


def parse_bing(html: str, limit: int = 10) -> list[dict]:
    parser = _BingParser()
    parser.feed(html)
    return parser.results[:limit]


# -- Wikipedia and the instant answer ---------------------------------------------------------
def parse_wikipedia(payload: str, lang: str, limit: int = 4) -> list[dict]:
    try:
        hits = json.loads(payload)["query"]["search"]
    except (ValueError, KeyError, TypeError):
        return []
    out = []
    for hit in hits[:limit]:
        title = str(hit.get("title") or "")
        if not title:
            continue
        snippet = re.sub(r"<[^>]+>", "", str(hit.get("snippet") or ""))
        out.append({"title": f"{title} - Wikipedia", "snippet": snippet.replace("&quot;", '"').replace("&amp;", "&"),
                    "url": f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
                    "wiki_title": title})
    return out


def parse_wikipedia_summary(payload: str) -> dict | None:
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    text = str(data.get("extract") or "").strip()
    if not text or data.get("type") == "disambiguation":
        return None
    page = ((data.get("content_urls") or {}).get("desktop") or {}).get("page", "")
    short = text if len(text) <= 520 else text[:520].rsplit(" ", 1)[0] + " …"
    return {"kind": "wiki", "text": short,
            "title": str(data.get("title") or ""), "url": page, "source": "wikipedia.org"}


def parse_instant(payload: str) -> dict | None:
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    for key, kind in (("Answer", "answer"), ("AbstractText", "abstract"), ("Definition", "definition")):
        text = str(data.get(key) or "").strip()
        if text and not isinstance(data.get(key), (dict, list)):
            return {"kind": kind, "text": text[:520], "title": str(data.get("Heading") or ""),
                    "url": str(data.get("AbstractURL") or data.get("DefinitionURL") or ""),
                    "source": str(data.get("AbstractSource") or data.get("DefinitionSource") or "DuckDuckGo")}
    return None


# -- engines -----------------------------------------------------------------------------------
def _engine_ddg(query, lang, timeout, **_):
    html = fetch(ENDPOINT, {"q": query, "kl": "xa-ar" if lang == "ar" else "wt-wt"}, timeout)
    if looks_blocked(html) and "result__a" not in html:
        raise Blocked("duckduckgo asked for a CAPTCHA")
    found = parse(html, 20)
    if not found:                                         # blocked pages do not always say so: try the lite page
        lite = fetch(LITE_ENDPOINT, {"q": query}, timeout)
        if looks_blocked(lite) and "result-link" not in lite:
            raise Blocked("duckduckgo lite asked for a CAPTCHA")
        found = parse_lite(lite, 20)
    return found


def _engine_bing(query, lang, timeout, **_):
    params = {"q": query, "setlang": "ar" if lang == "ar" else "en", "count": 15}
    return parse_bing(fetch(f"{BING_ENDPOINT}?{urllib.parse.urlencode(params)}", None, timeout), 15)


def _engine_wikipedia(query, lang, timeout, **_):
    code = "ar" if lang == "ar" else "en"
    params = {"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 4, "utf8": 1}
    return parse_wikipedia(fetch(f"https://{code}.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}",
                                 None, timeout), code)


ENGINES: dict[str, Callable] = {"ddg": _engine_ddg, "bing": _engine_bing, "wikipedia": _engine_wikipedia}


def _wiki_summary(title: str, lang: str, timeout: float) -> dict | None:
    code = "ar" if lang == "ar" else "en"
    url = f"https://{code}.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(title.replace(' ', '_'))}"
    return parse_wikipedia_summary(fetch(url, None, timeout))


def _instant(query: str, timeout: float) -> dict | None:
    params = {"q": query, "format": "json", "no_html": 1, "skip_disambig": 1, "no_redirect": 1}
    return parse_instant(fetch(f"{INSTANT_ENDPOINT}?{urllib.parse.urlencode(params)}", None, timeout))


# -- cache -------------------------------------------------------------------------------------
_cache: dict[tuple, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


class EngineHealth:
    """Learns which engines are failing right now and rests them, so a blocked one stops costing every search.

    Three failures in a row rest an engine for 5 minutes, then 10, up to 30; one success clears it.
    The last engine standing is never rested, so a search always has someone to ask.
    """

    def __init__(self, clock=time.time) -> None:
        self._clock = clock
        self._fails: dict[str, int] = {}
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def record(self, name: str, ok: bool) -> None:
        with self._lock:
            if ok:
                self._fails.pop(name, None)
                self._until.pop(name, None)
                return
            count = self._fails.get(name, 0) + 1
            self._fails[name] = count
            if count >= 3:
                rest = min(1800.0, 300.0 * (2 ** (count - 3)))
                self._until[name] = self._clock() + rest

    def resting(self, name: str) -> bool:
        with self._lock:
            return self._until.get(name, 0.0) > self._clock()

    def usable(self, names) -> tuple:
        picked = tuple(n for n in names if not self.resting(n))
        return picked or tuple(names)

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()
            self._until.clear()


HEALTH = EngineHealth()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cached(key: tuple):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
        _cache.pop(key, None)
    return None


def _store(key: tuple, value: dict) -> None:
    with _cache_lock:
        _cache[key] = (time.time(), value)
        while len(_cache) > CACHE_MAX:
            _cache.pop(next(iter(_cache)))


# -- the public calls --------------------------------------------------------------------------
def search_full(query: str, limit: int = 8, timeout: float = 8.0, engines=None, use_cache: bool = True) -> dict:
    """Everything about one search.

    {"query", "results": [...], "answer": {...} | None, "suggestions": [...], "engines": {name: "ok"|error},
     "took": seconds, "cached": bool, "kinds": {kind: count}}
    Raises SearchError only when *no* engine produced anything and at least one failed (a real outage).
    """
    query = (query or "").strip()
    if not query:
        raise SearchError("مفيش كلمة بحث")
    names = tuple(n for n in (engines or DEFAULT_ENGINES) if n in ENGINES or n == "instant") or DEFAULT_ENGINES
    names = HEALTH.usable(names)
    key = (query.lower(), limit, names)
    if use_cache:
        hit = _cached(key)
        if hit is not None:
            return {**hit, "cached": True}

    started = time.time()
    info = searchsmart.analyze(query)
    lang = info["lang"]
    batches: dict[str, list[dict]] = {}
    status: dict[str, str] = {}
    instant_answer = searchsmart.instant(query)
    remote_answer: dict | None = None
    deadline = started + timeout + 1.0

    pool = ThreadPoolExecutor(max_workers=len(names) + 1, thread_name_prefix="echo-search")
    jobs = {}
    for name in names:
        if name == "instant":
            if instant_answer is None:
                jobs[pool.submit(_instant, query, timeout)] = name
        else:
            jobs[pool.submit(ENGINES[name], query, lang, timeout)] = name
    try:
        for future in as_completed(jobs, timeout=max(0.5, deadline - time.time())):
            name = jobs[future]
            try:
                value = future.result()
            except Exception as error:
                status[name] = f"{type(error).__name__}: {error}"[:90]
                HEALTH.record(name, False)
                continue
            status[name] = "ok"
            HEALTH.record(name, True)
            if name == "instant":
                remote_answer = value
            else:
                batches[name] = value or []
    except Exception:                                   # the overall deadline passed: use what arrived
        for future, name in jobs.items():
            if name not in status:
                status[name] = "timeout"
                HEALTH.record(name, False)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # a slow engine must not hold the answer back

    if not any(batches.values()) and not remote_answer and any(v != "ok" for v in status.values()):
        reason = next((v for v in status.values() if v != "ok"), "")
        raise SearchError(f"مقدرتش أوصل للنتايج ({reason.split(':')[0] or 'offline'})")

    results, info = searchsmart.process(batches, query, limit)

    answer = instant_answer or remote_answer
    if answer is None and batches.get("wikipedia") and info["intent"] in ("definition", "general", "howto") \
            and len(info["terms"]) <= 4:
        top = batches["wikipedia"][0]
        try:
            answer = _wiki_summary(top.get("wiki_title") or top["title"], lang, min(timeout, 5.0))
        except Exception:
            answer = None
    if answer is None:
        answer = searchsmart.synthesize(info, results)
    kinds: dict[str, int] = {}
    for item in results:
        kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1

    response = {"query": query, "results": results, "answer": answer, "suggestions": searchsmart.suggestions(info),
                "engines": status, "took": round(time.time() - started, 2), "cached": False, "kinds": kinds,
                "lang": lang, "intent": info["intent"], "terms": info["terms"]}
    if results or answer:
        _store(key, response)
    return response


def search(query: str, limit: int = 8, timeout: float = 8.0) -> list[dict]:
    """The plain list, for callers that only want links."""
    return search_full(query, limit, timeout)["results"]
