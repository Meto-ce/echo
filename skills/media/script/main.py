"""Media skill: the player in the open notch, the words of the track, and the
transport clicks.

The words come from LRCLIB through ``lyrics.py`` next to this file. Nothing in
here waits for the network: the lookup runs on its own thread and this file
only reads the state it published. With no lyrics the player is exactly what it
was before - the lyrics button is the only new thing on screen.
"""
from __future__ import annotations

import importlib.util
import json
import math
import sys
import time
from pathlib import Path

from echo import apps
from echo.canvas import fade, fit_text, icon as draw_icon, measure_text, rtl
from echo.media import live_position
from echo.ui import UI, Note, ago

HERE = Path(__file__).resolve().parent
HISTORY = 25
NOW = 14.5           # the line being sung, in the open panel
SIDE = 10.5          # the lines around it
NOW_STEP = 19.0
SIDE_STEP = 17.0


def _module(name: str):
    """A helper file next to this one; one skill cannot import another."""
    full = f"echo_skill_media_{name}"
    spec = importlib.util.spec_from_file_location(full, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


lyrics_module = _module("lyrics")


def _clock(seconds) -> str:
    total = int(max(0.0, float(seconds or 0.0)))
    if total >= 3600:
        return f"{total // 3600}:{(total % 3600) // 60:02d}:{total % 60:02d}"
    return f"{total // 60}:{total % 60:02d}"


def _align(text: str) -> str:
    """Arabic and Hebrew read from the right, so they are laid out from there."""
    return "right" if rtl(text) else "left"


def create(ctx):
    return Skill(ctx)


class Skill:
    def __init__(self, ctx) -> None:
        self._bar = (0.0, 0.0)
        self.show_history = False
        self.show_lyrics = False
        self.scroll = 0                     # plain lyrics: which line the view starts at
        self.message = Note()
        self._clock = 0.0
        self.history = []
        self._ctx = ctx
        self.prefs = self._read_prefs(ctx)
        self.lyrics = lyrics_module.Lyrics(self._lyrics_dir(ctx))
        try:
            stored = json.loads(self._path(ctx).read_text(encoding="utf-8"))
            if isinstance(stored, list):
                self.history = [t for t in stored if isinstance(t, dict) and t.get("title")][:HISTORY]
        except (OSError, ValueError):
            pass

    # -- files this skill keeps --------------------------------------------
    @staticmethod
    def _path(ctx):
        return ctx.notch.data_dir / "media-history.json"

    @staticmethod
    def _prefs_path(ctx):
        return ctx.notch.data_dir / "media-lyrics.json"

    @staticmethod
    def _lyrics_dir(ctx):
        return ctx.notch.data_dir / "lyrics"

    def _read_prefs(self, ctx) -> dict:
        prefs = {"notch": True}
        try:
            stored = json.loads(self._prefs_path(ctx).read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                prefs["notch"] = bool(stored.get("notch", True))
        except (OSError, ValueError):
            pass
        return prefs

    def _save_prefs(self, ctx) -> None:
        try:
            path = self._prefs_path(ctx)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.prefs), encoding="utf-8")
        except OSError:
            pass

    # -- text, measured with the font the host actually draws with ---------
    @property
    def family(self) -> str:
        # The host names its font family in the init message, after skills load.
        return str(getattr(self._ctx.notch, "font_name", "") or "Segoe UI")

    def _measure(self, text, size: float, bold: bool = False) -> float:
        return measure_text(text, size, bold, 1.0, self.family)

    def _fit(self, text, width: float, size: float, bold: bool = False) -> str:
        return fit_text(text, width, size, bold, self.family)

    def _wrap(self, text, width: float, size: float, bold: bool = False,
              limit: int = 0) -> list:
        """Break text into rows that fit, so nothing is cut behind a letter.

        Paragraph breaks survive as empty rows: a verse change is part of the
        words, not noise.
        """
        rows = []
        for paragraph in str(text or "").replace("\r", "").split("\n"):
            line = ""
            for word in paragraph.split():
                candidate = f"{line} {word}" if line else word
                if not line or self._measure(candidate, size, bold) <= width:
                    line = candidate
                else:
                    rows.append(line)
                    line = word
            if line:
                rows.append(line)
            elif rows:
                rows.append("")
        while rows and not rows[-1]:
            rows.pop()
        if limit and len(rows) > limit:
            rows = rows[:limit]
        return rows

    # -- following the player ----------------------------------------------
    def tick(self, ctx, dt: float) -> None:
        now = ctx.media.snapshot()
        # Cheap: the track key is a string compare and the line is a binary
        # search, so this is safe to run every frame.
        self.lyrics.follow(now, live_position(now))
        self._clock += dt
        if self._clock < 2.0:
            return
        self._clock = 0.0
        self.remember(ctx, now)

    def remember(self, ctx, now=None) -> None:
        """Note down the track that is playing, once."""
        now = ctx.media.snapshot() if now is None else now
        title = str(now.get("title") or "").strip()
        if not (now.get("has_session") and now.get("playing") and title):
            return
        artist = str(now.get("artist") or "")
        if self.history and (self.history[0]["title"], self.history[0].get("artist")) == (title, artist):
            return
        self.history = [t for t in self.history
                        if (t["title"], t.get("artist")) != (title, artist)]
        self.history.insert(0, {"title": title, "artist": artist, "time": int(time.time())})
        self.history = self.history[:HISTORY]
        try:
            path = self._path(ctx)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.history, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _line(track: dict) -> str:
        return " - ".join(p for p in (track.get("artist"), track.get("title")) if p)

    def _copy(self, text: str) -> None:
        if text and apps._set_clipboard(text):
            self.message.say("Copied")
        else:
            self.message.say("Nothing to copy")

    # -- the closed notch asks for one line --------------------------------
    def caption(self, ctx) -> str:
        """The line the closed notch shows under the player; "" for none."""
        if not self.prefs.get("notch", True):
            return ""
        return self.lyrics.caption()

    def state(self, ctx) -> dict:
        now = ctx.media.snapshot()
        status = getattr(ctx.media, "status", "ready")
        if not now.get("has_session"):
            if status == "installing":
                title, subtitle = "Preparing media support", "One-time install, a few seconds"
            elif status == "failed":
                title, subtitle = "Media support isn't installed", "Click here to try again"
            else:
                title, subtitle = "Nothing playing", "Press play to resume your last player"
            return {"live": False, "title": title, "subtitle": subtitle, "media_status": status,
                    "app": "", "art": "", "playing": False, "progress": 0.0,
                    "position": "0:00", "duration": "0:00", "play_icon": "play",
                    "seconds": 0.0, "can_seek": False}

        duration = float(now.get("duration") or 0.0)
        position = live_position(now)
        subtitle = " \u00b7 ".join(p for p in (now.get("artist"), now.get("album")) if p)
        return {
            "live": True,
            "media_status": "ready",
            "title": now.get("title") or "Unknown track",
            "subtitle": subtitle or now.get("app") or "",
            "app": now.get("app") or "",
            "art": now.get("art") or "",
            "playing": bool(now.get("playing")),
            "progress": min(1.0, position / duration) if duration > 0 else 0.0,
            "position": _clock(position),
            "duration": _clock(duration) if duration else "--:--",
            "play_icon": "pause" if now.get("playing") else "play",
            "seconds": duration,
            "can_seek": bool(now.get("can_seek")),
        }

    # -- the player, drawn by hand so it can be laid out properly ---------
    def draw(self, ctx, canvas, box) -> bool:
        theme = ctx.theme
        data = self.state(ctx)
        notch = ctx.notch
        accent = theme.color("accent")
        accent_alt = theme.color("accent_alt")
        text = theme.color("text")
        muted = theme.color("muted")
        line = theme.color("line")
        x, y, w, h = box.x, box.y, box.w, box.h

        # Laid out from the bottom up so it fits every panel height.
        controls_y = y + h - 22.0
        time_y = controls_y - 40.0
        bar_y = time_y - 9.0
        art = max(44.0, min(92.0, bar_y - y - 14.0))

        arrive = notch.track_anim.value
        slide = (1.0 - arrive) * 16.0
        ui = UI(ctx, canvas, "media")

        if self.show_history:
            self._draw_history(ui, x, y, w, controls_y - 26.0)
            self._draw_controls(ui, data, x, w, controls_y)
            return True

        if self.show_lyrics:
            self._draw_lyrics(ui, data, x, y, w, bar_y - 4.0)
        else:
            # cover: the real artwork when the player provides it
            canvas.grad(x, y + 2, art, art, 14, accent, accent_alt, 130)
            cx, cy = x + art / 2, y + 2 + art / 2
            if data["media_status"] == "installing":
                for step in range(3):
                    angle = ctx.now * 2.6 + step * 2.0944
                    canvas.circle(cx + math.cos(angle) * art * 0.20,
                                  cy + math.sin(angle) * art * 0.20,
                                  3.2, fade("#ffffff", 0.35 + 0.2 * step))
            else:
                draw_icon(canvas, "media", cx, cy, art * 0.42,
                          fade("#ffffff", 0.92 if data["live"] else 0.45))
            if data["art"]:
                canvas.image(data["art"], x, y + 2, art, art, 14, arrive)

            column = x + art + 16
            width = w - art - 16 - 44
            notch.marquee(canvas, data["title"], column + slide, y + 8, width - slide, 24, 16,
                          fade(text, 0.3 + 0.7 * arrive), True)
            canvas.text(data["subtitle"], column + slide, y + 34, width - slide, 18, 11.5,
                        fade(muted, 0.3 + 0.7 * arrive))
            if data["app"] and art >= 60:
                canvas.text(data["app"], column, y + 54, width, 16, 9.5, fade(accent, 0.9))
            notch.equalizer(canvas, x + w - 28, y + 20,
                            fade(accent, 1.0 if data["playing"] else 0.45), height=18.0, bars=5)

        # progress
        filled = max(0.0, min(1.0, data["progress"]))
        hot = data["can_seek"] and notch.hot("media.seek")
        thick = 6.0 if hot else 4.0
        canvas.rrect(x, bar_y + 2 - thick / 2, w, thick, thick / 2, line)
        if filled > 0:
            canvas.rrect(x, bar_y + 2 - thick / 2, max(thick, w * filled), thick, thick / 2, accent)
            canvas.circle(x + w * filled, bar_y + 2, 7.0 if hot else 4.5, accent)
        if data["can_seek"]:
            canvas.hit("seek", x, bar_y - 9, w, 20)
        self._bar = (x, w)

        if data["media_status"] == "failed":
            canvas.text("Click to retry", x, time_y, w, 14, 9.5, accent, "left", True)
            canvas.hit("install", x, time_y - 4, 120, 22)
        else:
            canvas.text(data["position"], x, time_y, 80, 14, 9.5, muted)
            canvas.text(data["duration"], x + w - 80, time_y, 80, 14, 9.5, muted, "right")

        if self.message.text:
            canvas.text(self.message.text, x + 90, time_y, w - 180, 14, 9.5, accent, "center")
        self._draw_controls(ui, data, x, w, controls_y)
        return True

    # -- the words, in the open panel --------------------------------------
    def _draw_lyrics(self, ui, data, x, y, w, bottom) -> None:
        """What is being sung, what came before it and what comes next."""
        canvas = ui.canvas
        accent, text, muted = ui.accent, ui.text_color, ui.muted
        lyrics = self.lyrics

        canvas.grad(x, y + 2, 24, 24, 7, accent, ui.accent_alt, 130)
        draw_icon(canvas, "music", x + 12, y + 14, 13, fade("#ffffff", 0.92))
        room = w - 36.0 - 80.0
        heading = data["title"] or "Nothing playing"
        # The cover is on the left, so the title reads from it, the way the
        # player's own title does; only the sung lines follow their language.
        ui.label(self._fit(heading, room, 11.5, True), x + 32, y + 1, room, 15, 11.5, text,
                 "left", True, cut=False)
        ui.label(self._fit(data["subtitle"], room, 9), x + 32, y + 15, room, 13, 9, muted,
                 cut=False)
        on = bool(self.prefs.get("notch", True))
        ui.button("notchlyrics", x + w - 76, y + 3, 76, 22, "In notch",
                  icon="check" if on else "", kind="soft" if on else "ghost",
                  radius=11, size=9)

        top = y + 32.0
        height = max(24.0, bottom - top)
        state = lyrics.state
        if state == lyrics_module.READY:
            self._draw_synced(ui, x, top, w, height)
            if lyrics.source:
                ui.label(lyrics.source, x + w - 80, bottom - 11, 80, 11, 8,
                         fade(muted, 0.55), "right")
        elif state == lyrics_module.PLAIN:
            self._draw_plain(ui, x, top, w, height)
        elif state == lyrics_module.LOADING:
            self._draw_note(ui, x, top, w, height, "Looking for the words",
                            "lrclib.net", icon="sync")
        elif state == lyrics_module.INSTRUMENTAL:
            self._draw_note(ui, x, top, w, height, "Instrumental",
                            "This track has no words")
        elif state == lyrics_module.OFFLINE:
            self._draw_note(ui, x, top, w, height, "Lyrics need the internet",
                            "The player works without them", retry=True)
        elif state == lyrics_module.NONE:
            self._draw_note(ui, x, top, w, height, "No lyrics for this track",
                            "lrclib.net has nothing for it", retry=True)
        else:
            self._draw_note(ui, x, top, w, height, "Nothing playing",
                            "Press play and the words follow")

    def _draw_synced(self, ui, x, y, w, h) -> None:
        canvas = ui.canvas
        before, current, after = self.lyrics.around()
        accent, muted = ui.accent, ui.muted
        rows = self._wrap(current, w, NOW, True, 2) if current else []
        block = len(rows) * NOW_STEP + (SIDE_STEP if before else 0) + (SIDE_STEP if after else 0)
        top = y + max(0.0, (h - block) / 2.0)
        if before:
            ui.label(self._fit(before, w, SIDE), x, top, w, 16, SIDE,
                     fade(muted, 0.7), _align(before))
            top += SIDE_STEP
        for row in rows:
            canvas.text(row, x, top, w, NOW_STEP, NOW, accent, _align(row), True)
            top += NOW_STEP
        if after:
            ui.label(self._fit(after, w, SIDE), x, top, w, 16, SIDE,
                     fade(muted, 0.65), _align(after))

    def _draw_plain(self, ui, x, y, w, h) -> None:
        """Words nobody timed: they scroll with the wheel, and claim no sync."""
        text = self.lyrics.plain
        muted = ui.muted
        ui.label("Not timed for this track", x, y, w, 13, 8.5, fade(muted, 0.75))
        rows = self._wrap(text, w, 11, False)
        visible = max(1, int((h - 18.0) // 16.0))
        self.scroll = max(0, min(self.scroll, max(0, len(rows) - visible)))
        for index, row in enumerate(rows[self.scroll:self.scroll + visible]):
            if not row:
                continue                       # a verse break is a gap, not a row
            ui.label(row, x, y + 18.0 + index * 16.0, w, 15, 11,
                     ui.text_color if index == 0 else fade(ui.text_color, 0.82),
                     _align(row))
        if len(rows) > visible:
            ui.label(f"{self.scroll + 1} / {len(rows)}", x + w - 70, y, 70, 12, 8,
                     fade(muted, 0.7), "right")

    def _draw_note(self, ui, x, y, w, h, title, hint="", icon="note", retry=False) -> None:
        """The honest empty states: why there are no words, and a way to ask again."""
        canvas = ui.canvas
        accent, text, muted = ui.accent, ui.text_color, ui.muted
        # Measured, so a short panel drops the mark instead of pushing the
        # button down through the progress bar.
        mark = 30.0 if h >= 88.0 else 0.0
        block = mark + 18.0 + (15.0 if hint else 0.0) + (24.0 if retry else 0.0)
        top = y + max(0.0, (h - block) / 2.0)
        if mark:
            canvas.circle(x + w / 2, top + 15, 15, fade(accent, 0.16))
            draw_icon(canvas, icon, x + w / 2, top + 15, 15, accent)
            top += mark
        ui.label(title, x + 10, top, w - 20, 17, 12, text, "center", True)
        top += 18.0
        if hint:
            ui.label(hint, x + 10, top, w - 20, 14, 9, muted, "center")
            top += 15.0
        if retry:
            ui.button("lyricretry", x + w / 2 - 44, top + 2, 88, 20, "Try again",
                      kind="soft", radius=10, size=9)

    # -- the controls under both views -------------------------------------
    def _draw_controls(self, ui, data, x, w, controls_y) -> None:
        canvas, ctx = ui.canvas, ui.ctx
        accent, text, line = ui.accent, ui.text_color, ui.line
        centre = x + w / 2
        for offset, ident in ((-58.0, "prev"), (58.0, "next")):
            cx = centre + offset
            canvas.circle(cx, controls_y, 17.0, fade(line, 0.85))
            draw_icon(canvas, ident, cx, controls_y, 15, text)
            canvas.hit(ident, cx - 17, controls_y - 17, 34, 34)
        if data["playing"]:
            pulse = (ctx.now * 0.8) % 1.0
            canvas.ring(centre, controls_y, 22.0 + 7.0 * pulse, fade(accent, 0.35 * (1 - pulse)), 1.5)
        canvas.circle(centre, controls_y, 22.0, accent)
        draw_icon(canvas, data["play_icon"], centre, controls_y, 18, ui.on_accent)
        canvas.hit("playpause", centre - 22, controls_y - 22, 44, 44)

        top = controls_y - 13
        for index, (ident, icon) in enumerate((("quieter", "minus"), ("mute", "volume"),
                                               ("louder", "plus"))):
            ui.button(ident, x + index * 30, top, 26, 26, icon=icon, kind="ghost", radius=13)
        ui.button("lyrics", x + 90, top, 26, 26, icon="note",
                  kind="primary" if self.show_lyrics else "ghost", radius=13)
        right = x + w - 116
        ui.button("back10", right, top, 26, 26, "-10", kind="ghost", radius=13, size=9.5)
        ui.button("forward10", right + 30, top, 26, 26, "+10", kind="ghost", radius=13, size=9.5)
        ui.button("copy", right + 60, top, 26, 26, icon="copy", kind="ghost", radius=13)
        ui.button("history", right + 90, top, 26, 26, icon="clock",
                  kind="primary" if self.show_history else "ghost", radius=13)

    def _draw_history(self, ui, x, y, w, bottom) -> None:
        ui.label("Recently played", x, y, w - 120, 18, 12.5, ui.text_color, "left", True)
        if self.message.text:
            ui.label(self.message.text, x + w - 120, y + 2, 120, 14, 9.5, ui.accent, "right")
        if not self.history:
            ui.empty(x, y + 24, w, max(60.0, bottom - y - 24), "clock", "No tracks yet",
                     "Songs you play show up here")
            return
        rows = max(1, int((bottom - y - 22) // 25))
        for index, track in enumerate(self.history[:rows]):
            top = y + 22 + index * 25
            ui.card(x, top, w, 22, f"track:{index}", radius=7)
            ui.icon("music", x + 13, top + 11, 11, ui.accent)
            ui.label(track["title"], x + 26, top + 3, w * 0.52, 16, 10.5)
            ui.label(track.get("artist", ""), x + 34 + w * 0.52, top + 3, w * 0.48 - 80, 16, 9.5,
                     ui.muted)
            ui.label(ago(track.get("time")), x + w - 40, top + 4, 32, 14, 9, ui.muted, "right")

    # -- the wheel scrolls untimed words -----------------------------------
    def wheel(self, ctx, direction: int) -> bool:
        if not self.show_lyrics or self.lyrics.state != lyrics_module.PLAIN:
            return False
        self.scroll = max(0, self.scroll + (2 if direction > 0 else -2))
        return True

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        if ident in ("quieter", "louder"):
            ctx.system.volume_step(1 if ident == "louder" else -1)
            return True
        if ident == "mute":
            ctx.system.toggle_mute()
            return True
        if ident in ("back10", "forward10"):
            now = ctx.media.snapshot()
            duration = float(now.get("duration") or 0.0)
            if not now.get("can_seek") or duration <= 0:
                self.message.say("This player cannot seek")
                return True
            target = live_position(now) + (10.0 if ident == "forward10" else -10.0)
            return ctx.media.command(f"seek:{max(0.0, min(duration - 1.0, target))}")
        if ident == "history":
            self.show_history = not self.show_history
            if self.show_history:
                self.show_lyrics = False
                self.remember(ctx)
            return True
        if ident == "lyrics":
            self.show_lyrics = not self.show_lyrics
            if self.show_lyrics:
                self.show_history = False
                self.scroll = 0
                now = ctx.media.snapshot()
                if self.lyrics.state in (lyrics_module.NONE, lyrics_module.OFFLINE):
                    self.lyrics.retry(now)
                self.lyrics.follow(now, live_position(now))
            return True
        if ident == "notchlyrics":
            self.prefs["notch"] = not bool(self.prefs.get("notch", True))
            self._save_prefs(ctx)
            return True
        if ident == "lyricretry":
            now = ctx.media.snapshot()
            self.lyrics.retry(now)
            self.lyrics.follow(now, live_position(now))
            return True
        if ident == "copy":
            now = ctx.media.snapshot()
            self._copy(self._line(now) if now.get("has_session") else "")
            return True
        if ident.startswith("track:"):
            index = int(ident.split(":", 1)[1])
            if 0 <= index < len(self.history):
                self._copy(self._line(self.history[index]))
            return True
        if ident == "install":
            return bool(ctx.media.install())
        if ident in ("playpause", "next", "prev"):
            return ctx.media.command(ident)
        if ident == "seek":
            start, width = self._bar
            duration = float(ctx.media.snapshot().get("duration") or 0.0)
            if width <= 0 or duration <= 0:
                return False
            fraction = max(0.0, min(1.0, (x - start) / width))
            return ctx.media.command(f"seek:{fraction * duration}")
        return False
