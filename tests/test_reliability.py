"""Brightness backends, search processing, engine health, self-tuning, notification rules - no Windows, no network."""
import time

from core import notify, searchsmart, selftune, websearch
from core.bus import Bus
from senses import brightness


# -- brightness ------------------------------------------------------------------
class _Backend:
    def __init__(self, value=None, ok=True, boom=False):
        self.value, self.ok, self.boom, self.calls = value, ok, boom, 0

    def get(self):
        self.calls += 1
        if self.boom:
            raise OSError("no")
        return self.value

    def set(self, v):
        if self.boom:
            raise OSError("no")
        if self.ok:
            self.value = v
        return self.ok


def test_wmi_script_is_built_without_format_and_uses_invoke_cimmethod():
    script = brightness.wmi_set_script(42)
    assert "Invoke-CimMethod" in script and "42" in script and "__VALUE__" not in script


def test_brightness_falls_through_remembers_and_pauses_when_unsupported():
    clock = [0.0]
    broken, good = _Backend(boom=True), _Backend(55)
    b = brightness.Brightness([broken, good], clock=lambda: clock[0])
    assert b.get() == 55 and b.supported
    assert b.set(70) == (True, "الإضاءة 70%") and good.value == 70

    none = _Backend(None, ok=False)
    b2 = brightness.Brightness([none], clock=lambda: clock[0])
    assert b2.get() is None and not b2.supported
    n = none.calls
    for _ in range(5):
        assert b2.get() is None
    assert none.calls == n, "an unsupported machine must not be re-probed every poll"
    clock[0] += brightness.RETRY_UNSUPPORTED_S + 1
    b2.get()
    assert none.calls == n + 1
    assert b2.set(10)[0] is False


def test_wmi_backend_parses_last_digit_line():
    wmi = brightness.WmiBackend(lambda script, timeout: "noise\n63\n")
    assert wmi.get() == 63
    assert brightness.WmiBackend(lambda s, t: "OK").set(5)
    assert not brightness.WmiBackend(lambda s, t: "UNSUPPORTED").set(5)


# -- smart search ----------------------------------------------------------------
def test_calculate_is_safe_and_understands_arabic_digits():
    assert searchsmart.calculate("12*7") == "84"
    assert searchsmart.calculate("١٢ × ٧") == "84"
    assert searchsmart.calculate("hello") is None
    assert searchsmart.calculate("2**999999") is None
    assert searchsmart.calculate("__import__('os')") is None


def test_merge_dedupes_ranks_and_drops_ads():
    batches = {
        "ddg": [{"title": "Python docs", "url": "https://docs.python.org/3/?utm_source=x", "snippet": "python tutorial"},
                {"title": "Buy", "url": "https://www.bing.com/aclick?ld=1", "snippet": "ad"}],
        "bing": [{"title": "Python docs", "url": "https://docs.python.org/3/", "snippet": "python tutorial docs"},
                 {"title": "Other", "url": "https://example.com/x", "snippet": "unrelated"}],
    }
    results, info = searchsmart.process(batches, "python tutorial", 8)
    urls = [r["url"] for r in results]
    assert sum("docs.python.org" in u for u in urls) == 1
    assert not any("aclick" in u for u in urls)
    assert "docs.python.org" in urls[0]


def test_history_keeps_recent_unique(tmp_path):
    h = searchsmart.History(tmp_path / "h.json")
    for q in ("a", "b", "a"):
        h.add(q)
    assert h.recent()[0] == "a" and h.recent().count("a") == 1
    assert searchsmart.History(tmp_path / "h.json").recent()[0] == "a"
    h.clear()
    assert h.recent() == []


def test_engine_health_rests_after_three_failures_but_never_all():
    t = [1000.0]
    health = websearch.EngineHealth(clock=lambda: t[0])
    for _ in range(3):
        health.record("bing", False)
    assert health.resting("bing")
    assert health.usable(("ddg", "bing")) == ("ddg",)
    for _ in range(3):
        health.record("ddg", False)
    assert health.usable(("ddg", "bing")) == ("ddg", "bing")     # everyone resting: ask everyone
    t[0] += 301
    assert not health.resting("bing")
    health.record("bing", True)
    assert health.usable(("bing",)) == ("bing",)


def test_search_full_does_not_wait_for_a_stuck_engine(monkeypatch):
    websearch.clear_cache()
    websearch.HEALTH.reset()

    def slow(query, lang, timeout, **_):
        time.sleep(5)
        return []

    def fast(query, lang, timeout, **_):
        return [{"title": "T", "url": "https://example.com/a", "snippet": "hello world"}]
    monkeypatch.setitem(websearch.ENGINES, "bing", slow)
    monkeypatch.setitem(websearch.ENGINES, "ddg", fast)
    started = time.time()
    out = websearch.search_full("hello world", timeout=0.5, engines=("ddg", "bing"), use_cache=False)
    assert time.time() - started < 3
    assert out["results"] and out["engines"]["bing"] == "timeout"
    websearch.HEALTH.reset()


# -- self tuning -----------------------------------------------------------------
def test_usage_counts_persist_and_selftune_applies_then_reverts(tmp_path):
    usage = selftune.Usage(tmp_path / "u.json")
    assert selftune.advise({}, usage) == []                       # too little data to have an opinion
    for _ in range(20):
        usage.hit("section", "media")
    for _ in range(15):
        usage.hit("section", "chat")
    usage.flush()
    again = selftune.Usage(tmp_path / "u.json")
    assert again.count("section", "media") == 20
    settings = {"ui": {"media": {"poll_ms": 2000}, "system": {"poll_ms": 2500}}}
    changes = selftune.apply(settings, again, tmp_path / "t.json")
    paths = {c["path"]: c["new"] for c in changes}
    assert paths == {"ui.media.poll_ms": 1500, "ui.system.poll_ms": 5000}
    assert settings["ui"]["media"]["poll_ms"] == 1500
    assert selftune.apply(settings, again, tmp_path / "t.json") == []     # already tuned: leave it alone
    assert selftune.revert(settings, tmp_path / "t.json") == 2
    assert settings["ui"]["media"]["poll_ms"] == 2000


def test_selftune_never_touches_values_the_person_chose_or_when_off(tmp_path):
    usage = selftune.Usage(tmp_path / "u.json")
    for _ in range(40):
        usage.hit("section", "media")
    chosen = {"ui": {"media": {"poll_ms": 700}, "system": {"poll_ms": 2500}}}
    assert "ui.media.poll_ms" not in {c["path"] for c in selftune.advise(chosen, usage)}
    off = {"selftune": {"auto": False}, "ui": {"media": {"poll_ms": 2000}}}
    assert selftune.apply(off, usage, tmp_path / "t.json") == [] and off["ui"]["media"]["poll_ms"] == 2000


# -- notification rules ----------------------------------------------------------
def test_dnd_schedule_accepts_hh_mm_and_needs_the_switch(tmp_path):
    seen = []
    bus = Bus()
    center = notify.NotificationCenter(bus, tmp_path / "n.json")
    noon = time.mktime((2026, 1, 1, 23, 30, 0, 0, 0, -1))
    center._clock = lambda: noon
    center.configure({"notifications": {"dnd_from": "23:00", "dnd_to": "07:00"}})
    assert not center.quiet_now()                                 # a schedule is off until switched on
    center.configure({"notifications": {"dnd_schedule": True, "dnd_from": "23:00", "dnd_to": "07:00"}})
    assert center.quiet_now()
    center.configure({"notifications": {"muted_apps": ["Spam"], "show_body": False}})
    item = center.post("Spam", "hi", "secret")
    assert center.unread() == 1 and item.get("body", "") == ""
