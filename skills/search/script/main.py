"""Search: the web, from the notch.

Bing's HTML endpoint needs no key and no account, which is the whole point: a
search box that works the moment the app is installed. The page is parsed into
title, address, domain and snippet; the tab draws them and a click opens the
real page in the browser you already use.
"""
from __future__ import annotations

import base64
import html as html_module
import re
import threading
import urllib.parse
import urllib.request
import webbrowser

try:
    from echo.canvas import fade, icon as draw_icon
except Exception:                      # pragma: no cover - only outside echo
    fade = None
    draw_icon = None

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
ENDPOINT = "https://www.bing.com/search?q={query}&setlang={lang}"
BLOCK = re.compile(r'<li class="b_algo"', re.I)
HEAD = re.compile(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
SNIPPET = re.compile(r"<p[^>]*>(.*?)</p>", re.S)
TAGS = re.compile(r"<[^>]+>")


def clean(text: str) -> str:
    return " ".join(html_module.unescape(TAGS.sub("", str(text or ""))).split())


def real_url(href: str) -> str:
    """Bing wraps every result in /ck/a; the address sits in the u= parameter."""
    href = html_module.unescape(str(href or ""))
    if "bing.com/ck/a" not in href:
        return href
    try:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
        value = (query.get("u") or [""])[0]
        if value.startswith("a1"):
            value = value[2:]
        value += "=" * (-len(value) % 4)
        decoded = base64.urlsafe_b64decode(value).decode("utf-8", "replace")
        # A wrapper that does not carry an address is a dead result, not a link
        # to Bing's own redirector.
        return decoded if decoded.startswith("http") else ""
    except Exception:                  # noqa: BLE001 - a wrapped link is not fatal
        return ""


def parse(body: str, limit: int = 6) -> list:
    """The results on a Bing page, in the order Bing put them."""
    results = []
    for block in BLOCK.split(body)[1:]:
        head = HEAD.search(block)
        if not head:
            continue
        url = real_url(head.group(1))
        if not url.startswith("http"):
            continue
        snippet = SNIPPET.search(block)
        results.append({
            "title": clean(head.group(2))[:120] or url,
            "url": url,
            "domain": urllib.parse.urlsplit(url).netloc.replace("www.", ""),
            "snippet": clean(snippet.group(1))[:220] if snippet else "",
        })
        if len(results) >= limit:
            break
    return results


def fetch(query: str, language: str = "en") -> list:
    url = ENDPOINT.format(query=urllib.parse.quote_plus(str(query or "")),
                          lang=language or "en")
    request = urllib.request.Request(url, headers={"User-Agent": UA,
                                                   "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(request, timeout=20) as answer:
        body = answer.read().decode("utf-8", "replace")
    return parse(body)


def create(ctx):
    return SearchSkill(ctx)


class SearchSkill:
    def __init__(self, ctx) -> None:
        self.query = ""
        self.results = []
        self.status = "Type /search in the chat, then what you want to find"
        self.busy = False
        self._lock = threading.Lock()

    # -- searching ---------------------------------------------------------
    def start(self, ctx, query: str) -> None:
        query = str(query or "").strip()
        if not query:
            return
        with self._lock:
            self.query = query
            self.status = "Searching"
            self.busy = True
        threading.Thread(target=self._work, args=(ctx, query), name="echo-search",
                         daemon=True).start()

    def _work(self, ctx, query: str) -> None:
        try:
            found, error = fetch(query), ""
        except Exception as exc:       # noqa: BLE001 - no network is not a crash
            found, error = [], f"Search failed: {type(exc).__name__}"
        with self._lock:
            self.results = found
            self.busy = False
            self.status = error or (f"{len(found)} results" if found else "Nothing found")
            status = self.status
        if ctx is not None:
            ctx.notch.flash = (status, 1.6)

    def state(self, ctx) -> dict:
        with self._lock:
            return {"query": self.query, "status": self.status,
                    "results": list(self.results), "busy": self.busy}

    # -- clicks ------------------------------------------------------------
    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("search.")
        if ident.startswith("open:"):
            try:
                index = int(ident.split(":", 1)[1])
            except (IndexError, ValueError):
                return False
            with self._lock:
                url = self.results[index]["url"] if 0 <= index < len(self.results) else ""
            if url:
                try:
                    webbrowser.open(url)
                    ctx.notch.flash = ("Opened in your browser", 1.4)
                except Exception:      # noqa: BLE001
                    ctx.notch.flash = ("Could not open it", 1.6)
            return True
        if ident == "again":
            self.start(ctx, self.query)
            return True
        if ident == "clear":
            with self._lock:
                self.query = ""
                self.results = []
                self.status = "Type /search in the chat, then what you want to find"
            return True
        return False

    # -- drawing -----------------------------------------------------------
    def draw(self, ctx, canvas, box) -> bool:
        if fade is None:
            return False
        theme = ctx.theme
        text, muted = theme.color("text"), theme.color("muted")
        accent, card = theme.color("accent"), theme.color("card")
        x, y, w, h = box.x, box.y, box.w, box.h
        data = self.state(ctx)
        hover = getattr(ctx.notch, "hover", "")
        canvas.text("Search", x, y, 120, 20, 14, text, "left", True)
        canvas.text(data["query"] or "nothing yet", x + 66, y + 3, w - 230, 18, 9.5, muted)
        for offset, width, label, ident in ((w - 146, 64, "Again", "search.again"),
                                            (w - 76, 64, "Clear", "search.clear")):
            hot = hover == ident
            canvas.rrect(x + offset, y - 2, width, 24, 8,
                         fade(accent if hot else theme.color("card_alt"), 0.95))
            canvas.text(label, x + offset, y - 2, width, 24, 8.5,
                        fade(theme.color("bg") if hot else text), "center")
            canvas.hit(ident, x + offset, y - 2, width, 24)
        canvas.text(data["status"], x, y + 22, w, 14, 9, muted)

        row = y + 40
        results = data["results"]
        if not results:
            canvas.rrect(x, row, w, 84, 12, fade(card, 0.7))
            if draw_icon is not None:
                draw_icon(canvas, "search", x + w / 2, row + 30, 24, fade(muted, 0.9))
            canvas.text("Looking..." if data["busy"] else "Type /search then what you want",
                        x, row + 54, w, 18, 10, muted, "center")
            return True
        # The panel is a fixed height: three rows fit, a fourth would be cut off.
        for index, item in enumerate(results[:3]):
            hot = hover == f"search.open:{index}"
            canvas.rrect(x, row, w, 54, 10, fade(card, 0.95 if hot else 0.7))
            canvas.text(item["title"], x + 12, row + 5, w - 56, 18, 10.5, text, "left", True)
            canvas.text(item["domain"], x + 12, row + 22, w - 56, 13, 8.5, accent)
            if item["snippet"]:
                canvas.text(item["snippet"], x + 12, row + 35, w - 56, 14, 8.5, muted)
            if draw_icon is not None:
                draw_icon(canvas, "network", x + w - 24, row + 27, 12, fade(muted, 0.85))
            canvas.hit(f"search.open:{index}", x, row, w, 54)
            row += 56
        return True
