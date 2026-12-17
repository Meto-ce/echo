"""
Smart processing of web results: pure functions, no network, fully testable.

What raw search engines hand back is a list of links of uneven quality: the same page under three
tracking-parameter spellings, ads, ten results from one site, snippets that start with a date. This
module turns that into something worth showing:

  analyze        what the query is (language, intent, the words that matter)
  clean_url      strips tracking parameters so two spellings of a page become one
  merge          dedupes results from several engines and counts how many agreed on each
  rank           orders them by title/snippet match, engine rank, source trust, consensus, intent fit
  diversify      stops one site from taking the whole first page
  kind_of        video / code / wiki / news / shop / social / web, for the filter chips
  instant        offline answers: arithmetic and unit-free quick facts
  synthesize     a short "best answer" from the top snippets when no engine had a direct answer
  suggestions    follow-up searches
  highlight      splits text into (piece, is_match) so the UI can bold the query words
  History        the last queries, saved to data/search_history.json
"""
from __future__ import annotations

import ast
import json
import math
import operator
import re
import urllib.parse
from pathlib import Path
from typing import Any

from core.lang import detect
from core.textnorm import normalize, stems, tokens

TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|dclid|msclkid|mc_eid|mc_cid|igshid|yclid|_ga|ref|ref_src|ref_url|"
                      r"spm|cvid|form|sp_.*|ved|ei|sa|usg|oq|sxsrf|rut)$", re.I)
AD_HINTS = ("duckduckgo.com/y.js", "bing.com/aclick", "ad_provider=", "ad_domain=", "/aclick?", "googleadservices.com",
            "doubleclick.net")

# a small, honest trust table: sources whose pages usually answer the question
TRUSTED = {
    "wikipedia.org": 0.9, "britannica.com": 0.6, "docs.python.org": 0.9, "developer.mozilla.org": 0.9,
    "learn.microsoft.com": 0.8, "support.microsoft.com": 0.7, "github.com": 0.6, "stackoverflow.com": 0.7,
    "superuser.com": 0.5, "askubuntu.com": 0.5, "arxiv.org": 0.6, "nih.gov": 0.7, "who.int": 0.7,
    "bbc.com": 0.5, "reuters.com": 0.55, "aljazeera.net": 0.5, "aljazeera.com": 0.5, "youtube.com": 0.35,
}
LOW_VALUE = ("pinterest.", "quora.com", "facebook.com", "instagram.com", "tiktok.com", "linkedin.com/pulse",
             "w3schools.", "geeksforgeeks.", "medium.com")                        # useful sometimes, rarely first
KINDS = (
    ("video", ("youtube.com", "youtu.be", "vimeo.com", "dailymotion.com", "twitch.tv")),
    ("code", ("github.com", "gitlab.com", "stackoverflow.com", "stackexchange.com", "docs.python.org",
              "developer.mozilla.org", "learn.microsoft.com", "npmjs.com", "pypi.org", "readthedocs")),
    ("wiki", ("wikipedia.org", "wikimedia.org", "britannica.com", "wikihow.com", "fandom.com")),
    ("news", ("bbc.", "cnn.com", "reuters.com", "aljazeera", "alarabiya", "youm7.com", "almasryalyoum", "shorouknews",
              "nytimes.com", "theguardian.com", "skynews", "france24")),
    ("shop", ("amazon.", "ebay.", "aliexpress.", "noon.com", "jumia.", "souq.", "olx.")),
    ("social", ("facebook.com", "twitter.com", "x.com", "instagram.com", "reddit.com", "tiktok.com", "linkedin.com")),
)
KIND_LABELS = {"all": "الكل", "web": "ويب", "video": "فيديو", "code": "كود", "wiki": "موسوعة", "news": "أخبار",
               "shop": "تسوق", "social": "سوشيال"}

INTENT_WORDS = {
    "howto": ("ازاي", "كيف", "طريقه", "خطوات", "how", "tutorial", "guide", "fix", "حل مشكله"),
    "definition": ("يعني ايه", "ما هو", "ما هي", "تعريف", "معني", "what is", "what are", "meaning", "define", "who is",
                   "مين هو", "مين هي"),
    "news": ("اخبار", "اخر", "الان", "النهارده", "اليوم", "news", "latest", "today", "breaking"),
    "price": ("سعر", "اسعار", "بكام", "price", "cost", "buy", "شراء"),
    "weather": ("طقس", "الجو", "weather", "temperature", "حراره"),
    "code": ("python", "javascript", "error", "exception", "api", "github", "regex", "sql", "c++", "java", "kotlin",
             "بايثون", "كود", "برمجه", "traceback"),
    "video": ("فيديو", "video", "youtube", "يوتيوب", "watch"),
    "compare": (" vs ", "مقابل", "الفرق بين", "difference between", "compare", "افضل", "best"),
}
INTENT_KINDS = {"howto": ("video", "wiki"), "code": ("code",), "news": ("news",), "video": ("video",),
                "definition": ("wiki",), "price": ("shop",)}
STOP = frozenset(normalize(w) for w in (
    "في من علي الي عن مع هو هي ده دي دول ايه اي ما هل لو او و the a an of to in on for and or is are was how what "
    "why when where who which with from at by this that it be do does").split())


# -- the query ---------------------------------------------------------------------------
def analyze(query: str) -> dict[str, Any]:
    flat = f" {normalize(query)} "
    lang = detect(query, "ar")
    words = [w for w in tokens(query) if w not in STOP] or tokens(query)
    intents = [name for name, hints in INTENT_WORDS.items() if any(f" {normalize(h)} " in flat or
               (len(normalize(h)) > 3 and normalize(h) in flat) for h in hints)]
    return {"query": (query or "").strip(), "lang": lang, "terms": words, "intents": intents,
            "intent": intents[0] if intents else "general"}


# -- links -------------------------------------------------------------------------------
def clean_url(url: str) -> str:
    """The same page without tracking parameters or a fragment; anything that is not http(s) becomes ""."""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path or "/",
                                    urllib.parse.urlencode(query), ""))


def host_of(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc.lower().removeprefix("www.").split(":")[0]


def key_of(url: str) -> str:
    """Identity of a page: host + path (no trailing slash) + the query that is left after cleaning."""
    parsed = urllib.parse.urlsplit(clean_url(url))
    return f"{parsed.netloc.removeprefix('www.')}{parsed.path.rstrip('/')}?{parsed.query}".rstrip("?")


def is_ad(result: dict) -> bool:
    url = (result.get("raw_url") or result.get("url") or "").lower()
    return any(hint in url for hint in AD_HINTS) or bool(result.get("ad"))


def kind_of(url: str) -> str:
    host = host_of(url) + urllib.parse.urlsplit(url).path.lower()
    for kind, hints in KINDS:
        if any(h in host for h in hints):
            return kind
    return "web"


# -- text --------------------------------------------------------------------------------
_DATE_PREFIX = re.compile(r"^\s*((?:\d{1,2}\s+\w+\.?\s+\d{4}|\w{3,9}\.?\s+\d{1,2},\s+\d{4}|\d{4}-\d{2}-\d{2}|"
                          r"\d+\s+(?:minutes?|hours?|days?|weeks?|months?|years?)\s+ago|منذ\s+\S+\s+\S+))\s*[-—–·:]\s*", re.I)


def clean_snippet(text: str, limit: int = 300) -> tuple[str, str]:
    """(snippet, date). Collapses whitespace, lifts a leading date out, trims at a word boundary."""
    text = " ".join((text or "").replace("\xa0", " ").split())
    date = ""
    found = _DATE_PREFIX.match(text)
    if found:
        date, text = found.group(1), text[found.end():]
    text = re.sub(r"(?:\s*\.{3}|\s*…)\s*(?:\.{3}|…)+", " …", text)
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:-") + " …"
    return text, date


def highlight(text: str, terms: list[str]) -> list[tuple[str, bool]]:
    """Split `text` into pieces, flagging the ones that are query words (accent- and hamza-insensitive)."""
    wanted = {stem for t in terms if len(t) > 1 for stem in stems(t)}
    if not text or not wanted:
        return [(text, False)] if text else []
    out: list[tuple[str, bool]] = []
    for piece in re.findall(r"[\w؀-ۿ]+|[^\w؀-ۿ]+", text):
        norm = normalize(piece)
        hit = bool(norm) and len(norm) > 1 and any(
            stem in wanted or any(len(w) > 3 and len(stem) > 3 and (stem.startswith(w) or w.startswith(stem))
                                  for w in wanted) for stem in stems(norm))
        if out and out[-1][1] == hit:
            out[-1] = (out[-1][0] + piece, hit)
        else:
            out.append((piece, hit))
    return out


# -- merging and ranking -----------------------------------------------------------------
def merge(batches: dict[str, list[dict]]) -> list[dict]:
    """Combine results from several engines. A page two engines both returned is one result with `hits=2`."""
    merged: dict[str, dict] = {}
    for engine, results in batches.items():
        for rank, item in enumerate(results or []):
            url = clean_url(item.get("url", ""))
            if not url or is_ad(item):
                continue
            key = key_of(url)
            snippet, date = clean_snippet(item.get("snippet", ""))
            entry = merged.get(key)
            if entry is None:
                merged[key] = {"title": " ".join((item.get("title") or "").split()), "url": url, "host": host_of(url),
                               "snippet": snippet, "date": date, "engines": [engine], "ranks": [rank],
                               "kind": kind_of(url)}
            else:
                entry["engines"].append(engine)
                entry["ranks"].append(rank)
                if len(snippet) > len(entry["snippet"]):
                    entry["snippet"] = snippet
                entry["date"] = entry["date"] or date
    for entry in merged.values():
        entry["hits"] = len(set(entry["engines"]))
    return list(merged.values())


def _coverage(text: str, terms: list[str]) -> float:
    if not terms:
        return 0.0
    words = set(tokens(text))
    flat = normalize(text)
    got = sum(1 for t in terms if t in words or (len(t) > 3 and t in flat))
    return got / len(terms)


def score(entry: dict, info: dict) -> float:
    terms = info["terms"]
    title_cov, snip_cov = _coverage(entry["title"], terms), _coverage(entry["snippet"], terms)
    best_rank = min(entry["ranks"]) if entry.get("ranks") else 9
    prior = 1.0 / (1.0 + best_rank * 0.45)                      # position in the engine that liked it most
    host = entry["host"]
    trust = max((v for k, v in TRUSTED.items() if host == k or host.endswith("." + k)), default=0.0)
    if any(low in host + urllib.parse.urlsplit(entry["url"]).path for low in LOW_VALUE):
        trust -= 0.25
    consensus = min(0.3, 0.15 * (entry.get("hits", 1) - 1))
    fit = 0.12 if entry["kind"] in {k for i in info["intents"] for k in INTENT_KINDS.get(i, ())} else 0.0
    lang_ok = 0.06 if (info["lang"] == "ar") == bool(re.search(r"[؀-ۿ]", entry["title"] + entry["snippet"])) else 0.0
    short_penalty = -0.08 if len(entry["snippet"]) < 30 else 0.0
    return (0.40 * title_cov + 0.22 * snip_cov + 0.16 * prior + 0.12 * trust + consensus + fit + lang_ok
            + short_penalty)


def rank(results: list[dict], info: dict) -> list[dict]:
    for entry in results:
        entry["score"] = round(score(entry, info), 4)
    return sorted(results, key=lambda e: -e["score"])


def diversify(results: list[dict], per_host: int = 2) -> list[dict]:
    """Keep the order but let a site have `per_host` places at the top; the extras go after everyone else."""
    seen: dict[str, int] = {}
    head, tail = [], []
    for entry in results:
        seen[entry["host"]] = seen.get(entry["host"], 0) + 1
        (head if seen[entry["host"]] <= per_host else tail).append(entry)
    return head + tail


def process(batches: dict[str, list[dict]], query: str, limit: int = 8) -> tuple[list[dict], dict]:
    info = analyze(query)
    ranked = diversify(rank(merge(batches), info))
    return ranked[:max(1, limit)], info


# -- direct answers ----------------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.USub: operator.neg,
        ast.UAdd: operator.pos}


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 64 or abs(left) > 1e6):
            raise ValueError("too big")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("not arithmetic")


def calculate(query: str) -> str | None:
    """'12*7', '(3+4)^2', '١٢ × ٧'  ->  '84'. Only arithmetic is evaluated, nothing else ever runs."""
    text = (query or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).replace("×", "*").replace("÷", "/")
    text = text.replace("^", "**").replace("،", "").replace(",", "").replace("٫", ".").strip(" =؟?")
    if not re.fullmatch(r"[\d\s+\-*/().%]+", text) or not re.search(r"\d\s*[-+*/%]+\s*\(?\d|\*\*", text):
        return None
    try:
        value = _eval(ast.parse(text, mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, RecursionError):
        return None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        value = round(value, 10)
        return f"{value:.10g}"
    return str(value)


def instant(query: str) -> dict | None:
    """An answer that needs no network, or None."""
    result = calculate(query)
    if result is not None:
        return {"kind": "calc", "text": f"{query.strip(' =؟?')} = {result}", "source": "echo", "url": "", "title": result}
    return None


def synthesize(info: dict, results: list[dict], max_sentences: int = 2) -> dict | None:
    """When no engine offered a direct answer, pick the sentences most results agree on.

    A sentence scores higher when it contains the query words and when other snippets say something
    similar (shared vocabulary): consensus is a decent stand-in for "probably true" on a snippet budget.
    """
    pool = [r for r in results[:6] if len(r.get("snippet", "")) > 50]
    if len(pool) < 2:
        return None
    candidates: list[tuple[float, str, dict]] = []
    for index, entry in enumerate(pool):
        for sentence in re.split(r"(?<=[.!؟?؛])\s+", entry["snippet"]):
            sentence = sentence.strip(" …")
            words = tokens(sentence)
            if len(words) < 6 or len(sentence) > 240:
                continue
            support = sum(1 for other_index, other in enumerate(pool) if other_index != index
                          and len(set(words) & set(tokens(other["snippet"]))) / len(set(words)) > 0.35)
            candidates.append((_coverage(sentence, info["terms"]) * 1.2 + 0.25 * support
                               + 0.15 * (1.0 - index / max(1, len(pool))), sentence, entry))
    if not candidates:
        return None
    candidates.sort(key=lambda c: -c[0])
    best, chosen, used = candidates[0][2], [], []
    for _, sentence, entry in candidates:
        if len(chosen) >= max_sentences:
            break
        if any(len(set(tokens(sentence)) & set(tokens(c))) / max(1, len(set(tokens(sentence)))) > 0.6 for c in chosen):
            continue
        chosen.append(sentence)
        used.append(entry)
    if candidates[0][0] < 0.45:
        return None
    return {"kind": "summary", "text": " ".join(s.rstrip(".") + "." if not s.endswith(("؟", "?", "!")) else s for s in chosen),
            "source": best["host"], "url": best["url"], "title": best["title"]}


# -- follow ups --------------------------------------------------------------------------
def suggestions(info: dict, limit: int = 4) -> list[str]:
    q, ar = info["query"], info["lang"] == "ar"
    if not q:
        return []
    by_intent = {
        "howto": ["{q} فيديو", "{q} خطوة بخطوة", "{q} مشاكل شائعة"] if ar else ["{q} video", "{q} step by step", "{q} common problems"],
        "definition": ["{q} أمثلة", "{q} ويكيبيديا"] if ar else ["{q} examples", "{q} wikipedia"],
        "news": ["{q} آخر التطورات", "{q} تحليل"] if ar else ["{q} latest updates", "{q} analysis"],
        "price": ["{q} مقارنة", "{q} أرخص مكان"] if ar else ["{q} comparison", "{q} cheapest"],
        "code": ["{q} مثال", "{q} github", "{q} stackoverflow"] if ar else ["{q} example", "{q} github", "{q} stackoverflow"],
        "compare": ["{q} مراجعات", "{q} الأفضل"] if ar else ["{q} reviews", "{q} which is better"],
        "general": ["{q} شرح", "{q} مقارنة", "{q} فيديو"] if ar else ["{q} explained", "{q} vs", "{q} video"],
    }
    out: list[str] = []
    for intent in info["intents"] + ["general"]:
        for template in by_intent.get(intent, []):
            text = template.format(q=q)
            if text not in out and text.lower() != q.lower():
                out.append(text)
    return out[:limit]


# -- AI summary (optional) ---------------------------------------------------------------
def ai_prompt(query: str, results: list[dict], lang: str = "ar", count: int = 5) -> str:
    """The prompt for an optional provider summary. Only titles and snippets are sent, never page contents."""
    lines = [f"{i}. {r['title']} ({r['host']}): {r['snippet']}" for i, r in enumerate(results[:count], 1)]
    ask = ("لخّص الإجابة على السؤال التالي في ٣ جمل كحد أقصى بالاعتماد على نتائج البحث فقط، وقل لو النتايج مش كفاية."
           if lang == "ar" else
           "Answer the question below in at most 3 sentences using only these search results; say so if they are not enough.")
    return f"{ask}\n\nQuestion: {query}\n\nResults:\n" + "\n".join(lines)


# -- history -----------------------------------------------------------------------------
class History:
    """The last queries, newest first, kept in a small JSON file."""

    LIMIT = 30

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else None
        self.items: list[str] = []
        if self.path and self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.items = [str(x) for x in data if isinstance(x, str)][: self.LIMIT]
            except (OSError, ValueError):
                self.items = []

    def add(self, query: str) -> None:
        query = " ".join((query or "").split())
        if not query:
            return
        self.items = [query] + [q for q in self.items if q.lower() != query.lower()]
        del self.items[self.LIMIT:]
        self._save()

    def recent(self, count: int = 6) -> list[str]:
        return self.items[:count]

    def clear(self) -> None:
        self.items = []
        self._save()

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
