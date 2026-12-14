"""
Web search with no API key: DuckDuckGo's HTML endpoint, parsed with the standard library.

`parse` is pure (HTML in, results out) so it is tested offline; `search` does the
one HTTPS request, with normal certificate checking.
"""
from __future__ import annotations

import urllib.parse
import urllib.request
from html.parser import HTMLParser

ENDPOINT = "https://html.duckduckgo.com/html/"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) echo/2.0"


class SearchError(Exception):
    pass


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
    """DuckDuckGo wraps links as //duckduckgo.com/l/?uddg=<real url>."""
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


def search(query: str, limit: int = 8, timeout: float = 8.0) -> list[dict]:
    query = (query or "").strip()
    if not query:
        raise SearchError("مفيش كلمة بحث")
    data = urllib.parse.urlencode({"q": query}).encode()
    request = urllib.request.Request(ENDPOINT, data=data, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            html = response.read(1_500_000).decode("utf-8", errors="replace")
    except Exception as error:
        raise SearchError(f"مقدرتش أوصل للإنترنت ({type(error).__name__})") from error
    return parse(html, limit)
