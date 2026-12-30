"""Commands typed into the notch chat: what parses, what is held, what runs.

The point of these tests is the safety shape as much as the features: a line
only counts when it was typed into the chat box, and a command that changes the
machine only runs after he types the confirm word.
"""
import shutil
import sys
import time
from types import SimpleNamespace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo import commands                     # noqa: E402
from echo.notch import Notch                  # noqa: E402

FIELD = "input:instinct.say"


@pytest.fixture
def notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9")
    return Notch(root, data_dir=tmp_path / "data", auto_install=False)


@pytest.fixture
def router(notch):
    return notch.commands


def typed(notch, text: str) -> None:
    """Type a line into the Instinct box and press Enter, the way the host does."""
    notch.begin_typing(FIELD)
    for character in text:
        notch.key(ch=ord(character))
    notch.key(code="enter")


def offers(notch, text: str, source: str = "typed") -> bool:
    return notch.commands.offer(FIELD, text, source)


def sample(command):
    """A line that is that command, for tests that only need one."""
    if command.phrases:
        return command.phrases[0]
    return command.usage


# -- parsing ---------------------------------------------------------------
def test_every_command_can_be_said():
    for command in commands.CATALOGUE:
        assert command.phrases or command.pattern is not None, command.ident
        for phrase in command.phrases:
            found = commands.parse(phrase)
            assert found is not None and found[0] is command, (command.ident, phrase)
    for command in commands.CATALOGUE:
        if command.pattern is not None and not command.raw:
            assert commands.parse(command.usage) is not None, command.usage


def test_ids_are_unique_and_tiers_are_known():
    seen = set()
    for command in commands.CATALOGUE:
        assert command.ident not in seen, command.ident
        seen.add(command.ident)
        assert command.tier in commands.TIERS
        assert command.summary and command.usage


def test_no_two_commands_claim_the_same_phrase():
    owner = {}
    for command in commands.CATALOGUE:
        for phrase in command.phrases:
            assert phrase not in owner, (phrase, owner.get(phrase), command.ident)
            owner[phrase] = command.ident


def test_only_the_dangerous_commands_ask():
    """Locking, sleeping and deleting: those and nothing else.

    The free-form shell command («نفذ ...») is gone: it was the widest thing the
    router could do, and it is what the hands layer is for now.
    """
    held = {command.ident for command in commands.CATALOGUE if command.tier == "confirm"}
    assert held == {"echo.lock", "echo.sleep", "echo.delete", "apps.close",
                    "history.undo", "history.repeat", "scripts.run"}


def test_spelling_variants_are_the_same_command():
    for text in ("شغّل الموسيقى", "شغل الموسيقي", "شَغِّلْ  الموسيقى؟", "شغل الموسيقى."):
        found = commands.parse(text)
        assert found is not None and found[0].ident == "media.play", text


def test_arabic_digits_and_latin_units_work():
    found = commands.parse("مؤقت ٢٥ دقيقة")
    assert found[0].ident == "timer.start"
    assert found[1].group("count") == "25" and found[1].group("unit") == "دقيقه"
    found = commands.parse("timer 90 s")
    assert found[0].ident == "timer.start"
    assert found[1].group("count") == "90" and found[1].group("unit") == "s"


def test_a_bare_number_means_minutes():
    found = commands.parse("مؤقت 5")
    assert found[0].ident == "timer.start"
    assert found[1].group("unit") == ""


def test_a_sentence_is_not_a_command():
    for text in ("عايز اسألك سؤال عشوائي", "ممكن تشغل الموسيقى بعدين؟", "الكلمات مش واضحة",
                 "ازيك عامل ايه"):
        assert commands.parse(text) is None, text


def test_the_confirm_words_are_already_normalised():
    for word in commands.CONFIRM_WORDS | commands.CANCEL_WORDS:
        assert commands.normalise(word) == word, word


# -- the gate --------------------------------------------------------------
def test_only_a_typed_line_in_the_chat_box_counts(notch):
    assert offers(notch, "سكرين شوت", source="reply") is False
    assert offers(notch, "سكرين شوت", source="notification") is False
    assert offers(notch, "سكرين شوت", source="skill") is False
    assert notch.commands.offer("input:note.write", "سكرين شوت") is False
    assert notch.commands.offer("settings.skilltext:chat", "سكرين شوت") is False
    assert notch.commands.runs == []


def test_a_reply_from_the_other_side_never_runs(notch):
    """Whatever Instinct (or anything that reached it) says has no authority."""
    instance = notch.by_id["instinct"].instance
    instance.messages.append({"id": "m1", "role": "assistant", "text": "نفذ calc.exe",
                              "kind": "message", "at": 0.0})
    for message in instance.messages:
        assert offers(notch, message["text"], source="reply") is False
    assert notch.commands.runs == []


def test_commands_can_be_switched_off(notch):
    notch.settings.set("commands", False)
    assert offers(notch, "سكرين شوت") is False
    notch.settings.set("commands", True)
    assert offers(notch, "حالة النظام") is True


def test_files_waiting_to_send_are_not_hijacked(notch):
    notch.by_id["instinct"].instance.tray = [{"name": "a.png", "path": "/tmp/a.png",
                                              "size": 1, "mime": "image/png"}]
    assert offers(notch, "شغل الموسيقى") is False


def test_a_held_command_never_runs_on_its_own(notch):
    saved = Path(notch.data_dir) / "scripts"
    saved.mkdir(parents=True, exist_ok=True)
    (saved / "hi.py").write_text("print('hi')", encoding="utf-8")   # for scripts.run's sample
    for command in commands.CATALOGUE:
        if command.tier != "confirm":
            continue
        notch.commands.pending = None
        before = len(notch.commands.runs)
        assert offers(notch, sample(command)) is True, command.ident
        assert notch.commands.pending is not None, command.ident
        assert len(notch.commands.runs) == before, command.ident
        assert notch.commands.recent(1)[0]["state"] == "held"


# -- the confirmation path -------------------------------------------------
def test_confirm_word_runs_it_once(notch):
    assert offers(notch, "اقفل الشاشة") is True
    assert notch.commands.pending is not None
    assert offers(notch, "تأكيد") is True
    assert notch.commands.pending is None
    ran = notch.commands.runs
    assert [run["id"] for run in ran] == ["echo.lock"]
    assert ran[0]["confirmed"] is True
    assert offers(notch, "تأكيد") is False          # nothing left to confirm
    assert len(notch.commands.runs) == 1


def test_cancel_word_drops_it(notch):
    assert offers(notch, "سكون") is True
    assert offers(notch, "إلغاء") is True
    assert notch.commands.pending is None
    assert notch.commands.runs == []
    assert notch.commands.recent(1)[0]["state"] == "cancelled"


def test_another_message_drops_the_hold(notch):
    assert offers(notch, "سكون") is True
    assert offers(notch, "ازيك") is False            # not a command: it is a message
    assert notch.commands.pending is None
    assert notch.commands.runs == []


def test_a_hold_expires(notch):
    assert offers(notch, "سكون") is True
    notch.commands.pending["until"] = 0.0
    notch.commands.step(1 / 60)
    assert notch.commands.pending is None
    assert notch.commands.runs == []
    assert "انتهى وقت التأكيد" in notch.commands.posted[-1]
    assert notch.commands.recent(1)[0]["state"] == "expired"


def test_delete_runs_only_after_confirmation(notch, tmp_path):
    doomed = tmp_path / "doomed.txt"
    doomed.write_text("x", encoding="utf-8")
    assert offers(notch, f"امسح ملف {doomed}") is True
    assert doomed.exists()                            # held, not deleted
    assert offers(notch, "تأكيد") is True
    assert not doomed.exists()


def test_delete_refuses_a_relative_path(notch):
    assert offers(notch, "امسح ملف notes.txt") is True
    assert offers(notch, "تأكيد") is True
    assert notch.commands.runs[-1]["ok"] is False
    assert "المسار لازم يكون كامل" in notch.commands.runs[-1]["line"]


def test_a_shell_command_is_not_a_chat_command(notch):
    """«نفذ ...» used to run anything. It is a sentence now, and the hands
    layer is what runs things on this machine."""
    assert offers(notch, "نفذ echo hello") is False
    assert offers(notch, "run echo hello") is False
    assert notch.commands.runs == []


# -- what the commands do --------------------------------------------------
def test_open_switches_tab(notch):
    assert offers(notch, "افتح الميديا") is True
    assert notch.active == "media"


def test_opening_something_that_is_not_a_skill_is_a_message(notch):
    """«افتح الكلام ده» is a sentence; it is not answered with a warning."""
    assert offers(notch, "افتح حاجة مش موجودة") is False
    assert offers(notch, "افتح الكلام ده على الشاشة") is False
    assert notch.commands.runs == []


def test_timer_is_set_from_the_chat(notch):
    timer = notch.by_id["timer"].instance
    assert offers(notch, "مؤقت 5 دقايق") is True
    assert timer.deadline and round(timer.left) == 300
    assert offers(notch, "مؤقت 30 ثانية") is True
    assert round(timer.left) == 30
    assert offers(notch, "وقف المؤقت") is True
    assert not timer.deadline


def test_a_note_is_written_and_read_back(notch):
    assert offers(notch, "اكتب نوتة اشتري لبن وبقول") is True
    assert notch.commands.runs[-1]["ok"] is True
    assert offers(notch, "النوتس") is True
    assert "اشتري لبن" in notch.commands.runs[-1]["line"]


def test_state_reports_what_it_can(notch):
    assert offers(notch, "حالة النظام") is True
    assert offers(notch, "حالة الميديا") is True
    assert notch.commands.runs[-1]["ok"] is True


# -- a song by name --------------------------------------------------------
SONG = {"video_id": "xS_E7WzPjvE", "url": "https://music.youtube.com/watch?v=xS_E7WzPjvE",
        "title": "Love Me", "artist": "JMSN"}


@pytest.fixture
def browser(monkeypatch):
    """Where the song command opened, without opening anything."""
    opened = []
    monkeypatch.setattr(commands.music, "open_url", lambda url: opened.append(url) or True)
    return opened


def settled(router, count=1, seconds=3.0):
    """Wait for a threaded command to finish, the way the notch would."""
    end = time.time() + seconds
    while time.time() < end and len(router.runs) < count:
        time.sleep(0.01)


def test_a_song_name_plays_the_resolved_track(notch, browser, monkeypatch):
    asked = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: asked.append(name) or dict(SONG))
    assert offers(notch, "شغل love me") is True
    settled(notch.commands)
    assert asked == ["love me"]
    assert browser == ["https://music.youtube.com/watch?v=xS_E7WzPjvE"]
    assert notch.commands.runs[-1]["ok"] is True
    assert "Love Me" in notch.commands.runs[-1]["line"]
    assert "JMSN" in notch.commands.runs[-1]["line"]
    assert "بدور على" in notch.commands.posted[-2]        # it says what it is doing


def test_a_song_nothing_matches_opens_the_search(notch, browser, monkeypatch):
    monkeypatch.setattr(commands.music, "resolve", lambda name, timeout=None: None)
    assert offers(notch, "شغل zzzqqqxxx") is True
    settled(notch.commands)
    assert browser == [commands.music.search_url("zzzqqqxxx")]
    assert "ملقيتش" in notch.commands.runs[-1]["line"]


def test_an_empty_song_name_is_a_message(notch, browser, monkeypatch):
    called = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: called.append(name))
    assert offers(notch, "شغل ؟") is False                # not a command at all
    assert called == [] and browser == []


def test_an_arabic_song_name_is_found_and_named(notch, browser, monkeypatch):
    track = {"video_id": "rBrKwpBiBY8", "url": "https://music.youtube.com/watch?v=rBrKwpBiBY8",
             "title": "BAHIBEK / بحبك", "artist": "Haifa Wehbe, Saint Levant"}
    asked = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: asked.append(name) or dict(track))
    assert offers(notch, "شغّل بحبك") is True
    settled(notch.commands)
    assert asked == ["بحبك"]
    assert browser == [track["url"]]
    assert "بحبك" in notch.commands.runs[-1]["line"]


def test_the_song_command_does_not_block_the_thread(notch, browser, monkeypatch):
    def slow(name, timeout=None):
        time.sleep(0.4)
        return dict(SONG)

    monkeypatch.setattr(commands.music, "resolve", slow)
    started = time.time()
    assert offers(notch, "شغل love me") is True
    assert time.time() - started < 0.2                     # the notch kept drawing
    assert notch.commands.runs == []
    settled(notch.commands, seconds=3.0)
    assert browser == [SONG["url"]]


def test_the_song_command_is_an_ordinary_control_command():
    found = [c for c in commands.CATALOGUE if c.ident == "media.song"]
    assert len(found) == 1
    assert found[0].tier == "control" and found[0].threaded is True


def test_a_bad_video_id_is_never_opened(notch, browser, monkeypatch):
    monkeypatch.setattr(commands.music, "_search", lambda name, **kwargs: [
        {"videoId": "short", "title": "love me", "artists": [{"name": "x"}]}])
    assert commands.music.resolve("love me") is None


def test_a_nonsense_hit_is_not_taken_as_the_song():
    """YouTube Music answers anything with twenty fuzzy matches."""
    christmas = {"title": "All I Want for Christmas Is You",
                 "artists": [{"name": "Mariah Carey"}]}
    assert commands.music.relevant("zzzqqqxxx nonexistent", christmas) is False
    assert commands.music.relevant("love me", {"title": "Love Me",
                                               "artists": [{"name": "JMSN"}]}) is True
    assert commands.music.relevant("بحبك", {"title": "BAHIBEK / بحبك",
                                            "artists": [{"name": "Haifa Wehbe"}]}) is True


def test_a_query_of_nothing_but_filler_is_not_a_song():
    assert commands.music.tokens("the track song") == []
    assert commands.music.relevant("the track song", {"title": "Track 5",
                                                      "artists": [{"name": "x"}]}) is False


def test_the_word_song_in_front_is_not_part_of_the_name(notch, browser, monkeypatch):
    asked = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: asked.append(name) or dict(SONG))
    assert offers(notch, "شغل أغنية love me") is True
    settled(notch.commands)
    assert asked == ["love me"]


def test_a_missing_library_is_installed_then_the_song_plays(notch, browser, monkeypatch):
    state = {"have": False}
    monkeypatch.setattr(commands.music, "available", lambda: state["have"])
    monkeypatch.setattr(commands.music, "resolve", lambda name, timeout=None: dict(SONG))

    def install(data_dir=None, timeout=None, wait=None):
        state["have"] = True
        return True, ""

    monkeypatch.setattr(commands.music, "install", install)
    assert offers(notch, "شغل love me") is True
    settled(notch.commands)
    assert "بجهّز يوتيوب ميوزيك" in notch.commands.posted[0]
    assert browser == [SONG["url"]]
    assert notch.commands.runs[-1]["route"] == "installed"
    assert notch.commands.recent(1)[0]["route"] == "installed"


def test_a_present_library_is_not_installed_again(notch, browser, monkeypatch):
    called = []
    monkeypatch.setattr(commands.music, "available", lambda: True)
    monkeypatch.setattr(commands.music, "install",
                        lambda *a, **k: called.append(1) or (True, ""))
    monkeypatch.setattr(commands.music, "resolve", lambda name, timeout=None: dict(SONG))
    assert offers(notch, "شغل love me") is True
    settled(notch.commands)
    assert called == []
    assert notch.commands.runs[-1]["route"] == "resolved"


def test_a_failed_install_opens_the_search_and_says_why(notch, browser, monkeypatch):
    monkeypatch.setattr(commands.music, "available", lambda: False)
    monkeypatch.setattr(commands.music, "install",
                        lambda data_dir=None, timeout=None, wait=None: (False, "pip"))
    assert offers(notch, "شغل love me") is True
    settled(notch.commands)
    assert browser == [commands.music.search_url("love me")]
    line = notch.commands.runs[-1]["line"]
    assert "مقدرتش أسطّب" in line and "Traceback" not in line
    assert notch.commands.runs[-1]["route"] == "install-failed"
    assert notch.commands.recent(1)[0]["route"] == "install-failed"


def test_a_second_install_does_not_wait_on_the_first(monkeypatch):
    monkeypatch.setattr(commands.music, "available", lambda: False)
    assert commands.music._install_lock.acquire(timeout=0)
    try:
        started = time.time()
        assert commands.music.install(None, wait=0.1) == (False, "busy")
        assert time.time() - started < 1.0
    finally:
        commands.music._install_lock.release()


def test_a_built_echo_without_a_python_says_so(monkeypatch):
    monkeypatch.setattr(commands.music, "available", lambda: False)
    monkeypatch.setattr(commands.music.sys, "frozen", True, raising=False)
    monkeypatch.setattr(commands.music.shutil, "which", lambda name: None)
    monkeypatch.setattr(commands.music.subprocess, "run",
                        lambda *a, **k: pytest.fail("nothing to run pip with"))
    assert commands.music.install(None) == (False, "frozen")


def test_a_built_echo_installs_beside_its_data(tmp_path, monkeypatch):
    """A frozen echo cannot pip into itself, so the library lands in its data folder."""
    state = {"have": False}
    monkeypatch.setattr(commands.music, "available", lambda: state["have"])
    monkeypatch.setattr(commands.music.sys, "frozen", True, raising=False)
    monkeypatch.setattr(commands.music.shutil, "which",
                        lambda name: "/usr/bin/py" if name == "py" else None)
    seen = []

    def fake_run(command, **kwargs):
        seen.append(list(command))
        target = Path(command[command.index("--target") + 1])
        target.mkdir(parents=True, exist_ok=True)
        (target / "ytmusicapi.py").write_text("__version__ = 'fake'\n", encoding="utf-8")
        state["have"] = True
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(commands.music.subprocess, "run", fake_run)
    try:
        assert commands.music.install(tmp_path) == (True, "")
        assert "--target" in seen[0]
        assert str(tmp_path / "pylibs") in sys.path
    finally:
        if str(tmp_path / "pylibs") in sys.path:
            sys.path.remove(str(tmp_path / "pylibs"))


def test_a_failed_install_is_not_retried_on_every_command(tmp_path, monkeypatch):
    marker = tmp_path / commands.music.MARKER
    marker.write_text("failed\nboom\n", encoding="utf-8")
    monkeypatch.setattr(commands.music, "available", lambda: False)
    monkeypatch.setattr(commands.music.subprocess, "run",
                        lambda *a, **k: pytest.fail("pip ran again too soon"))
    assert commands.music.install(tmp_path) == (False, "recent")


def test_the_search_url_carries_the_name():
    assert commands.music.search_url("love me") == "https://music.youtube.com/search?q=love%20me"
    assert "%D8%A8%D8%AD%D8%A8%D9%83" in commands.music.search_url("بحبك")


# -- which song of that name ----------------------------------------------
MINOR = {"videoId": "minorTRACK1", "title": "Love Me",
         "artists": [{"name": "Moon Rocket"}, {"name": "Barbie Mak"}]}
POPULAR = {"videoId": "xS_E7WzPjvE", "title": "Love Me", "artists": [{"name": "JMSN"}]}


def stub_search(monkeypatch, songs, wide=None, calls=None):
    """A stubbed YouTube Music: the songs filter, and the wider search with plays."""
    def fake(name, filter="songs", limit=10):
        if calls is not None:
            calls.append(filter)
        return list(wide or []) if filter is None else list(songs)

    monkeypatch.setattr(commands.music, "_search", fake)


def with_plays(item, views):
    return dict(item, views=views)


def test_the_popular_track_wins_over_the_first_result(monkeypatch):
    """His machine resolved «love me» to a minor track with the same name."""
    stub_search(monkeypatch, [MINOR, POPULAR],
                wide=[with_plays(MINOR, "12K views"), with_plays(POPULAR, "1.2B views")])
    track = commands.music.resolve("love me")
    assert track["video_id"] == POPULAR["videoId"]
    assert track["artist"] == "JMSN"


def test_a_play_count_in_the_song_list_needs_no_wider_search(monkeypatch):
    calls = []
    stub_search(monkeypatch, [with_plays(MINOR, "12K views"), with_plays(POPULAR, "1.2B views")],
                calls=calls)
    assert commands.music.resolve("love me")["video_id"] == POPULAR["videoId"]
    assert calls == ["songs"]


def test_one_hit_is_not_ranked_against_anything(monkeypatch):
    calls = []
    stub_search(monkeypatch, [MINOR], calls=calls)
    assert commands.music.resolve("love me")["video_id"] == MINOR["videoId"]
    assert calls == ["songs"]


def test_naming_the_artist_overrides_the_play_count(monkeypatch):
    stub_search(monkeypatch, [MINOR, POPULAR],
                wide=[with_plays(MINOR, "12K views"), with_plays(POPULAR, "1.2B views")])
    assert commands.music.resolve("love me moon rocket")["video_id"] == MINOR["videoId"]


def test_naming_the_artist_picks_that_artist(monkeypatch):
    stub_search(monkeypatch, [MINOR, POPULAR], calls=[])
    assert commands.music.resolve("love me jmsn")["video_id"] == POPULAR["videoId"]


def test_a_title_that_says_exactly_what_he_typed_wins_a_close_call(monkeypatch):
    near = {"videoId": "loveMeNow01", "title": "Love Me Now", "artists": [{"name": "Zed"}],
            "views": "9M views"}
    stub_search(monkeypatch, [near, with_plays(POPULAR, "8M views")], calls=[])
    assert commands.music.resolve("love me")["video_id"] == POPULAR["videoId"]


def test_the_word_guard_is_still_the_floor(monkeypatch):
    """Plays never buy a hit past the guard, however many it has."""
    noise = {"videoId": "allIWantX01", "title": "All I Want for Christmas Is You",
             "artists": [{"name": "Mariah Carey"}], "views": "5B views"}
    stub_search(monkeypatch, [noise, with_plays(MINOR, "12K views")], calls=[])
    assert commands.music.resolve("love me")["video_id"] == MINOR["videoId"]


def test_a_dead_wider_search_still_plays_something(monkeypatch):
    def fake(name, filter="songs", limit=10):
        if filter is None:
            raise RuntimeError("no network")
        return [MINOR, POPULAR]

    monkeypatch.setattr(commands.music, "_search", fake)
    assert commands.music.resolve("love me")["video_id"] == MINOR["videoId"]


def test_play_counts_are_read_in_the_shapes_they_come():
    plays = commands.music.plays
    assert plays("1.2B views") == 1_200_000_000
    assert plays("45M views") == 45_000_000
    assert plays("1,234,567 views") == 1_234_567
    assert plays("12K") == 12_000
    assert plays(1234) == 1234
    assert plays("") == -1
    assert plays(None) == -1
    assert plays("Song · Artist") == -1


# -- a pronoun is not a song ----------------------------------------------
def test_a_pronoun_is_his_message(notch, browser, monkeypatch):
    """«play it» played «Tag, You're It» on his machine: "it" was a whole word."""
    called = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: called.append(name))
    assert offers(notch, "play it") is False              # straight to Instinct
    assert called == [] and browser == []


def test_an_arabic_demonstrative_is_his_message(notch, browser, monkeypatch):
    called = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: called.append(name))
    for line in ("شغل دي", "شغل الحاجة دي", "شغل اللي فاتت", "شغل نفسها", "شغل me it"):
        assert offers(notch, line) is False, line
    assert called == [] and browser == []
    assert commands.music.tokens("me it") == []


def test_a_sentence_that_opens_with_a_pronoun_is_not_a_name(notch, browser):
    """«it عايزك أذكى» resolved to a song with «اذكي» in its title, live."""
    assert commands.music.starts_like_a_sentence("it عايزك أذكى") is True
    assert commands.music.starts_like_a_sentence("it is a trend") is True
    assert commands.music.starts_like_a_sentence("love me") is False
    assert commands.music.starts_like_a_sentence("بحبك") is False
    assert offers(notch, "شغل it عايزك أذكى") is False
    assert browser == []


def test_a_short_word_no_longer_confirms_a_match():
    """The guard used to accept a hit on "it" alone."""
    tagged = {"title": "Tag, You're It", "artists": [{"name": "Melanie Martinez"}]}
    assert commands.music.relevant("it", tagged) is False
    assert commands.music.relevant("love me", {"title": "Love Me",
                                               "artists": [{"name": "JMSN"}]}) is True


def test_a_real_name_still_plays_the_popular_track(notch, browser, monkeypatch):
    stub_search(monkeypatch, [MINOR, POPULAR],
                wide=[with_plays(MINOR, "12K views"), with_plays(POPULAR, "1.2B views")])
    assert offers(notch, "شغل love me") is True
    settled(notch.commands)
    assert browser == [commands.music.watch_url(POPULAR["videoId"])]
    assert "JMSN" in notch.commands.runs[-1]["line"]


def test_naming_the_artist_still_wins_through_the_command(notch, browser, monkeypatch):
    stub_search(monkeypatch, [MINOR, POPULAR], calls=[])
    assert offers(notch, "شغل love me jmsn") is True
    settled(notch.commands)
    assert browser == [commands.music.watch_url(POPULAR["videoId"])]

# -- a sentence is his, a command is echo's --------------------------------
@pytest.fixture
def handoff(notch):
    """A signed-in Instinct tab whose outgoing messages are recorded."""
    instance = notch.by_id["instinct"].instance
    instance.signed_in = True
    sent = []
    instance.queue_message = lambda text, files, reply=None: sent.append(text)
    return sent


def test_a_sentence_that_starts_with_play_reaches_instinct(notch, handoff, browser,
                                                           monkeypatch):
    """The four that broke tonight. Each is his message, and nothing opens."""
    monkeypatch.setattr(commands.music, "_search", lambda *a, **k: [])
    for line in ("play it", "it is a trend", "play it i want you mor smart",
                 "شغل it عايزك أذكى"):
        typed(notch, line)
        settled(notch.commands)
        assert handoff and handoff[-1] == line, line
    assert browser == []


def test_a_short_name_that_does_not_resolve_goes_back_to_the_chat(notch, handoff, browser,
                                                                  monkeypatch):
    """A name of a few words the resolver cannot confirm is not a guess."""
    monkeypatch.setattr(commands.music, "_search", lambda *a, **k: [])
    typed(notch, "شغل zzz qqq")
    settled(notch.commands)
    assert handoff[-1] == "شغل zzz qqq"
    assert browser == []
    assert notch.commands.recent(1)[0]["route"] == "handed"


def test_a_quoted_name_is_taken_as_it_is(notch, handoff, browser, monkeypatch):
    """Quoting is him saying "this is the name"; no confidence test applies."""
    asked = []
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: asked.append(name) or
                        {"video_id": "xS_E7WzPjvE",
                         "url": "https://music.youtube.com/watch?v=xS_E7WzPjvE",
                         "title": "Love Me", "artist": "JMSN", "confident": False})
    assert offers(notch, "شغل «love me»") is True
    settled(notch.commands)
    assert asked == ["love me"]
    assert browser == ["https://music.youtube.com/watch?v=xS_E7WzPjvE"]


def test_an_unconfident_match_is_not_played(notch, handoff, browser, monkeypatch):
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: {"video_id": "xS_E7WzPjvE",
                                                    "url": "https://x", "title": "?",
                                                    "artist": "", "confident": False})
    assert offers(notch, "شغل love me") is True
    settled(notch.commands)
    assert browser == []
    assert handoff[-1] == "شغل love me"


def test_the_three_real_commands_still_run_locally(notch, handoff, browser, monkeypatch):
    """No round trip for the ones the router is sure about."""
    monkeypatch.setattr(commands.music, "resolve",
                        lambda name, timeout=None: {"video_id": "xS_E7WzPjvE",
                                                    "url": "https://music.youtube.com/watch?v=xS_E7WzPjvE",
                                                    "title": "Love Me", "artist": "JMSN",
                                                    "confident": True})
    assert offers(notch, "شغل love me jmsn") is True
    settled(notch.commands)
    assert browser == ["https://music.youtube.com/watch?v=xS_E7WzPjvE"]
    assert offers(notch, "مؤقت 5 دقايق") is True
    assert round(notch.by_id["timer"].instance.left) == 300
    assert offers(notch, "سكرين شوت") is True
    # The results go to the chat, as they always did; the *lines he typed* never do.
    for line in ("شغل love me jmsn", "مؤقت 5 دقايق", "سكرين شوت"):
        assert line not in handoff


def test_every_free_text_pattern_has_a_closed_set_or_a_gate():
    """The shape of the fast path, spelled out: no pattern may take prose."""
    open_patterns = {command.ident for command in commands.CATALOGUE
                     if command.pattern is not None and not command.raw}
    assert open_patterns == {"instinct.share", "apps.close", "echo.open", "echo.state.skill",
                             "timer.start", "note.add", "scripts.run", "scripts.make"}
    gated = {command.ident for command in commands.CATALOGUE if command.gate is not None}
    assert gated == {"echo.open", "apps.close", "echo.state.skill", "media.song",
                     "scripts.run", "scripts.make"}
    assert commands.parse("نفذ echo hi") is None
    assert commands.parse("افتح الكلام ده") is not None      # parsed, then gated away


def test_a_note_still_writes_with_its_own_verbs(notch):
    assert offers(notch, "اكتب نوتة اشتري لبن") is True
    assert notch.commands.runs[-1]["ok"] is True
    assert offers(notch, "نوتة اشتري لبن") is False          # the bare word is not a verb
    assert offers(notch, "note buy milk") is False

# -- the same commands in English ------------------------------------------
def test_the_english_phrases_are_whole_commands():
    for text, ident in (("stop the music", "media.pause"), ("pause", "media.pause"),
                        ("play", "media.play"), ("resume music", "media.play"),
                        ("next", "media.next"), ("previous", "media.prev"),
                        ("screenshot", "echo.screenshot"),
                        ("take a screenshot", "echo.screenshot"),
                        ("skills", "instinct.catalogue"), ("commands", "instinct.log"),
                        ("system status", "echo.state"), ("disk check", "disk.scan"),
                        ("mute", "system.mute"), ("close notch", "echo.close")):
        found = commands.parse(text)
        assert found is not None and found[0].ident == ident, text


def test_an_english_sentence_is_still_his():
    for text in ("stop the music please, I am on a call",
                 "can you play something quiet",
                 "what is the status of the build",
                 "next time we can try the other one"):
        assert commands.parse(text) is None, text


def test_an_english_timer_carries_its_number():
    found = commands.parse("timer 5 minutes")
    assert found is not None and found[0].ident == "timer.start"
    assert found[1].group("count") == "5" and found[1].group("unit") == "minutes"


def test_english_and_arabic_land_on_the_same_command():
    pairs = (("stop the music", "وقف الموسيقى"), ("screenshot", "سكرين شوت"),
             ("next", "اللي بعدها"), ("skills", "المهارات"), ("commands", "الأوامر"))
    for english, arabic in pairs:
        left, right = commands.parse(english), commands.parse(arabic)
        assert left is not None and right is not None
        assert left[0].ident == right[0].ident, (english, arabic)

# -- the pieces these commands lean on -------------------------------------
def test_a_built_echo_does_not_relaunch_itself_as_pip(monkeypatch):
    """The media package installs with sys.executable -m pip, which in a frozen
    echo is echo.exe: that would start the app again instead of installing."""
    from echo.media import Media

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr("echo.media.IS_WINDOWS", True)      # the guard is Windows-only
    media = Media(data_dir=None, auto_install=False)
    monkeypatch.setattr(media, "_install_worker", lambda: pytest.fail("a thread was started"))
    assert media.install() is False
    assert media.status == "failed"


# -- the catalogue ---------------------------------------------------------
def test_the_catalogue_lists_every_installed_skill(notch):
    rows = {row["id"] for row in notch.commands.entries()}
    for skill in notch.skills:
        if skill.enabled:
            assert skill.id in rows, skill.id
    assert "*" in rows
    text = notch.commands.catalogue_text()
    assert "الميديا" in text and "المؤقت" in text and "انستنكت" in text
    assert "افتح الميديا" in text


def test_a_disabled_skill_leaves_the_catalogue(notch):
    notch.by_id["timer"].enabled = False
    rows = {row["id"]: row for row in notch.commands.entries()}
    assert "timer" not in rows
    assert "مؤقت 5 دقايق" not in notch.commands.catalogue_text()


def test_the_catalogue_is_readable_in_the_chat(notch):
    before = len(notch.commands.posted)
    assert offers(notch, "المهارات") is True
    assert notch.commands.runs[-1]["ok"] is True
    assert "شغل الموسيقى" in notch.commands.runs[-1]["line"]
    chunks = notch.commands.posted[before:]
    assert 1 < len(chunks) <= 3                     # a few bubbles, not one wall
    assert chunks[0].startswith("✓")
    assert all(chunk.lstrip("✓ ").startswith("•") for chunk in chunks)
    assert all(len(chunk) < 520 for chunk in chunks)     # still a list, not a wall


# -- the log ---------------------------------------------------------------
def test_every_command_is_logged(notch, tmp_path):
    assert offers(notch, "حالة النظام") is True
    assert offers(notch, "سكون") is True
    assert offers(notch, "إلغاء") is True
    entries = notch.commands.recent(10)
    assert [entry["state"] for entry in entries] == ["ok", "held", "cancelled"]
    assert entries[0]["text"] == "حالة النظام"
    assert (Path(notch.data_dir) / "commands.log").is_file()
    assert offers(notch, "الأوامر") is True
    assert "echo.state" in notch.commands.runs[-1]["line"]


# -- the result comes back into the chat -----------------------------------
def test_the_result_goes_to_the_chat_not_the_raw_command(notch):
    instance = notch.by_id["instinct"].instance
    instance.signed_in = True                          # pretend the account is linked
    queued = []
    instance.queue_message = lambda text, files, reply=None: queued.append(text)
    typed(notch, "حالة النظام")
    assert queued and queued[-1].removeprefix(commands.MARK).startswith("✓")
    assert "حالة النظام" != queued[-1]
    assert notch.field_text(FIELD) == ""               # the box is cleared, not re-sent


def test_share_off_keeps_the_result_in_the_notch(notch):
    instance = notch.by_id["instinct"].instance
    instance.signed_in = True
    queued = []
    instance.queue_message = lambda text, files, reply=None: queued.append(text)
    assert offers(notch, "/share off") is True
    assert notch.settings.get("command_share") is False
    assert offers(notch, "حالة النظام") is True
    assert len(queued) == 1                            # only the /share confirmation
    assert notch.notifications.data["items"]           # the result became a toast


# -- opening a program or a site: answered here, not by Instinct ----------
def test_opening_a_site_never_reaches_instinct(notch, handoff, monkeypatch):
    calls = []
    control = notch.by_id["control"].instance
    monkeypatch.setattr(control, "call",
                        lambda cap, params, guard=None, via="":
                        calls.append((cap, params)) or {"ok": True, "out": "فتحت"})
    assert offers(notch, "افتح يوتيوب") is True
    settled(notch.commands)
    assert calls == [("apps.launch", {"target": "https://www.youtube.com"})]
    assert "افتح يوتيوب" not in handoff


def test_opening_a_program_by_its_arabic_name(notch, monkeypatch):
    calls = []
    control = notch.by_id["control"].instance
    monkeypatch.setattr(control, "call",
                        lambda cap, params, guard=None, via="":
                        calls.append((cap, params)) or {"ok": True, "out": "فتحت"})
    assert offers(notch, "افتح نوتباد") is True
    settled(notch.commands)
    assert calls == [("apps.launch", {"target": "notepad"})]


def test_closing_a_program_waits_for_his_word(notch, monkeypatch):
    calls = []
    control = notch.by_id["control"].instance
    monkeypatch.setattr(control, "call",
                        lambda cap, params, guard=None, via="":
                        calls.append((cap, params)) or {"ok": True, "out": "قفلت"})
    assert offers(notch, "اقفل كروم") is True
    settled(notch.commands)
    assert calls == []                       # held, nothing ran
    assert offers(notch, "تأكيد") is True
    settled(notch.commands, count=2)
    assert calls == [("apps.close", {"target": "chrome"})]


def test_a_sentence_that_starts_with_open_is_still_his(notch, monkeypatch):
    """A name we cannot open is his sentence: nothing runs, it goes to Instinct."""
    calls = []
    control = notch.by_id["control"].instance
    monkeypatch.setattr(control, "call",
                        lambda cap, params, guard=None, via="":
                        calls.append((cap, params)) or {"ok": True, "out": ""})
    assert offers(notch, "افتح الباب") is False
    settled(notch.commands)
    assert calls == []


def test_a_tab_still_opens_before_a_program(notch):
    """«افتح الميديا» is a tab, not a program called الميديا."""
    assert offers(notch, "افتح الميديا") is True
    settled(notch.commands)
    assert notch.active == "media"


# -- undo, replay and the scripts he saved ---------------------------------
def test_the_new_lines_parse_to_the_new_commands():
    for line, ident in (("اخر اللي عملته", "history.list"),
                        ("ارجع اخر خطوه", "history.undo"),
                        ("كرر اخر خطوه", "history.repeat"),
                        ("السكربتات المحفوظه", "scripts.list"),
                        ("شغل السكربت hi.py", "scripts.run"),
                        ("صلح اخر حاجه", "repair.last"),
                        ("تعريف echo", "definition.dump")):
        found = commands.parse(line)
        assert found is not None, line
        assert found[0].ident == ident, (line, found[0].ident)


def test_the_script_list_comes_from_the_control_skill(notch, router):
    control = notch.by_id["control"].instance
    control.call("scripts.create", {"name": "hi.py", "code": "print('hi')"})
    notch.by_id["instinct"].instance.signed_in = True
    posted = []
    router.posted.clear()
    assert offers(notch, "السكربتات المحفوظه")
    assert any("hi.py" in line for line in router.posted), router.posted


def test_running_a_saved_script_waits_for_the_word(notch, router):
    control = notch.by_id["control"].instance
    control.call("scripts.create", {"name": "hi.py", "code": "print('hi there')"})
    notch.by_id["instinct"].instance.signed_in = True
    router.posted.clear()
    assert offers(notch, "شغل السكربت hi.py")
    assert router.pending is not None                     # held, not run
    assert offers(notch, "تأكيد")
    assert router.pending is None
    assert any("hi there" in line or "hi.py" in line for line in router.posted), router.posted


def test_repair_traces_the_last_steps_into_a_script_and_a_block(notch, router):
    control = notch.by_id["control"].instance
    out = Path(notch.data_dir) / "notes.txt"
    assert control.call("files.write", {"path": str(out), "text": "x"},
                        guard=control.guard(confirmed=True))["ok"]
    notch.by_id["instinct"].instance.signed_in = True
    router.posted.clear()
    assert offers(notch, "صلح اخر حاجه")
    made = sorted((Path(notch.data_dir) / "scripts").glob("repair-*.py"))
    assert made, list((Path(notch.data_dir) / "scripts").iterdir())
    text = made[0].read_text(encoding="utf-8")
    assert "files.write" in text and "STEPS" in text
    assert any("```echo" in line for line in router.posted), router.posted
    assert sorted((Path(notch.data_dir) / "reports").glob("repair-*.md"))


def test_a_sentence_becomes_a_script_he_can_read(notch, router):
    assert offers(notch, "اعمل سكربت ينضف مجلد التنزيلات من 60 يوم")
    made = sorted((Path(notch.data_dir) / "scripts").glob("clean_*.py"))
    assert made, list((Path(notch.data_dir) / "scripts").iterdir())
    code = made[0].read_text(encoding="utf-8")
    assert "DAYS = 60" in code and "--go" in code          # safe until he says go
    assert "Downloads" in code
    assert router.runs[-1]["ok"] is True


def test_a_script_request_with_no_recipe_stays_his_sentence(notch):
    assert offers(notch, "اعمل سكربت يفتح يوتيوب ويقول صباح الخير") is False
    assert not (Path(notch.data_dir) / "scripts").exists() or \
        not list((Path(notch.data_dir) / "scripts").glob("*.py"))


# -- who said it in the thread --------------------------------------------
def test_a_line_echo_writes_says_it_is_echo(notch, handoff):
    """Instinct has no way to say «this is not the user»: the line itself says it."""
    assert notch.commands.say("✓ فتحت المفكرة", force=True) is True
    assert handoff[-1] == commands.MARK + "✓ فتحت المفكرة"
    assert notch.commands.posted[-1] == "✓ فتحت المفكرة"     # the log keeps his app's words
    # The server sends echo's line back as his; the hands layer must still know it is not.
    assert notch.hands._ours(commands.MARK + "✓ فتحت المفكرة") is True


def test_the_mark_can_be_turned_off(notch, handoff):
    notch.settings.set("echo_mark_lines", False)
    assert notch.commands.say("✓ فتحت المفكرة", force=True) is True
    assert handoff[-1] == "✓ فتحت المفكرة"


def test_a_marked_line_is_never_marked_twice(notch, handoff):
    notch.commands.say(commands.MARK + "already marked", force=True)
    assert handoff[-1] == commands.MARK + "already marked"
