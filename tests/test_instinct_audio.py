"""The voice player in the Instinct tab: the rules, the wiring, and the formats.

Nothing here needs a speaker: the state machine is pure, and the player is fed a
fake sink. The decode tests only run when the decoder happens to be installed,
because neither soundfile nor av is a test dependency.
"""
from __future__ import annotations

import array
import importlib.util
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from echo.canvas import Canvas, fade                        # noqa: E402
from echo.notch import Notch                               # noqa: E402

SCRIPT = ROOT / "skills" / "instinct" / "script"


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The voice player's decoder module is not in every build of the tree. When it
# is missing there is nothing to test, and a whole-suite run must not stop on
# collection because of it.
if not (SCRIPT / "instinct_audio.py").is_file():
    raise unittest.SkipTest("instinct_audio.py is not in this tree")

audio = load("echo_instinct_audio_test", "instinct_audio.py")


def pcm_of(seconds: float, rate: int = 8000, channels: int = 1, value: int = 1000) -> bytes:
    samples = array.array("h", [value] * int(seconds * rate) * channels)
    return samples.tobytes()


def decoded(seconds: float = 2.0, rate: int = 8000, channels: int = 1) -> "audio.Decoded":
    pcm = pcm_of(seconds, rate, channels)
    return audio.Decoded(pcm, rate, channels, [200] * audio.BARS)


class PlaybackTests(unittest.TestCase):
    """Play, pause, seek, the end: the rules, with no audio device anywhere."""

    def setUp(self):
        self.play = audio.Playback()
        self.play.load("m1:0", decoded(2.0))

    def test_loading_starts_at_the_beginning_and_knows_the_length(self):
        self.assertEqual(self.play.state, "playing")
        self.assertEqual(self.play.total_ms(), 2000)
        self.assertEqual(self.play.elapsed_ms(), 0)
        self.assertEqual(self.play.progress, 0.0)

    def test_a_block_advances_the_needle_by_its_own_length(self):
        block = self.play.take(1000)
        self.assertEqual(len(block), 1000 * 2)          # mono, 16 bit
        self.assertEqual(self.play.elapsed_ms(), 125)   # 1000 of 16000 frames
        self.assertAlmostEqual(self.play.progress, 0.0625, places=3)

    def test_the_last_block_finishes_the_note(self):
        self.play.seek(0.9)
        block = self.play.take(10000)
        self.assertEqual(len(block), 3200)              # what was left, not 10000 frames
        self.assertEqual(self.play.state, "finished")
        self.assertEqual(self.play.progress, 1.0)
        self.assertEqual(self.play.take(1000), b"")     # nothing after the end

    def test_pause_stops_the_needle_and_play_carries_on_from_there(self):
        self.play.take(2000)
        self.assertTrue(self.play.pause())
        self.assertEqual(self.play.state, "paused")
        self.assertEqual(self.play.take(1000), b"")
        self.assertEqual(self.play.elapsed_ms(), 250)
        self.assertTrue(self.play.play())
        self.assertEqual(self.play.state, "playing")
        self.assertEqual(self.play.elapsed_ms(), 250)

    def test_toggle_goes_between_play_and_pause(self):
        self.assertTrue(self.play.toggle())
        self.assertEqual(self.play.state, "paused")
        self.assertTrue(self.play.toggle())
        self.assertEqual(self.play.state, "playing")

    def test_seek_moves_to_a_fraction_of_the_note(self):
        self.assertEqual(self.play.seek(0.5), 1.0)      # seconds
        self.assertEqual(self.play.progress, 0.5)
        self.assertEqual(self.play.elapsed_ms(), 1000)

    def test_seek_stays_inside_the_note(self):
        self.play.seek(-3.0)
        self.assertEqual(self.play.elapsed_ms(), 0)
        self.play.seek(9.0)
        self.assertEqual(self.play.progress, 1.0)

    def test_seeking_a_finished_note_brings_it_back_paused(self):
        self.play.seek(1.0)
        self.play.take(10000)
        self.assertEqual(self.play.state, "finished")
        self.play.seek(0.25)
        self.assertEqual(self.play.state, "paused")
        self.assertEqual(self.play.elapsed_ms(), 500)

    def test_playing_a_finished_note_starts_it_again(self):
        self.play.take(100000)
        self.assertEqual(self.play.state, "finished")
        self.assertTrue(self.play.play())
        self.assertEqual(self.play.elapsed_ms(), 0)

    def test_a_second_note_replaces_the_first(self):
        self.play.take(4000)
        self.play.load("m2:0", decoded(1.0))
        self.assertEqual(self.play.key, "m2:0")
        self.assertEqual(self.play.elapsed_ms(), 0)
        self.assertEqual(self.play.total_ms(), 1000)
        self.assertEqual(self.play.state, "playing")

    def test_stop_clears_everything(self):
        self.play.take(4000)
        self.play.stop()
        self.assertEqual((self.play.key, self.play.state), ("", "idle"))
        self.assertEqual(self.play.total_ms(), 0)
        self.assertEqual(self.play.take(10), b"")
        self.assertFalse(self.play.play())

    def test_a_note_that_would_not_decode_says_so_and_plays_nothing(self):
        self.play.fail("nope", "m3:0")
        self.assertEqual((self.play.key, self.play.state), ("m3:0", "failed"))
        self.assertEqual(self.play.error, "nope")
        self.assertFalse(self.play.play())
        self.assertEqual(self.play.take(10), b"")

    def test_the_length_falls_back_to_what_the_server_said(self):
        self.play.stop()
        self.play.hint = 4200
        self.assertEqual(self.play.total_ms(), 4200)

    def test_a_stereo_note_counts_frames_per_channel(self):
        self.play.load("m4:0", decoded(1.0, channels=2))
        self.assertEqual(self.play.total_ms(), 1000)
        self.assertEqual(len(self.play.take(500)), 500 * 4)


class BarsTests(unittest.TestCase):
    def test_bars_are_scaled_to_the_loudest_part(self):
        quiet = audio.bars_from_pcm(pcm_of(1.0, value=10))
        loud = audio.bars_from_pcm(pcm_of(1.0, value=3000))
        self.assertEqual(len(loud), audio.BARS)
        self.assertEqual(max(loud), 255)
        self.assertEqual(max(quiet), 255)          # normalised, so both read the same

    def test_silence_gives_a_flat_line_instead_of_a_division_by_zero(self):
        bars = audio.bars_from_pcm(b"\x00\x00" * 4000)
        self.assertEqual(len(bars), audio.BARS)
        self.assertEqual(max(bars), 0)

    def test_no_samples_gives_no_bars(self):
        self.assertEqual(audio.bars_from_pcm(b""), [])


class FakeSink:
    """A speaker that keeps what it was given instead of playing it."""

    def __init__(self, rate, channels, blocksize=audio.BLOCK):
        self.rate, self.channels = rate, channels
        self.data, self.closed = bytearray(), False
        self.instances.append(self)

    instances: list = []

    def write(self, data):
        self.data.extend(data)

    def close(self):
        self.closed = True


class GateSink(FakeSink):
    """A speaker that waits for the test before it takes a block."""

    def __init__(self, rate, channels, blocksize=audio.BLOCK):
        super().__init__(rate, channels, blocksize)
        self.gate = threading.Event()

    def write(self, data):
        self.gate.wait(5)
        super().write(data)


class PlayerTests(unittest.TestCase):
    """The shell around the rules: decode, feed the device, stop cleanly."""

    def setUp(self):
        FakeSink.instances = []

    def tearDown(self):
        for sink in FakeSink.instances:
            if isinstance(sink, GateSink):
                sink.gate.set()

    def test_a_short_note_plays_to_the_end_and_releases_the_device(self):
        player = audio.Player(sink=FakeSink, decoder=lambda path: decoded(0.1))
        self.assertTrue(player.load_and_play("m1:0", "x.mp3"))
        player.join(3)
        self.assertEqual(player.state, "finished")
        sink = FakeSink.instances[-1]
        self.assertEqual(len(sink.data), len(pcm_of(0.1)))
        self.assertTrue(sink.closed)

    def test_pause_then_resume_keeps_the_device_open(self):
        player = audio.Player(sink=GateSink, decoder=lambda path: decoded(5.0))
        self.assertTrue(player.load_and_play("m1:0", "x.mp3"))
        self.assertTrue(player.pause())
        self.assertEqual(player.state, "paused")
        self.assertTrue(player.resume())
        self.assertEqual(player.state, "playing")
        player.stop()
        self.assertEqual(player.state, "idle")

    def test_starting_another_note_stops_the_one_that_was_playing(self):
        player = audio.Player(sink=GateSink, decoder=lambda path: decoded(5.0))
        player.load_and_play("m1:0", "one.mp3")
        first = FakeSink.instances[-1]
        player.load_and_play("m2:0", "two.mp3")
        self.assertTrue(first.closed)               # the old device is gone
        self.assertEqual(player.key, "m2:0")
        player.stop()

    def test_a_note_that_will_not_decode_leaves_a_reason_and_no_device(self):
        def refuse(path):
            raise audio.AudioError("soundfile: unknown format")

        player = audio.Player(sink=FakeSink, decoder=refuse)
        self.assertFalse(player.load_and_play("m1:0", "x.m4a"))
        self.assertEqual(player.state, "failed")
        self.assertIn("unknown format", player.error)
        self.assertEqual(FakeSink.instances, [])    # nothing was opened

    def test_a_device_that_will_not_open_is_reported_not_raised(self):
        def no_device(rate, channels, blocksize=audio.BLOCK):
            raise audio.AudioError("PortAudio library not found")

        player = audio.Player(sink=no_device, decoder=lambda path: decoded(1.0))
        self.assertFalse(player.load_and_play("m1:0", "x.mp3"))
        self.assertEqual(player.state, "failed")
        self.assertIn("PortAudio", player.error)

    def test_playing_again_after_the_end_opens_a_new_device(self):
        player = audio.Player(sink=FakeSink, decoder=lambda path: decoded(0.05))
        player.load_and_play("m1:0", "x.mp3")
        player.join(3)
        self.assertEqual(player.state, "finished")
        self.assertTrue(player.resume())
        self.assertEqual(len(FakeSink.instances), 2)   # a fresh device for the replay
        self.assertIn(player.state, ("playing", "finished"))
        player.stop()

    def test_the_view_carries_what_the_tab_draws(self):
        player = audio.Player(sink=GateSink, decoder=lambda path: decoded(4.0))
        player.load_and_play("m1:0", "x.mp3")
        player.seek_fraction(0.25)
        view = player.view()
        self.assertEqual(view["key"], "m1:0")
        self.assertEqual(view["state"], "playing")
        self.assertAlmostEqual(view["progress"], 0.25, places=3)
        self.assertEqual(view["total"], 4000)
        self.assertEqual(len(view["bars"]), audio.BARS)
        player.stop()
        self.assertEqual(player.view()["key"], "")


class DecodeTests(unittest.TestCase):
    """A real file, decoded. Skipped when neither decoder is installed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-audio-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def a_wav(self, seconds: float = 1.0) -> Path:
        path = self.tmp / "note.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(pcm_of(seconds, 8000))
        return path

    def test_a_wav_becomes_pcm_of_the_same_length(self):
        try:
            import soundfile                              # noqa: F401
        except Exception:                                 # noqa: BLE001
            self.skipTest("soundfile is not installed")
        got = audio.decode(self.a_wav(1.0))
        self.assertEqual(got.rate, 8000)
        self.assertEqual(got.channels, 1)
        self.assertEqual(len(got.pcm) // 2, 8000)
        self.assertEqual(len(got.bars), audio.BARS)

    def test_a_file_no_decoder_reads_raises_one_clear_error(self):
        junk = self.tmp / "note.ogg"
        junk.write_bytes(b"not audio at all")
        with self.assertRaises(audio.AudioError) as caught:
            audio.decode(junk, ensure=lambda name: name == "soundfile")
        self.assertIn("soundfile", str(caught.exception))

    def test_a_decoder_that_is_not_installed_is_named(self):
        with self.assertRaises(audio.AudioError) as caught:
            audio.decode(self.a_wav(), ensure=lambda name: False)
        self.assertIn("not installed", str(caught.exception))


class FakePlayer:
    """Stands in for the real player: records what the tab asked it to do."""

    def __init__(self):
        self.key = ""
        self.state = "idle"
        self.error = ""
        self.calls = []
        self.loaded = []

    @property
    def active(self):
        return self.state in ("playing", "paused")

    def view(self):
        return {"key": self.key, "state": self.state, "error": self.error,
                "progress": 0.25 if self.key else 0.0,
                "elapsed": 1000 if self.key else 0, "total": 4000,
                "bars": [180] * audio.BARS}

    def load_and_play(self, key, path, hint_ms=0):
        self.calls.append(("load", key, hint_ms))
        self.loaded.append(Path(path).name)
        self.key, self.state, self.error = key, "playing", ""
        return True

    def toggle(self):
        self.calls.append(("toggle",))
        self.state = "paused" if self.state == "playing" else "playing"
        return True

    def pause(self):
        self.calls.append(("pause",))
        self.state = "paused"
        return True

    def resume(self):
        self.calls.append(("resume",))
        self.state = "playing"
        return True

    def seek_fraction(self, fraction):
        self.calls.append(("seek", round(float(fraction), 3)))
        return 0.0

    def stop(self):
        self.calls.append(("stop",))
        self.key, self.state = "", "idle"


class SkillWiringTests(unittest.TestCase):
    """The tab itself: a tap plays, a held waveform seeks, the tab closing stops."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="echo-instinct-audio-"))
        self.root = self.tmp / "app"
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "themes", self.root / "themes")
        (self.root / "VERSION").write_text("9.9.9")
        self.notch = Notch(self.root, data_dir=self.tmp / "data", auto_install=False)
        self.skill = self.notch.by_id["instinct"].instance
        self.skill.player = FakePlayer()
        self.skill.face = lambda: "chat"          # draw the conversation, no session
        self.url = "https://files.invalid/note.mp3"
        self.notch.pinned = True
        self.notch.set_open(True)
        self.notch.select("instinct")

    def tearDown(self):
        self.notch.set_open(False)
        self.skill.player.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_note(self, ident: str = "m1", name: str = "voice.mp3", duration: int = 4000):
        self.skill.messages.append({
            "id": ident, "at": time.time(), "role": "assistant", "text": "", "kind": "message",
            "files": [{"kind": "audio", "name": name, "mime": "audio/mpeg", "size": 4096,
                       "url": self.url, "thumb": "", "duration": duration, "waveform": "",
                       "failed": False, "local": ""}],
            "options": [], "link": "", "read": False, "mine": "", "theirs": "", "who": "",
            "client_id": "", "reply": ""})

    def cache(self):
        path = self.skill._cached(self.url, "voice.mp3", self.skill.store.downloads)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"ID3 fake")
        return path

    def wait(self, done, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end and not done():
            time.sleep(0.01)

    def test_a_tap_plays_and_the_next_tap_pauses(self):
        self.cache()
        self.add_note()
        self.assertTrue(self.skill.action(self.notch.ctx, "audio:m1:0", 0, 0))
        self.wait(lambda: self.skill.player.state == "playing")
        self.assertEqual(self.skill.player.key, "m1:0")
        self.assertEqual(self.skill.player.calls[0], ("load", "m1:0", 4000))
        self.assertEqual(len(self.skill.player.loaded), 1)         # the cached copy
        self.assertTrue(self.skill.player.loaded[0].endswith("voice.mp3"))
        self.assertTrue(self.skill.action(self.notch.ctx, "audio:m1:0", 0, 0))
        self.assertEqual(self.skill.player.state, "paused")

    def test_a_tap_on_the_waveform_of_another_note_plays_it_from_there(self):
        self.cache()
        self.add_note()
        self.skill.seek_bars = {"m1:0": (100.0, 200.0)}
        self.assertTrue(self.skill.action(self.notch.ctx, "seek:m1:0", 200.0, 0))
        self.wait(lambda: self.skill.player.state == "playing")
        self.assertIn(("seek", 0.5), self.skill.player.calls)

    def test_a_finger_held_on_the_waveform_and_slid_moves_the_needle(self):
        self.cache()
        self.add_note()
        self.skill.action(self.notch.ctx, "audio:m1:0", 0, 0)
        self.wait(lambda: self.skill.player.state == "playing")
        self.skill.seek_bars = {"m1:0": (100.0, 200.0)}
        self.notch.pointer("down", 120, 40, "instinct.seek:m1:0")
        self.notch.pointer("move", 250, 40)
        self.skill.tick(self.notch.ctx, 0.016)
        self.assertIn(("seek", 0.75), self.skill.player.calls)

    def test_the_note_stops_when_the_tab_is_not_up(self):
        self.cache()
        self.add_note()
        self.skill.action(self.notch.ctx, "audio:m1:0", 0, 0)
        self.wait(lambda: self.skill.player.state == "playing")
        self.notch.set_open(False)
        self.skill.tick(self.notch.ctx, 0.016)
        self.assertIn(("stop",), self.skill.player.calls)
        self.assertEqual(self.skill.player.state, "idle")

    def test_a_note_with_no_file_anywhere_says_so_instead_of_hanging(self):
        self.add_note()
        self.skill.messages[-1]["files"][0]["url"] = ""
        self.assertTrue(self.skill.action(self.notch.ctx, "audio:m1:0", 0, 0))
        self.assertEqual(self.skill.player.state, "idle")
        self.assertEqual(self.skill.audio_pending, "")
        self.assertEqual(self.skill.error_key, "audio_failed")

    def test_the_voice_row_is_drawn_with_its_own_controls(self):
        self.add_note()
        self.notch.pinned = True
        self.notch.set_open(True)
        self.notch.select("instinct")
        frame = None
        for _ in range(30):
            frame = self.notch.frame(1 / 60)
        hits = [hit[0] for hit in frame["hits"]]
        self.assertIn("instinct.audio:m1:0", hits)
        self.assertIn("instinct.seek:m1:0", hits)
        self.assertIn("m1:0", self.skill.seek_bars)
        # the play button and the waveform are the only things there: a tap on
        # the row must never fall through to "pick this message"
        left, width = self.skill.seek_bars["m1:0"]
        self.assertGreater(width, 20.0)

    def test_the_row_says_the_length_and_where_it_is(self):
        self.add_note()
        self.skill.player.key, self.skill.player.state = "m1:0", "playing"
        self.notch.pinned = True
        self.notch.set_open(True)
        self.notch.select("instinct")
        canvas = Canvas()
        for _ in range(30):
            self.notch.frame(1 / 60)
        from echo.view import Box
        skill = self.notch.by_id["instinct"]
        self.skill.draw(self.notch.ctx, canvas, Box(0, 0, 404, 372))
        texts = [op[1] for op in canvas.ops if op[0] == "text"]
        self.assertTrue(any("0:01 / 0:04" in text for text in texts), texts[-12:])


if __name__ == "__main__":
    unittest.main()
