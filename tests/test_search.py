"""Search: turning a Bing page into rows, and opening one."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "echo_search_test", ROOT / "skills" / "search" / "script" / "main.py")
search = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(search)

PAGE = """
<ol id="b_results">
<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?!&amp;&amp;p=abc&amp;u=a1aHR0cHM6Ly9kb2NzLnB5dGhvbi5vcmcvMy9saWJyYXJ5L2FzeW5jaW8uaHRtbA&amp;ntb=1">asyncio — Asynchronous I/O</a></h2>
<div><p>asyncio is a library to write concurrent code using the async/await syntax.</p></div></li>
<li class="b_algo"><h2><a href="https://realpython.com/async-io-python/">Async IO in Python</a></h2>
<div><p>A complete walkthrough of async IO.</p></div></li>
<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?!&amp;&amp;p=x&amp;u=a1bm90LWEtdXJs">broken wrapper</a></h2></li>
</ol>
"""


def test_a_wrapped_link_is_unwrapped():
    href = ("https://www.bing.com/ck/a?!&&p=abc&u="
            "a1aHR0cHM6Ly9kb2NzLnB5dGhvbi5vcmcvMy9saWJyYXJ5L2FzeW5jaW8uaHRtbA&ntb=1")
    assert search.real_url(href) == "https://docs.python.org/3/library/asyncio.html"
    assert search.real_url("https://example.com/x") == "https://example.com/x"


def test_a_page_becomes_rows():
    rows = search.parse(PAGE)
    assert [row["title"] for row in rows] == ["asyncio — Asynchronous I/O", "Async IO in Python"]
    assert rows[0]["url"] == "https://docs.python.org/3/library/asyncio.html"
    assert rows[0]["domain"] == "docs.python.org"
    assert "concurrent code" in rows[0]["snippet"]
    assert rows[1]["domain"] == "realpython.com"


def test_a_click_opens_the_result(monkeypatch):
    opened = []
    monkeypatch.setattr(search.webbrowser, "open", lambda url: opened.append(url))
    skill = search.SearchSkill(None)
    skill.query = "asyncio"
    skill.results = search.parse(PAGE)
    ctx = type("Ctx", (), {"notch": type("N", (), {"flash": ("", 0.0)})()})()
    assert skill.action(ctx, "search.open:1", 0, 0)
    assert opened == ["https://realpython.com/async-io-python/"]
    # An index that is not there does nothing instead of raising.
    assert skill.action(ctx, "search.open:9", 0, 0)
    assert opened == ["https://realpython.com/async-io-python/"]
