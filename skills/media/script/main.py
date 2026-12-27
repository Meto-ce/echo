"""Media skill: the player in the open notch and the transport clicks."""
from __future__ import annotations

import json
import math
import time

from echo import apps
from echo.canvas import fade, icon as draw_icon
from echo.media import live_position
from echo.ui import UI, Note, ago

HISTORY = 25


def _clock(seconds) -> str:
    total = int(max(0.0, float(seconds or 0.0)))
    if total >= 3600:
        return f"{total // 3600}:{(total % 3600) // 60:02d}:{total % 60:02d}"
    return f"{total // 60}:{total % 60:02d}"


def create(ctx):
    return Skill(ctx)


class Skill:
    def __init__(self, ctx) -> None:
        self._bar = (0.0, 0.0)
        self.show_history = False
        self.message = Note()
        self._clock = 0.0
        self.history = []
        try:
            stored = json.loads(self._path(ctx).read_text(encoding="utf-8"))
            if isinstance(stored, list):
                self.history = [t for t in stored if isinstance(t, dict) and t.get("title")][:HISTORY]
        except (OSError, ValueError):
            pass

    # -- recently played ----------------------------------------------------
    @staticmethod
    def _path(ctx):
        return ctx.notch.data_dir / "media-history.json"

    def tick(self, ctx, dt: float) -> None:
        self._clock += dt
        if self._clock < 2.0:
            return
        self._clock = 0.0
        self.remember(ctx)

    def remember(self, ctx) -> None:
        """Note down the track that is playing, once."""
        now = ctx.media.snapshot()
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
        notch.equalizer(canvas, x + w - 28, y + 20, fade(accent, 1.0 if data["playing"] else 0.45),
                        height=18.0, bars=5)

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
                self.remember(ctx)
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
