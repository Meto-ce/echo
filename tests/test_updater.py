"""The updater answers, never raises: every failure comes back as a result the notch can say out loud.

No test here touches the network: a fake opener stands in for urllib.
"""
import json
import urllib.error
from pathlib import Path

from core import updater

REPO = "Meto-ce/echo"

RELEASE = {
    "tag_name": "v2.4.0",
    "name": "echo 2.4.0",
    "body": "- the notch checks GitHub by itself\n- faster eyes",
    "published_at": "2026-12-01T10:00:00Z",
    "assets": [
        {"name": "notes.txt", "size": 10, "url": "https://api.github.com/assets/0",
         "browser_download_url": "https://example.invalid/notes.txt"},
        {"name": "setup.exe", "size": 4096, "url": "https://api.github.com/assets/1",
         "browser_download_url": "https://example.invalid/setup.exe"},
    ],
}
RELEASE_BODY = json.dumps(RELEASE).encode()


class FakeResponse:
    """What urlopen returns: a body, read in pieces like a real stream."""

    def __init__(self, body: bytes) -> None:
        self.body, self.position = body, 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = len(self.body) - self.position
        block = self.body[self.position:self.position + size]
        self.position += len(block)
        return block

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_) -> bool:
        return False


class FakeOpener:
    """Stands in for urllib: a canned body, or a canned error. Records every call."""

    def __init__(self, body: bytes = b"", error: Exception | None = None) -> None:
        self.body, self.error, self.calls = body, error, []

    def __call__(self, request, timeout=None):
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.body)


def http_error(code: int, reason: str = "") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://api.github.com/x", code, reason, {}, None)


# -- versions -----------------------------------------------------------------
def test_version_compares_numbers_not_text():
    assert updater.is_newer("2.3.0", "2.10.0")
    assert updater.is_newer("2.3.0", "v2.3.1")
    assert updater.is_newer("2.3", "2.3.0.1")
    assert not updater.is_newer("2.3.0", "2.3.0")
    assert not updater.is_newer("2.10.0", "2.9.9")


def test_junk_versions_never_raise_and_never_win():
    for junk in ("", "latest", "v", "...", "abc", "2.3.0-beta", "???"):
        assert updater.is_newer("2.3.0", junk) is False, junk
    # an install whose VERSION is unreadable is still updatable: 0.0.0 loses to anything real
    assert updater.is_newer(updater.UNKNOWN, "0.0.1")
    assert updater.is_newer("junk", "2.3.0") is True


def test_version_comes_from_the_version_file(tmp_path):
    (tmp_path / "VERSION").write_text("2.3.0\n", encoding="utf-8")
    assert updater.version(tmp_path) == "2.3.0"
    assert updater.version(tmp_path / "nowhere") == updater.UNKNOWN


# -- asking GitHub ------------------------------------------------------------
def test_latest_reads_the_tag_and_picks_the_setup_asset():
    opener = FakeOpener(RELEASE_BODY)
    result = updater.latest(REPO, opener=opener)
    assert result["ok"] and result["version"] == "2.4.0" and result["tag"] == "v2.4.0"
    assert result["notes"].startswith("- the notch")
    assert result["asset"] == {"name": "setup.exe", "size": 4096,
                              "url": "https://example.invalid/setup.exe",
                              "api_url": "https://api.github.com/assets/1"}
    assert len(opener.calls) == 1


def test_no_release_at_all_is_an_answer_not_an_error():
    result = updater.latest(REPO, opener=FakeOpener(error=http_error(404, "Not Found")))
    assert result["ok"] is False and result["reason"] == "no_release"
    assert updater.describe({**result, "current": "2.3.0"}) == "مفيش إصدارات على GitHub لسه."


def test_rate_limit_is_reported_plainly():
    result = updater.latest(REPO, opener=FakeOpener(error=http_error(403, "rate limit exceeded")))
    assert result["ok"] is False and result["reason"] == "rate_limited"
    assert updater.describe({**result, "current": "2.3.0"}) == "GitHub رفض الطلب دلوقتي (عدد الطلبات كتير)."


def test_offline_never_raises():
    result = updater.latest(REPO, opener=FakeOpener(error=urllib.error.URLError("no route to host")))
    assert result["ok"] is False and result["reason"] == "offline"
    assert updater.describe({**result, "current": "2.3.0"}) == "مش قادر أوصل لـ GitHub دلوقتي."


def test_the_token_is_sent_to_github():
    opener = FakeOpener(RELEASE_BODY)
    updater.latest(REPO, "abc123", opener=opener)
    assert opener.calls[0].get_header("Authorization") == "Bearer abc123"


def test_a_reply_that_is_not_json_is_survived():
    result = updater.latest(REPO, opener=FakeOpener(b"<html>go away</html>"))
    assert result["ok"] is False and result["reason"] == "bad_response"


# -- downloading --------------------------------------------------------------
def test_download_streams_then_renames(tmp_path):
    seen = []
    result = updater.download("https://example.invalid/setup.exe", tmp_path / "setup.exe", expected_size=5,
                              on_progress=lambda done, total: seen.append((done, total)),
                              opener=FakeOpener(b"hello"), chunk=2)
    assert result["ok"] and result["size"] == 5
    assert (tmp_path / "setup.exe").read_bytes() == b"hello"
    assert not list(tmp_path.glob("*.part"))
    assert seen[-1] == (5, 5)


def test_a_short_download_leaves_nothing_behind(tmp_path):
    result = updater.download("https://example.invalid/setup.exe", tmp_path / "setup.exe",
                              expected_size=99, opener=FakeOpener(b"hello"))
    assert result["ok"] is False and result["reason"] == "size_mismatch"
    assert list(tmp_path.iterdir()) == []


# -- the cache ----------------------------------------------------------------
def test_the_check_is_cached_for_six_hours(tmp_path):
    (tmp_path / "VERSION").write_text("2.3.0\n", encoding="utf-8")
    settings = {"updates": {"enabled": True, "repo": REPO, "channel": "stable"}}
    opener = FakeOpener(RELEASE_BODY)
    start = 1_000_000.0

    first = updater.check(tmp_path, settings, opener=opener, now=start)
    assert first["ok"] and first["newer"] and first["cached"] is False
    assert len(opener.calls) == 1

    again = updater.check(tmp_path, settings, opener=opener, now=start + 5 * 60 * 60)
    assert again["cached"] is True and again["newer"] and again["latest"] == "2.4.0"
    assert len(opener.calls) == 1                     # GitHub was not asked twice

    later = updater.check(tmp_path, settings, opener=opener, now=start + updater.CACHE_TTL + 1)
    assert later["cached"] is False and len(opener.calls) == 2

    forced = updater.check(tmp_path, settings, force=True, opener=opener, now=start + updater.CACHE_TTL + 2)
    assert forced["cached"] is False and len(opener.calls) == 3


def test_a_switched_off_updater_asks_nobody(tmp_path):
    opener = FakeOpener(RELEASE_BODY)
    state = updater.check(tmp_path, {"updates": {"enabled": False, "repo": REPO}}, opener=opener)
    assert state["ok"] is False and state["reason"] == "disabled" and opener.calls == []


def test_the_token_comes_from_data_keys(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "keys.json").write_text('{"github": "abc123"}', encoding="utf-8")
    assert updater._token(tmp_path) == "abc123"
    assert updater._token(tmp_path / "nowhere") is None


# -- installing ---------------------------------------------------------------
def test_apply_takes_the_api_link_and_the_token_for_a_private_repository(tmp_path, monkeypatch):
    monkeypatch.setattr(updater.sys, "platform", "linux")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "keys.json").write_text('{"github": "abc123"}', encoding="utf-8")
    seen = {}

    def fake_download(url, dest, expected_size=None, on_progress=None, opener=None, headers=None):
        seen.update(url=url, headers=headers or {}, size=expected_size)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"MZ")
        return {"ok": True, "reason": "", "message": "", "path": str(dest), "size": 2}

    monkeypatch.setattr(updater, "download", fake_download)
    state = {"ok": True, "newer": True, "latest": "2.4.0",
             "asset": {"name": "setup.exe", "size": 2, "url": "https://example.invalid/setup.exe",
                       "api_url": "https://api.github.com/assets/1"}}
    result = updater.apply(state, tmp_path)
    assert seen["url"] == "https://api.github.com/assets/1"
    assert seen["headers"]["Authorization"] == "Bearer abc123"
    assert seen["size"] == 2
    assert result["reason"] == "unsupported"          # downloaded, then refused to install off Windows

def test_install_refuses_outside_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(updater.sys, "platform", "linux")
    setup = tmp_path / "setup.exe"
    setup.write_bytes(b"MZ")
    called = []
    result = updater.install(setup, tmp_path, runner=lambda *a, **k: called.append(a))
    assert result["ok"] is False and result["reason"] == "unsupported"
    assert "windows" in result["message"].lower()
    assert called == []                               # nothing was run, nothing was touched
