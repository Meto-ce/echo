from core import websearch
from core.notify import NotificationCenter
from core.bus import Bus, NOTIFY

HTML = """
<div class="result"><h2><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.python.org%2F&rut=x">Python.org &amp; more</a></h2>
<a class="result__snippet" href="x">The official <b>home</b> of Python.</a></div>
<div class="result"><a class="result__a" href="https://example.com/a">Second</a>
<a class="result__snippet">Another snippet</a></div>
<a class="result__a" href="javascript:alert(1)">bad</a>
"""


def test_parse_unwraps_links_and_drops_unsafe_ones():
    results = websearch.parse(HTML)
    assert [r["url"] for r in results] == ["https://www.python.org/", "https://example.com/a"]
    assert results[0]["title"] == "Python.org & more"
    assert results[0]["snippet"] == "The official home of Python."
    assert results[0]["host"] == "python.org"


def test_notifications_store_dedupe_and_announce(tmp_path):
    bus, seen = Bus(), []
    bus.on(NOTIFY, lambda **p: seen.append(p))
    center = NotificationCenter(bus, tmp_path / "n.json")
    center.post("WhatsApp", "أحمد", "إزيك؟")
    center.post("WhatsApp", "أحمد", "إزيك؟")            # repeat within 3 s
    center.post("Mail", "فاتورة", "")
    assert len(seen) == 2 and center.unread() == 2
    center.mark_read()
    assert center.unread() == 0
    again = NotificationCenter(Bus(), tmp_path / "n.json")
    assert [i["app"] for i in again.recent()] == ["Mail", "WhatsApp"]
    again.dismiss(again.recent()[0]["id"])
    assert len(again.items) == 1
