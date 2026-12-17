"""The fallback readers: VLC, AIMP, Winamp and MPC-HC, with a fake desktop in place of Windows.

`senses/players.py` reaches a player only through `Surface`, so this file supplies a Surface
built from tables: windows with captions and owners, answers to particular messages, a shared
block, and an audio level per process. That covers every reader and every command off Windows.

What cannot be covered here is whether a real VLC answers the real messages on his machine;
that is `--media-check`, which prints what each reader found.
"""
from __future__ import annotations

import pytest

from senses import players


class FakeSurface:
    """A desktop, as much of one as the readers use."""

    def __init__(self, windows=(), classes=None, answers=None, blocks=None, levels=None, images=None):
        self.on_windows = True
        self._windows = list(windows)                  # (handle, caption, pid)
        self._classes = dict(classes or {})            # class name -> first handle
        self._answers = dict(answers or {})            # (handle, message, wparam, lparam) -> value
        self._blocks = dict(blocks or {})              # mapping name -> bytes
        self._levels = dict(levels or {})              # pid -> (session active, peak)
        self._images = dict(images or {})              # pid -> exe name without .exe
        self.posted: list[tuple] = []
        self.asked: list[tuple] = []

    # -- the desktop -----------------------------------------------------------
    def windows(self):
        return list(self._windows)

    def by_class(self, class_name):
        return self._classes.get(class_name, 0)

    def next_by_class(self, class_name, after):
        return 0

    def caption(self, hwnd):
        return next((caption for handle, caption, _ in self._windows if handle == hwnd), "")

    def owner(self, hwnd):
        return next((pid for handle, _, pid in self._windows if handle == hwnd), 0)

    def image(self, pid):
        return self._images.get(pid, "")

    # -- messages --------------------------------------------------------------
    def query(self, hwnd, message, wparam, lparam, deadline_ms=250):
        self.asked.append((hwnd, message, wparam, lparam))
        return self._answers.get((hwnd, message, wparam, lparam))

    def post(self, hwnd, message, wparam, lparam):
        self.posted.append((hwnd, message, wparam, lparam))
        return True

    def block(self, name, size):
        return self._blocks.get(name)

    def level(self, pid):
        return self._levels.get(pid, (False, 0.0))


def vlc_desktop(caption="Old Film - VLC media player", pid=1010, sounding=True, image="vlc"):
    return FakeSurface(windows=[(9001, caption, pid)], images={pid: image},
                       levels={pid: (sounding, 0.31 if sounding else 0.0)})


def aimp_block(album="", artist="منى", date="", file=r"C:\music\track.flac", genre="", title="حكاية"):
    """AIMP's shared block: a header, six u32 lengths, then the six UTF-16 strings."""
    fields = [album, artist, date, file, genre, title]
    header = 64
    head = bytearray(header)
    head[0:4] = header.to_bytes(4, "little")
    for index, text in enumerate(fields):
        head[(10 + index) * 4:(11 + index) * 4] = len(text).to_bytes(4, "little")
    return bytes(head) + b"".join(text.encode("utf-16-le") for text in fields)


# -- the formats the players publish ------------------------------------------
def test_a_winamp_caption_gives_the_track_and_the_artist():
    assert players.parse_winamp_caption("4. Cairo Nights - Blue Nile - Winamp") == ("Blue Nile", "Cairo Nights")
    assert players.parse_winamp_caption("12. Mono - Long Way Home - Winamp [Paused]") == ("Long Way Home", "Mono")


def test_a_winamp_caption_without_an_artist_is_just_a_title():
    assert players.parse_winamp_caption("7. Only A Title - Winamp [Stopped]") == ("Only A Title", "")
    assert players.parse_winamp_caption("Winamp") == ("Winamp", "")


def test_a_file_name_loses_its_folder_and_extension():
    assert players.track_name_from_path(r"D:\video\Old Film.mkv") == "Old Film"
    assert players.track_name_from_path("Blue Nile.flac") == "Blue Nile"
    assert players.track_name_from_path("no extension here") == "no extension here"


def test_aimp_block_gives_the_title_and_the_artist():
    assert players.aimp_fields(aimp_block()) == ("حكاية", "منى")


def test_an_aimp_block_without_a_title_falls_back_to_the_file_name():
    assert players.aimp_fields(aimp_block(title="")) == ("track", "منى")


def test_a_block_that_is_not_aimps_is_refused():
    assert players.aimp_fields(b"") == ("", "")
    assert players.aimp_fields(b"\x00" * 2048) == ("", "")
    assert players.aimp_fields(b"\xff" * 40) == ("", "")


# -- VLC ----------------------------------------------------------------------
def test_vlc_is_read_from_its_caption():
    found = players.FallbackPlayers(vlc_desktop())
    row = found.read()
    assert row["id"] == "player:vlc" and row["app"] == "vlc"
    assert row["title"] == "Old Film"
    assert row["playing"] is True
    assert row["duration"] == 0.0 and row["can_seek"] is False       # VLC 3 publishes no position


def test_vlc_with_silent_audio_is_a_paused_track_not_playing():
    row = players.FallbackPlayers(vlc_desktop(sounding=False)).read()
    assert row is not None and row["playing"] is False


def test_a_caption_that_only_looks_like_vlcs_is_ignored():
    desktop = FakeSurface(windows=[(9001, "Old Film - VLC media player", 7)], images={7: "notepad"})
    assert players.FallbackPlayers(desktop).read() is None


def test_a_vlc_click_is_one_media_key_to_that_window():
    desktop = vlc_desktop()
    found = players.FallbackPlayers(desktop)
    found.read()
    assert found.command("toggle") is True
    handle, message, _wparam, lparam = desktop.posted[-1]
    assert (handle, message) == (9001, players.WM_APPCOMMAND)
    assert lparam >> 16 == players.MEDIA_KEY["toggle"]


def test_a_quiet_passage_stays_playing_and_ten_silent_seconds_do_not():
    hearing = players.Hearing(hold_seconds=10.0)
    desktop = FakeSurface(levels={55: (True, 0.4)})
    assert hearing.audible(desktop, 55, now=200.0) is True
    desktop._levels[55] = (True, 0.0)                       # the quiet bar of the same track
    assert hearing.audible(desktop, 55, now=206.0) is True
    assert hearing.audible(desktop, 55, now=211.0) is False  # ten seconds of nothing is a pause


# -- AIMP ---------------------------------------------------------------------
def test_aimp_reports_state_position_length_and_the_track():
    desktop = FakeSurface(classes={"AIMP2_RemoteInfo": 7001},
                          answers={(7001, players.AIMP_QUERY, players.AIMP_PROPERTY["state"], 0): 2,
                                   (7001, players.AIMP_QUERY, players.AIMP_PROPERTY["position"], 0): 45_500,
                                   (7001, players.AIMP_QUERY, players.AIMP_PROPERTY["duration"], 0): 240_000},
                          blocks={"AIMP2_RemoteInfo": aimp_block()})
    row = players.FallbackPlayers(desktop).read()
    assert row["id"] == "player:aimp" and row["playing"] is True
    assert (row["title"], row["artist"]) == ("حكاية", "منى")
    assert row["position"] == pytest.approx(45.5) and row["duration"] == pytest.approx(240.0)
    assert row["can_seek"] is True


def test_aimp_that_is_stopped_shows_nothing():
    desktop = FakeSurface(classes={"AIMP2_RemoteInfo": 7001},
                          answers={(7001, players.AIMP_QUERY, players.AIMP_PROPERTY["state"], 0): 0})
    assert players.FallbackPlayers(desktop).read() is None


def test_aimp_takes_its_own_command_message():
    desktop = FakeSurface(classes={"AIMP2_RemoteInfo": 7001},
                          answers={(7001, players.AIMP_QUERY, players.AIMP_PROPERTY["state"], 0): 2},
                          blocks={"AIMP2_RemoteInfo": aimp_block()})
    found = players.FallbackPlayers(desktop)
    found.read()
    found.command("toggle")
    assert desktop.posted[-1] == (7001, players.AIMP_ACTION, players.AIMP_COMMAND_ID["toggle"], 0)


# -- Winamp and MPC-HC -------------------------------------------------------
def test_winamp_reports_its_state_and_takes_a_menu_command():
    desktop = FakeSurface(windows=[(8001, "3. Mono - Long Way Home - Winamp", 66)], images={66: "winamp"},
                          classes={"Winamp v1.7": 8001},
                          answers={(8001, players.WM_USER, 0, players.WINAMP_STATE_QUERY): 1,
                                   (8001, players.WM_USER, 0, players.WINAMP_TIME_QUERY): 61_000,
                                   (8001, players.WM_USER, 1, players.WINAMP_TIME_QUERY): 205})
    found = players.FallbackPlayers(desktop)
    row = found.read()
    assert (row["title"], row["artist"], row["playing"]) == ("Long Way Home", "Mono", True)
    found.command("next")
    assert desktop.posted[-1] == (8001, players.WM_COMMAND, players.WINAMP_MENU_ID["next"], 0)


def test_mpc_reports_the_file_and_plays_while_it_is_heard():
    desktop = FakeSurface(windows=[(6001, r"C:\films\Old Film.mkv - MPC-HC", 44)], images={44: "mpc-hc64"},
                          classes={"MediaPlayerClassicW": 6001}, levels={44: (True, 0.2)})
    row = players.FallbackPlayers(desktop).read()
    assert row["id"] == "player:mpc" and row["title"] == "Old Film" and row["playing"] is True


def test_mpc_with_nothing_open_shows_nothing():
    desktop = FakeSurface(windows=[(6001, "Media Player Classic Home Cinema", 44)], images={44: "mpc-hc64"},
                          classes={"MediaPlayerClassicW": 6001})
    assert players.FallbackPlayers(desktop).read() is None


# -- the ladder ---------------------------------------------------------------
def test_nothing_running_is_reported_for_each_player():
    found = players.FallbackPlayers(FakeSurface())
    assert found.read() is None
    report = "\n".join(found.describe())
    for label in ("VLC", "AIMP", "Winamp", "MPC-HC"):
        assert label in report


def test_a_player_that_trips_does_not_end_the_ladder():
    class Fragile(FakeSurface):
        def windows(self):
            raise OSError("EnumWindows failed")

    desktop = Fragile(classes={"AIMP2_RemoteInfo": 7001},
                      answers={(7001, players.AIMP_QUERY, players.AIMP_PROPERTY["state"], 0): 2},
                      blocks={"AIMP2_RemoteInfo": aimp_block()})
    row = players.FallbackPlayers(desktop).read()
    assert row is not None and row["id"] == "player:aimp"


def test_a_playing_player_wins_over_a_paused_one():
    desktop = FakeSurface(windows=[(6001, r"C:\films\Old Film.mkv - MPC-HC", 44),
                                   (9001, "Old Film - VLC media player", 1010)],
                          images={44: "mpc-hc64", 1010: "vlc"},
                          classes={"MediaPlayerClassicW": 6001},
                          levels={44: (False, 0.0), 1010: (True, 0.4)})
    row = players.FallbackPlayers(desktop).read()
    assert row["id"] == "player:vlc" and row["playing"] is True
