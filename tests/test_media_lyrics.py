"""The words of a track: where they come from, which one is showing, and the
row the closed notch grows for it.

No network and no player: the lookup is replaced with a canned answer, and the
notch is driven by a snapshot dict. What is left is the part that decides what
a person sees - the timing, the line, the cutting and the right-to-left.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.canvas import Canvas, cut_words, fit_text, measure_text, rtl  # noqa: E402
from echo.notch import CAPTION_HEIGHT, Notch                  # noqa: E402

SCRIPT = ROOT / "skills" / "media" / "script"

SYNCED = """[ar:Someone]
[ti:A Song]
[00:00.00] First line
[00:04.50] Second line
[00:09.00] Third line
[00:13.25] Fourth line
"""


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPT / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lyrics = load("echo_media_lyrics_test", "lyrics.py")

PLAYING = {
    "has_session": True, "title": "A Song", "artist": "Someone", "album": "An Album",
    "app": "Spotify", "art": "", "playing": True, "position": 0.0, "position_at": 0.0,
    "duration": 200.0, "can_seek": True, "source": "smtc",
}


def answer(state=lyrics.READY, lines=None, plain="", source="lrclib.net"):
    return {"state": state, "lines": lines if lines is not None else
            [[0.0, "First line"], [4.5, "Second line"], [9.0, "Third line"]],
            "plain": plain, "source": source}


def wait_for(predicate, seconds: float = 2.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


class ParsingTests(unittest.TestCase):
    def test_timestamps_metadata_and_order(self):
        parsed = lyrics.parse_lrc(SYNCED)
        self.assertEqual([words for _, words in parsed],
                         ["First line", "Second line", "Third line", "Fourth line"])
        self.assertEqual([moment for moment, _ in parsed], [0.0, 4.5, 9.0, 13.25])

    def test_one_line_with_several_timestamps_repeats(self):
        parsed = lyrics.parse_lrc("[00:10.00][01:10.00]Chorus\n")
        self.assertEqual(parsed, [(10.0, "Chorus"), (70.0, "Chorus")])

    def test_word_timings_and_empty_lines_are_dropped(self):
        parsed = lyrics.parse_lrc("[00:01.00]<00:01.00>Hel<00:01.40>lo\n[00:02.00]\n")
        self.assertEqual(parsed, [(1.0, "Hello")])

    def test_offset_shifts_every_line(self):
        parsed = lyrics.parse_lrc("[offset:+500]\n[00:10.00]Line\n")
        self.assertAlmostEqual(parsed[0][0], 9.5, places=3)

    def test_colon_hundredths_and_plain_text(self):
        self.assertEqual(lyrics.parse_lrc("[01:02:50]Later\n"), [(62.5, "Later")])
        self.assertEqual(lyrics.parse_lrc("just words\nno timing"), [])

    def test_plain_lyrics_lose_their_tags(self):
        self.assertEqual(lyrics.parse_plain("[ar:x]\nسطر\n\nAnother"), "سطر\nAnother")


class TimingTests(unittest.TestCase):
    LINES = [(0.0, "a"), (4.0, "b"), (8.0, "c")]

    def test_before_between_and_after(self):
        at = lambda moment: lyrics.line_at(self.LINES, moment, lead=0.0)
        self.assertEqual(at(-3.0), -1)
        self.assertEqual(at(0.0), 0)
        self.assertEqual(at(3.9), 0)
        self.assertEqual(at(4.0), 1)
        self.assertEqual(at(7.99), 1)
        self.assertEqual(at(500.0), 2)

    def test_a_line_shows_a_breath_before_it_is_sung(self):
        self.assertEqual(lyrics.line_at(self.LINES, 3.9, lead=0.0), 0)
        self.assertEqual(lyrics.line_at(self.LINES, 3.9, lead=0.2), 1)

    def test_seeking_backwards_lands_on_the_earlier_line(self):
        self.assertEqual(lyrics.line_at(self.LINES, 9.0), 2)
        self.assertEqual(lyrics.line_at(self.LINES, 1.0), 0)
        self.assertEqual(lyrics.line_at(self.LINES, 5.0), 1)

    def test_nothing_to_read(self):
        self.assertEqual(lyrics.line_at([], 10.0), -1)


class StateTests(unittest.TestCase):
    def make(self, fetch, folder=None):
        return lyrics.Lyrics(folder=folder, fetch=fetch)

    def test_a_track_loads_and_follows_the_music(self):
        words = self.make(lambda now: answer())
        words.follow(PLAYING, 0.0)
        self.assertTrue(wait_for(lambda: words.state == lyrics.READY))
        words.update(5.0)
        self.assertEqual(words.caption(), "Second line")
        words.update(9.5)
        self.assertEqual(words.caption(), "Third line")

    def test_nothing_shows_before_the_first_line(self):
        words = self.make(lambda now: answer(lines=[[3.0, "Later"]]))
        words.follow(PLAYING, 0.0)
        self.assertTrue(wait_for(lambda: words.state == lyrics.READY))
        self.assertEqual(words.caption(), "")
        words.update(3.5)
        self.assertEqual(words.caption(), "Later")

    def test_a_paused_player_keeps_its_line(self):
        words = self.make(lambda now: answer())
        words.follow(PLAYING, 0.0)
        self.assertTrue(wait_for(lambda: words.state == lyrics.READY))
        paused = dict(PLAYING, playing=False)
        for _ in range(5):
            words.follow(paused, 4.6)
        self.assertEqual(words.caption(), "Second line")

    def test_a_new_track_clears_the_line_at_once(self):
        calls = []
        gate = threading.Event()

        def fetch(now):
            calls.append(now["title"])
            if now["title"] == "Other":
                gate.wait(2.0)                 # hold the answer: the notch must not wait
                return answer(lines=[[0.0, "Other words"]])
            return answer()

        words = self.make(fetch)
        words.follow(PLAYING, 4.6)
        self.assertTrue(wait_for(lambda: words.state == lyrics.READY))
        self.assertEqual(words.caption(), "Second line")
        words.follow(dict(PLAYING, title="Other"), 0.0)
        self.assertEqual(words.caption(), "", "the old line must not survive a track change")
        self.assertEqual(words.state, lyrics.LOADING)
        gate.set()
        self.assertTrue(wait_for(lambda: words.caption() == "Other words"))
        self.assertEqual(calls, ["A Song", "Other"])

    def test_a_stopped_player_clears_everything(self):
        words = self.make(lambda now: answer())
        words.follow(PLAYING, 4.6)
        self.assertTrue(wait_for(lambda: words.state == lyrics.READY))
        words.follow({"has_session": False, "title": ""}, 0.0)
        self.assertEqual(words.state, lyrics.IDLE)
        self.assertEqual(words.caption(), "")

    def test_no_network_is_offline_and_waits_before_asking_again(self):
        attempts = []

        def offline(now):
            attempts.append(1)
            raise lyrics.Unavailable("no route to host")

        words = self.make(offline)
        words.follow(PLAYING, 0.0)
        self.assertTrue(wait_for(lambda: words.state == lyrics.OFFLINE))
        self.assertEqual(words.caption(), "")
        for _ in range(5):
            words.follow(PLAYING, 1.0)
        self.assertEqual(len(attempts), 1, "an offline player must not retry every frame")

    def test_instrumental_and_plain_and_missing(self):
        for state in (lyrics.INSTRUMENTAL, lyrics.NONE):
            words = self.make(lambda now, state=state: answer(state=state, lines=[]))
            words.follow(PLAYING, 4.0)
            self.assertTrue(wait_for(lambda w=words: w.state != lyrics.LOADING))
            self.assertEqual(words.state, state)
            self.assertEqual(words.caption(), "")
            self.assertFalse(words.has_words())
        plain = self.make(lambda now: answer(state=lyrics.PLAIN, lines=[], plain="a\nb"))
        plain.follow(PLAYING, 4.0)
        self.assertTrue(wait_for(lambda: plain.state == lyrics.PLAIN))
        self.assertEqual(plain.caption(), "")
        self.assertTrue(plain.has_words())

    def test_the_second_play_never_touches_the_network(self):
        calls = []

        def fetch(now):
            calls.append(now["title"])
            return answer()

        with tempfile.TemporaryDirectory() as folder:
            first = self.make(fetch, folder)
            first.follow(PLAYING, 0.0)
            self.assertTrue(wait_for(lambda: first.state == lyrics.READY))
            second = self.make(fetch, folder)
            second.follow(PLAYING, 0.0)
            self.assertEqual(second.state, lyrics.READY, "a cached track lands at once")
            self.assertEqual(second.caption(), "First line")
            self.assertEqual(calls, ["A Song"])

    def test_a_missing_track_is_cached_as_missing(self):
        calls = []

        def fetch(now):
            calls.append(1)
            return {"state": lyrics.NONE, "source": "lrclib.net"}

        with tempfile.TemporaryDirectory() as folder:
            first = self.make(fetch, folder)
            first.follow(PLAYING, 0.0)
            self.assertTrue(wait_for(lambda: first.state == lyrics.NONE))
            again = self.make(fetch, folder)
            again.follow(PLAYING, 0.0)
            self.assertEqual(again.state, lyrics.NONE)
            self.assertEqual(len(calls), 1)

    def test_search_terms_strip_the_noise_players_add(self):
        self.assertEqual(lyrics.search_terms("Song (Remastered 2011)", "Artist")[1],
                         ("Artist", "Song"))
        self.assertIn(("Artist", "Title"),
                      lyrics.search_terms("Artist - Title", ""))
        self.assertEqual(lyrics.track_key(PLAYING), "someone|a song")
        self.assertEqual(lyrics.track_key({"has_session": False}), "")


class TextTests(unittest.TestCase):
    def test_right_to_left_is_decided_by_the_first_letter(self):
        self.assertTrue(rtl("كلمات الأغنية"))
        self.assertTrue(rtl("שלום"))
        self.assertFalse(rtl("hello"))
        self.assertFalse(rtl("2026"))
        self.assertFalse(rtl("hello كلمات"))

    def test_a_long_line_is_cut_at_a_word_and_still_fits(self):
        line = "the quick brown fox jumps over the lazy dog and keeps running"
        cut = fit_text(line, 120.0, 10.5)
        self.assertTrue(cut.endswith("\u2026"))
        self.assertLessEqual(measure_text(cut, 10.5), 120.0)
        self.assertNotIn("  ", cut)
        self.assertFalse(cut.rstrip("\u2026").endswith(" "))

    def test_an_arabic_line_is_cut_where_a_word_ends(self):
        line = "كلمات الأغنية الطويلة جدا التي لا تنتهي أبدا في هذا المكان"
        cut = fit_text(line, 90.0, 10.5)
        self.assertTrue(cut.endswith("\u2026"))
        self.assertLessEqual(measure_text(cut, 10.5), 90.0)
        whole = line.split()
        self.assertIn(cut.rstrip("\u2026").split()[-1], whole,
                      "an Arabic word must not be cut in half")

    def test_a_short_line_is_left_alone(self):
        self.assertEqual(fit_text("short", 200.0, 10.5), "short")

    def test_cut_words_keeps_whole_words_and_adds_no_ellipsis(self):
        line = "the quick brown fox jumps over the lazy dog"
        cut = cut_words(line, 120.0, 10.5)
        self.assertTrue(cut)
        self.assertFalse(cut.endswith("\u2026"))
        self.assertTrue(line.startswith(cut))
        self.assertEqual(cut, " ".join(line.split()[:len(cut.split())]))
        self.assertLessEqual(measure_text(cut, 10.5), 120.0)
        self.assertEqual(cut_words("short", 200.0, 10.5), "short")
        self.assertTrue("كلمات الأغنية الطويلة".startswith(cut_words(
            "كلمات الأغنية الطويلة جدا", 90.0, 12.5)))


def make_notch(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(ROOT / "skills", root / "skills")
    shutil.copytree(ROOT / "themes", root / "themes")
    (root / "VERSION").write_text("9.9.9", encoding="utf-8")
    notch = Notch(root, data_dir=tmp_path / "data", auto_install=False)
    notch.media.snapshot = lambda: dict(PLAYING)
    return notch


def frames(notch, count=90):
    frame = None
    for _ in range(count):
        notch.step(1 / 120)
        notch.step(1 / 120)
        frame = notch.draw()
    return frame


def texts(frame):
    return [op[1] for op in frame["ops"] if op and op[0] == "text"]


class NotchTests(unittest.TestCase):
    def test_the_closed_notch_grows_one_row_and_shows_the_line(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            notch.media.snapshot = lambda: dict(PLAYING, playing=False, position=5.0)
            skill = notch.by_id["media"].instance
            self.assertEqual(notch.h, notch.collapsed_h)
            skill.lyrics = lyrics.Lyrics(fetch=lambda now: answer())
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.READY))
            skill.lyrics.update(5.0)
            skill.tick(notch.ctx, 0.016)
            frame = frames(notch)
            self.assertGreater(notch.h, notch.collapsed_h)
            self.assertAlmostEqual(notch.h, notch.collapsed_h + CAPTION_HEIGHT, places=1)
            self.assertIn("Second line", texts(frame))

    def test_no_lyrics_leaves_the_notch_exactly_as_it_was(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            skill = notch.by_id["media"].instance
            skill.lyrics = lyrics.Lyrics(fetch=lambda now: {"state": lyrics.INSTRUMENTAL})
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.INSTRUMENTAL))
            skill.tick(notch.ctx, 0.016)
            frame = frames(notch)
            self.assertAlmostEqual(notch.h, notch.collapsed_h, places=1)
            self.assertNotIn("Instrumental", texts(frame))

    def test_switching_the_row_off_in_the_panel_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            skill = notch.by_id["media"].instance
            skill.lyrics = lyrics.Lyrics(fetch=lambda now: answer())
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.READY))
            skill.lyrics.update(5.0)
            self.assertEqual(skill.caption(notch.ctx), "Second line")
            self.assertTrue(skill.action(notch.ctx, "notchlyrics", 0, 0))
            self.assertEqual(skill.caption(notch.ctx), "")
            skill.tick(notch.ctx, 0.016)
            frames(notch)
            self.assertAlmostEqual(notch.h, notch.collapsed_h, places=1)
            self.assertTrue(skill.action(notch.ctx, "notchlyrics", 0, 0))
            self.assertTrue(skill.prefs["notch"])

    def line_row(self, notch, line):
        skill = notch.by_id["media"].instance
        notch.media.snapshot = lambda: dict(PLAYING, playing=False, position=1.0)
        skill.lyrics = lyrics.Lyrics(fetch=lambda now: answer(lines=[[0.0, line]]))
        skill.tick(notch.ctx, 0.016)
        self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.READY))
        skill.lyrics.update(1.0)
        skill.tick(notch.ctx, 0.016)
        return frames(notch)

    def test_a_short_line_sits_centred_and_an_arabic_one_flushes_right(self):
        with tempfile.TemporaryDirectory() as folder:
            frame = self.line_row(make_notch(Path(folder)), "Never knew I could want")
            row = [op for op in frame["ops"] if op and op[0] == "text"
                   and op[1].startswith("Never")][0]
            self.assertEqual(row[8], "center")
        with tempfile.TemporaryDirectory() as folder:
            frame = self.line_row(make_notch(Path(folder)), "أول سطر من الأغنية")
            row = [op for op in frame["ops"] if op and op[0] == "text" and "أول" in op[1]][0]
            self.assertEqual(row[8], "right")

    def test_a_long_line_runs_under_a_mask_instead_of_an_ellipsis(self):
        with tempfile.TemporaryDirectory() as folder:
            long_line = ("Never knew I could want you so bad that the notch cannot "
                         "possibly hold all of it at once")
            frame = self.line_row(make_notch(Path(folder)), long_line)
            rows = [op for op in frame["ops"] if op and op[0] == "text" and "Never" in op[1]]
            self.assertTrue(rows, "the lyric row is drawn")
            self.assertFalse(rows[0][1].endswith("\u2026"), "the mask is the ellipsis")
            kinds = [op[0] for op in frame["ops"]]
            self.assertIn("clip", kinds)
            self.assertEqual(kinds.count("grad"), 3, "the cover, and one soft end on each side")

    def test_the_line_keeps_clear_of_the_progress_bar(self):
        with tempfile.TemporaryDirectory() as folder:
            frame = self.line_row(make_notch(Path(folder)), "Never knew I could want")
            row = [op for op in frame["ops"] if op and op[0] == "text"
                   and op[1].startswith("Never")][0]
            bars = [op for op in frame["ops"] if op[0] == "rrect" and op[5] == 1.0
                    and op[3] == 2.0]
            self.assertTrue(bars, "the progress line is drawn")
            bottom_of_line = row[3] + row[5]          # text: [kind, value, x, y, w, h, ...]
            top_of_bar = min(bar[2] for bar in bars)  # rrect: [kind, x, y, w, h, ...]
            self.assertLessEqual(bottom_of_line, top_of_bar - 2.0)

    def test_a_new_line_rises_in_while_the_old_one_fades(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            skill = notch.by_id["media"].instance
            skill.lyrics = lyrics.Lyrics(fetch=lambda now: answer())
            notch.media.snapshot = lambda: dict(PLAYING, playing=False, position=1.0)
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.READY))
            frames(notch, 80)
            notch.media.snapshot = lambda: dict(PLAYING, playing=False, position=5.0)
            skill.tick(notch.ctx, 0.016)
            changing = frames(notch, 2)
            self.assertIn("First line", texts(changing), "the old line is on its way out")
            self.assertIn("Second line", texts(changing), "and the new one is coming in")
            settled = frames(notch, 80)
            self.assertIn("Second line", texts(settled))
            self.assertNotIn("First line", texts(settled))
            self.assertAlmostEqual(notch.caption_fade.value, 1.0, places=2)

    def test_the_panel_offers_the_words_and_the_empty_states(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            skill = notch.by_id["media"].instance
            skill.lyrics = lyrics.Lyrics(fetch=lambda now: answer())
            notch.pinned = True
            notch.set_open(True)
            notch.select("media")
            skill.action(notch.ctx, "lyrics", 0, 0)
            self.assertTrue(skill.show_lyrics)
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.READY))
            skill.lyrics.update(5.0)
            frame = frames(notch)
            self.assertIn("Second line", texts(frame))
            self.assertIn("First line", texts(frame))
            self.assertFalse(notch.by_id["media"].error, notch.by_id["media"].error)

    def test_the_panel_says_why_there_are_no_words(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            skill = notch.by_id["media"].instance
            skill.lyrics = lyrics.Lyrics(fetch=lambda now: {"state": lyrics.NONE})
            notch.pinned = True
            notch.set_open(True)
            notch.select("media")
            skill.action(notch.ctx, "lyrics", 0, 0)
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.NONE))
            frame = frames(notch)
            self.assertIn("No lyrics for this track", texts(frame))
            self.assertFalse(notch.by_id["media"].error, notch.by_id["media"].error)

    def test_the_wheel_scrolls_untimed_words_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            notch = make_notch(Path(folder))
            skill = notch.by_id["media"].instance
            skill.lyrics = lyrics.Lyrics(
                fetch=lambda now: answer(state=lyrics.PLAIN, lines=[],
                                         plain="\n".join(f"line {n}" for n in range(40))))
            notch.pinned = True
            notch.set_open(True)
            notch.select("media")
            skill.action(notch.ctx, "lyrics", 0, 0)
            skill.tick(notch.ctx, 0.016)
            self.assertTrue(wait_for(lambda: skill.lyrics.state == lyrics.PLAIN))
            self.assertTrue(skill.wheel(notch.ctx, 1))
            self.assertEqual(skill.scroll, 2)
            self.assertTrue(skill.wheel(notch.ctx, -1))
            self.assertEqual(skill.scroll, 0)
            self.assertTrue(skill.wheel(notch.ctx, -1))
            self.assertEqual(skill.scroll, 0, "it cannot scroll above the first line")
            skill.show_lyrics = False
            self.assertFalse(skill.wheel(notch.ctx, 1))


class LookupTests(unittest.TestCase):
    """The order the database is asked in, without touching the network."""

    def setUp(self):
        self.real = lyrics._json
        self.asked = []

    def tearDown(self):
        lyrics._json = self.real

    def answer_with(self, routes):
        def fake(url):
            self.asked.append(url)
            for marker, answer in routes:
                if marker in url:
                    return answer
            return None
        lyrics._json = fake

    def test_the_exact_entry_is_used_first(self):
        entry = {"id": 1, "trackName": "A Song", "artistName": "Someone", "duration": 200.0,
                 "instrumental": False, "syncedLyrics": SYNCED, "plainLyrics": ""}
        self.answer_with([("/api/get?", entry)])
        result = lyrics.lookup(PLAYING)
        self.assertEqual(result["state"], lyrics.READY)
        self.assertEqual(len(self.asked), 1, "one exact hit and nothing else")

    def test_a_missing_entry_falls_through_to_the_searches(self):
        entry = {"id": 2, "trackName": "A Song", "artistName": "Someone", "duration": 200.0,
                 "instrumental": False, "syncedLyrics": "", "plainLyrics": "words\nmore"}
        self.answer_with([("/api/search?q=", [entry])])
        result = lyrics.lookup(PLAYING)
        self.assertEqual(result["state"], lyrics.PLAIN)
        self.assertTrue(any("q=" in url for url in self.asked))

    def test_a_track_with_no_artist_never_asks_the_exact_route(self):
        self.answer_with([])
        result = lyrics.lookup({"has_session": True, "title": "Some Video", "artist": "",
                                "duration": 0.0})
        self.assertEqual(result["state"], lyrics.NONE)
        self.assertFalse([url for url in self.asked if "/api/get?" in url])
        self.assertLessEqual(len(self.asked), 2)

    def test_a_track_nobody_wrote_down_costs_at_most_four_requests(self):
        self.answer_with([])
        lyrics.lookup(PLAYING)
        self.assertLessEqual(len(self.asked), 4)


if __name__ == "__main__":
    unittest.main()
