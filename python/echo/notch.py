"""The notch itself: geometry, motion, satellites, tabs and the settings window."""
from __future__ import annotations

import math
import os
import queue
import sys
import time
from pathlib import Path

from . import __version__ as VERSION
from . import panel, presence
from .canvas import (Canvas, app_icon, cut_words, fade, icon as draw_icon, measure_text,
                     mix, rtl, text_width)
from .commands import CommandRouter
from .hands import Hands
from .reach import Reach
from .chain import Chain
from .planner import Planner
from .voiceloop import VoiceLoop
from .media import Media, live_position
from .notifications import NotificationCentre
from . import apps, winnotify
from .settings import DEFAULTS, NUMBERS, Settings
from .skillstore import (SkillUpdates, export_package, install_package,
                         looks_like_skill, read_package)
from .skills import create_template, discover
from .skillsettings import SkillSettings, SkillSettingsView
from .system import SystemProbe
from .theme import Theme, load_themes
from .view import Box, measure as measure_view, render as render_view
from .win import IS_WINDOWS

# The overlay window is a fixed canvas and the notch is drawn inside it, so
# growing and shrinking never resizes a window - that is what keeps it smooth.
CANVAS_W = 900
CANVAS_H = 680

TOAST_WIDTH = 340.0          # and how wide, so a message has room to be read
TOAST_HEIGHT = 46.0        # how much taller the closed notch gets for a notification
CAPTION_HEIGHT = 26.0      # the lyric row under the player: text, air, and the bar
CAPTION_SIZE = 12.5        # a step larger than the title, so the line reads first
CAPTION_TEXT_PAD = 14.0    # inside the row, so the line never touches the edge
CAPTION_FADE = 22.0        # how wide the soft ends are when a line runs out of room
CAPTION_INSET = 10.0       # keeps a masked end inside the notch's bottom corner

MOTIONS = {
    "smooth": (0.44, 0.86),
    "snappy": (0.30, 0.78),
    "bouncy": (0.42, 0.58),
    "reduced": (0.14, 1.0),        # near-instant, never overshoots
}
THEME_FADE = 0.28             # seconds to cross-fade from one theme to another

ARABIC_DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
ARABIC_MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس",
                 "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")
ENGLISH_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ENGLISH_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct",
                  "Nov", "Dec")

ACCENTS = ("#0A84FF", "#5E5CE6", "#A855F7", "#EC4899", "#F43F5E", "#F97316",
           "#F59E0B", "#34D399", "#14B8A6", "#22D3EE")


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


class Spring:
    """Frame-rate independent spring: stable at any dt, never a linear tween."""

    __slots__ = ("value", "target", "velocity")

    def __init__(self, value: float = 0.0) -> None:
        self.value = self.target = value
        self.velocity = 0.0

    def snap(self, value: float) -> None:
        self.value = self.target = value
        self.velocity = 0.0

    def step(self, dt: float, response: float, damping: float) -> None:
        if dt <= 0.0:
            return
        omega = 6.2831853 / max(response, 0.05)
        remaining = min(dt, 0.1)
        while remaining > 0.0:
            step = min(remaining, 1.0 / 240.0)
            self.velocity += (omega * omega * (self.target - self.value)
                              - 2.0 * damping * omega * self.velocity) * step
            self.value += self.velocity * step
            remaining -= step
        if self.settled():
            self.snap(self.target)

    def settled(self) -> bool:
        # Tight enough that the snap to target is invisible: 0.02 of the opening
        # is a 6px jump at the end of the animation, which reads as a pop.
        return abs(self.target - self.value) < 0.004 and abs(self.velocity) < 0.12


class Satellite:
    """A round badge that pops out beside the notch, in the notch's own colours."""

    __slots__ = ("icon", "tab", "age", "ttl", "size", "alpha")

    def __init__(self, icon: str = "circle", tab: str = "", ttl: float = 2.6) -> None:
        self.icon = icon
        self.tab = tab
        self.age = 0.0
        self.ttl = ttl
        self.size = Spring(0.0)
        self.alpha = Spring(0.0)
        self.size.target = 1.0
        self.alpha.target = 1.0

    def update(self, dt: float) -> None:
        self.age += dt
        if self.age > self.ttl - 0.4:
            self.size.target = 0.0
            self.alpha.target = 0.0
        self.size.step(dt, 0.34, 0.72)
        self.alpha.step(dt, 0.26, 0.92)

    @property
    def alive(self) -> bool:
        return self.age < self.ttl

    @property
    def visible(self) -> bool:
        return self.alpha.value > 0.04

    def draw(self, canvas: Canvas, cx: float, cy: float, radius: float, theme) -> None:
        alpha = _clamp(self.alpha.value)
        if alpha <= 0.01:
            return
        grow = _clamp(self.size.value)
        r = radius * (0.55 + 0.45 * grow)
        canvas.shadow(cx - r + 2, cy - r + 4, r * 2 - 4, r * 2 - 4, r,
                      fade("#000000", 0.55 * alpha), 18)
        canvas.circle(cx, cy, r, fade(theme.color("bg"), 0.99 * alpha))
        canvas.ring(cx, cy, max(1.0, r - 0.5), fade(theme.color("rim"), alpha), 1.0)
        draw_icon(canvas, self.icon, cx, cy, r * 0.86, fade(theme.color("accent"), alpha))


class Context:
    """Everything a skill is allowed to touch."""

    def __init__(self, notch: "Notch") -> None:
        self.notch = notch

    @property
    def settings(self) -> Settings:
        return self.notch.settings

    @property
    def theme(self) -> Theme:
        return self.notch.theme

    @property
    def media(self) -> Media:
        return self.notch.media

    @property
    def system(self) -> SystemProbe:
        return self.notch.system

    @property
    def notifications(self) -> NotificationCentre:
        return self.notch.notifications

    @property
    def now(self) -> float:
        return self.notch.time

    @property
    def root(self):
        return self.notch.root

    @property
    def commands(self) -> "CommandRouter":
        """The command router: what he typed, what may run, what it ran."""
        return self.notch.commands

    # -- windows notifications -------------------------------------------
    def watch_windows_notifications(self) -> None:
        """Delegate lifecycle management to the owning notch."""
        self.notch.watch_windows_notifications()

    def on_windows_notification(self, item: dict) -> None:
        """Thread-safe notification handoff through the owning notch."""
        self.notch.on_windows_notification(item)

    def badge(self, icon: str = "circle", tab: str = "") -> None:
        self.notch.badge(icon, tab)

    def skill(self, skill_id: str):
        """Another skill's live object, so skills can use each other."""
        skill = self.notch.by_id.get(str(skill_id))
        if skill is None or not skill.enabled:
            return None
        return skill.instance

    def skill_settings(self, skill_id: str) -> SkillSettingsView:
        """The settings the user chose for one skill."""
        return SkillSettingsView(self.notch.skill_settings, str(skill_id))

    def skill_defaults(self, skill_id: str) -> dict:
        """What that skill's settings.json says each field starts at."""
        skill = self.notch.by_id.get(str(skill_id))
        return dict(getattr(skill, "setting_defaults", {}) or {})

    def open_skill(self, skill_id: str) -> None:
        self.notch.select(skill_id)

    def close(self) -> None:
        self.notch.set_open(False)

    def notify(self, title: str, body: str = "", icon: str = "circle", tab: str = "",
               actions=None) -> None:
        self.notch.notify(title, body, icon, tab, actions)

    def log(self, message: str) -> None:
        self.notch.log(str(message))


class Notch:
    def __init__(self, root, data_dir=None, auto_install: bool = True) -> None:
        self.root = root
        self.data_dir = Path(data_dir or os.environ.get("ECHO_DATA") or root / "data")
        if os.environ.get("ECHO_DATA"):
            auto_install = False          # tests never touch pip
        self.auto_install = auto_install
        self.version = VERSION
        self.settings = Settings(self.data_dir / "settings.json")
        self.notifications = NotificationCentre(self.data_dir)
        self.win_reader = None
        self._windows_inbox = queue.SimpleQueue()
        self.themes = load_themes(root / "themes", self.data_dir / "themes")
        self.theme = self._theme_to = self._theme_from = self._current_theme()
        self._theme_mix = 1.0
        self.media = Media(data_dir=self.data_dir, auto_install=auto_install)
        self.system = SystemProbe()
        self.system.sample()
        self.ctx = Context(self)
        self.commands = CommandRouter(self)
        self.hands = Hands(self)          # Instinct's hands on this machine
        self.reach = Reach(self)          # echo reaching Instinct, on a leash
        self.planner = Planner(self)      # plans made and run offline
        self.chain = Chain(self)          # who answers when Instinct does not
        self.voiceloop = VoiceLoop(self)  # words heard with the notch closed
        self.all_skills = []
        self.skills = []
        self.by_id = {}
        self.tabs = []
        self.active = str(self.settings.get("start_tab", "media"))
        self.skill_settings = SkillSettings(self.data_dir / "skill-settings.json")
        self.skill_settings_open = ""      # the skill whose settings page is showing
        self.skill_updates = None          # per-skill updates, made with the skills
        self.pending_skill = None          # a skill zip dropped, waiting for a click
        self._reload_pending = False
        self.load_skills()

        self.env = {"full": "none", "process": "", "autostart": False, "monitors": 1}
        self.presence = presence.decide(self.settings, self.env)
        self.last_fullscreen = ""
        self.outbox = []                    # requests for the host
        # -- text input: the host owns the keyboard while a field is focused
        self.typing = False
        self.field_id = ""
        self.field_values = {}
        self.drag_payload = {}              # hit id -> file to drag out
        self.press = None                   # (ident, x, y) while a button is down
        self.field_caret = 0
        self.field_submit = None
        self.settings_page = "general"
        self.theme_page = 0
        self.skill_page = 0
        self.hover_since = 0.0

        self.open = False
        self.pinned = False
        self.settings_open = False
        self.hovering = False
        self.hover = ""
        self.pointer_at = None
        self._hits = []
        self._dt = 0.0
        self.time = 0.0
        self.scale = 1.0                   # set from the host's init
        self.font_name = "Segoe UI"        # and the family it draws with
        self.idle = 0.0
        self.blink = 0.0
        self.next_blink = 3.0
        self.satellites = []
        self.bias = Spring(0.0)
        self.bias_target = 0.0
        self.alert = 0.0
        self.wanted_fps = 60
        self._last_media = None
        self._wave_phase = 0.0
        self.accents = ACCENTS

        collapsed_w = self.collapsed_w
        collapsed_h = self.collapsed_h
        self.w = collapsed_w
        self.h = collapsed_h

        # One spring drives the whole opening, and the target size follows on its
        # own: two independent size springs stretch the shape unevenly, which is
        # what made the animation look rubbery.
        self.progress = Spring(0.0)
        self.dim_w = Spring(collapsed_w)
        self.dim_h = Spring(collapsed_h)
        self.panel_anim = Spring(0.0)
        self.tab_anim = Spring(1.0)
        self.peek = Spring(0.0)
        self.springs: dict[str, Spring] = {}

        # motion that reacts to what you do
        self.hover_alpha = Spring(0.0)
        self.hover_rect = [Spring(0.0) for _ in range(4)]
        self.controls = Spring(0.0)        # transport buttons in the closed pill
        self.tab_slide = Spring(0.0)       # the marker under the active tab
        self.track_anim = Spring(1.0)      # new track sliding in
        self.energy = Spring(0.0)          # how lively the equalizer is
        self.tab_direction = 1.0
        self.ripples = []                  # [x, y, age, (rect)]
        self.flash = ("", 0.0)             # short message in the closed pill
        self.toast = None                  # a notification, shown in the notch itself
        self.toasts = []                   # the ones waiting behind it
        self.toast_anim = Spring(0.0)
        self.caption_anim = Spring(0.0)    # the lyric row under the closed player
        self._caption = ""                 # what a skill asked to show there
        self._caption_prev = ""            # the line it replaced, still fading out
        self.caption_fade = Spring(1.0)    # 0 -> 1 across a line change
        self.press_anim = Spring(0.0)
        self.tab_trail = Spring(0.0)        # the back edge of the tab marker
        self.hud_fill = Spring(0.0)
        self._frame_dt = 0.0                # real time since the last drawn frame
        self._fit = None                    # panel height, measured once a frame
        self._update_due = time.time() + 30.0   # first look for a release, then every 6h
        self.hud = {"kind": "", "value": None, "muted": False, "left": 0.0}
        self._ambient_phase = 0.0
        self.leave_at = 0.0
        self._tab_marker_ready = False
        self._scrolling = False
        self._media = None
        # Start the worker only after the UI state and inbox are fully initialized.
        self.watch_windows_notifications()

    # -- configuration ---------------------------------------------------
    def _current_theme(self) -> Theme:
        wanted = str(self.settings.get("theme", ""))
        chosen = next((t for t in self.themes if t.name == wanted), self.themes[0])
        accent = str(self.settings.get("accent", "") or "")
        return chosen.with_accent(accent) if accent.startswith("#") else chosen

    def apply_settings(self) -> None:
        target = self._current_theme()
        if target.data != self._theme_to.data:
            self._theme_from, self._theme_to, self._theme_mix = self.theme, target, 0.0
            if str(self.settings.get("motion")) == "reduced":
                self.theme, self._theme_mix = target, 1.0
        self._fit = None
        self.presence = presence.decide(self.settings, self.env, self.settings_open)
        self.watch_windows_notifications()

    @property
    def collapsed_w(self) -> float:
        return float(self.settings.get("collapsed_width", 236))

    @property
    def collapsed_h(self) -> float:
        return float(self.settings.get("collapsed_height", 38))

    # -- the host ----------------------------------------------------------
    def stop_all(self) -> None:
        """«وقف»: steps, plans, the model hop, the microphone and the voice."""
        from . import speech
        self.hands.stop()
        self.planner.stop()
        self.chain.cancel()
        self.voiceloop.cancel()
        self.commands.drop_pending()        # a later «تأكيد» may not revive it
        speech.speaker.stop()

    @property
    def working(self) -> bool:
        """Whether there is anything a «وقف» would stop."""
        return bool(self.planner.busy or self.hands.busy or self.chain.active
                    or self.voiceloop.active or self.commands.pending is not None)

    def set_env(self, message: dict) -> None:
        """What the host sees: full-screen state, program, monitors, autostart."""
        for key in ("full", "process", "autostart", "monitors", "revealed", "forced"):
            if key in message:
                self.env[key] = message[key]
        if self.env["full"] != "none" and self.env["process"]:
            self.last_fullscreen = str(self.env["process"])
        was_game = self.presence["game"]
        self.presence = presence.decide(self.settings, self.env, self.settings_open)
        if self.presence["game"] and not was_game:
            self.satellites.clear()
        if self.presence["hide"] or self.presence["mini"]:
            self.set_open(False)
            self.hovering = False

    def command(self, name: str) -> None:
        """Tray menu and hotkeys."""
        if name == "game_toggle":
            on = not self.presence["game"]
            self.settings.set("game_mode", "on" if on else "off")
            self.apply_settings()
            self.flash = ("Gaming mode on" if on else "Gaming mode off", 1.6)
        elif name == "settings":
            self.set_settings(True)
        elif name in ("volume_up", "volume_down", "volume_mute", "brightness_up",
                      "brightness_down"):
            self.volume_key(name)
        elif name == "selection":
            skill = self.ctx.skill("selection")
            if skill is None or not hasattr(skill, "grab"):
                self.flash = ("The selection skill is off", 1.8)
                return
            self.active = "selection"
            self.pinned = True
            self.set_open(True)
            skill.grab(self.ctx)
        elif name == "monitor_next":
            count = max(1, int(self.env.get("monitors", 1) or 1))
            self.settings.set("monitor", (int(self.settings.get("monitor")) % count) + 1)

    def volume_key(self, name: str) -> None:
        """A media key: Windows already applied it, so read where it landed."""
        skill = self.ctx.skill("hud")
        if skill is None or not hasattr(skill, "show"):
            self.flash = ("Volume +" if name == "volume_up" else "Volume \u2212", 1.1)
            return
        skill.show(self.ctx, name)

    def window_state(self) -> dict:
        """How the host should treat the window right now."""
        opacity = float(self.settings.get("opacity", 1.0))
        resting = not (self.open or self.hovering or self.settings_open or self.satellites
                       or self.flash[1] > 0 or self.hud["left"] > 0)
        if self.presence["mini"]:
            opacity *= 0.6
        elif self.settings.get("idle_fade") and resting and self.idle > 6.0:
            opacity *= 0.45
        return {"t": "presence", **self.presence, "alpha": int(round(opacity * 255)),
                "x": int(self.settings.get("offset_x")), "y": int(self.settings.get("offset_y")),
                "monitor": int(self.settings.get("monitor"))}

    # -- skills ------------------------------------------------------------
    def load_skills(self, fresh: bool = False) -> None:
        self.all_skills = discover(
            [self.root / "skills", self.data_dir / "skills"], self.ctx,
            self.settings.get("disabled_skills"),
            self.settings.get("skill_order"), () if fresh else self.all_skills)
        self.skills = [skill for skill in self.all_skills if skill.enabled]
        self.by_id = {skill.id: skill for skill in self.skills}
        self.tabs = [skill.id for skill in self.skills if not skill.hidden]
        if self.active not in self.by_id:
            self.active = self.tabs[0] if self.tabs else ""
        self.attach_mock()
        self.attach_updater()
        self.attach_skill_updates()
        self.mark_trust()

    def _skill_action(self, action: str, argument: str) -> None:
        name, _, direction = argument.partition(":")
        if action == "settings.skill":
            disabled = list(self.settings.get("disabled_skills"))
            disabled.remove(name) if name in disabled else disabled.append(name)
            self.settings.set("disabled_skills", disabled)
            self.load_skills()
        elif action == "settings.skillmove":
            order = [skill.id for skill in self.all_skills]
            index = order.index(name) if name in order else -1
            other = index + int(direction)
            if index >= 0 and 0 <= other < len(order):
                order[index], order[other] = order[other], order[index]
                self.settings.set("skill_order", order)
                self.load_skills()
        elif action == "settings.skillpage":
            pages = max(1, (len(self.all_skills) - 1) // panel.SKILLS_PER_PAGE + 1)
            self.skill_page = (self.skill_page + int(argument)) % pages
        elif action == "settings.skillsettings":
            self.skill_settings_open = name if name in self.by_id else ""
        elif action == "settings.skillsettingsback":
            self.skill_settings_open = ""
        elif action == "settings.skillfield":
            self.cycle_skill_field(name, direction)
        elif action == "settings.skillmodel":
            self.do_skill_model(name, direction)
        elif action == "settings.skillexport":
            self.export_skill(name)
        elif action == "settings.skillupdate":
            self.install_skill_update(name)
        elif action == "settings.skillcheck":
            if self.skill_updates is not None:
                self.skill_updates.check_all(self.all_skills)
        elif action == "settings.skillimport":
            self.flash = ("Drop a skill .zip on the notch", 2.4)
        elif action == "settings.skillinstall":
            self.take_skill_zip()
        elif action == "settings.skillcancel":
            self.pending_skill = None
        elif action == "settings.skillreload":
            self.load_skills(fresh=True)
        elif action == "settings.skillfolder":
            self._open_folder(self.root / "skills")
        elif action == "settings.skillnew":
            try:
                name = create_template(self.root / "skills")
            except OSError as exc:
                self.log(f"could not create a skill: {exc}")
                return
            self.load_skills()
            ids = [skill.id for skill in self.all_skills]
            self.skill_page = ids.index(name) // panel.SKILLS_PER_PAGE if name in ids else 0

    def offer_skill(self, path) -> None:
        """A skill zip landed on the notch: ask before it goes in."""
        try:
            manifest, _ = read_package(path)
        except Exception as exc:                      # noqa: BLE001
            self.flash = (f"That zip is not a skill: {exc}", 2.6)
            return
        self.pending_skill = {"zip": str(path),
                              "id": str(manifest.get("id") or ""),
                              "name": str(manifest.get("name") or manifest.get("id") or "Skill"),
                              "version": str(manifest.get("version") or "0.0.0")}
        self.settings_page = "skills"
        self.set_settings(True)
        self.pinned = True
        self.flash = (f"Install {self.pending_skill['name']}?", 2.4)

    def take_skill_zip(self) -> None:
        """Install the zip the user dropped."""
        pending = self.pending_skill
        if not pending:
            return
        builtin = {skill.id for skill in self.all_skills if getattr(skill, "builtin", False)}
        if pending.get("id") in builtin:
            self.pending_skill = None
            self.flash = (f"{pending.get('name', 'That skill')} ships with echo already", 2.8)
            return
        try:
            result = install_package(pending["zip"], self.data_dir / "skills",
                                     self.data_dir / "skill-backups",
                                     self.settings.get("trusted_keys") or {})
        except Exception as exc:                      # noqa: BLE001
            self.pending_skill = None
            self.flash = (f"Could not install: {exc}", 3.0)
            return
        self.pending_skill = None
        self.load_skills(fresh=True)      # a new version must be the one that runs now
        ids = [skill.id for skill in self.all_skills]
        if result["id"] in ids:
            self.skill_page = ids.index(result["id"]) // panel.SKILLS_PER_PAGE
        self.flash = (f"{result['name']} {result['version']} installed", 2.4)

    def cycle_skill_field(self, ident: str, key: str) -> None:
        """A toggle flips, a choice moves to its next option."""
        skill = self.by_id.get(ident)
        if skill is None or not key:
            return
        field = next((item for item in (skill.settings_schema.get("fields") or [])
                      if isinstance(item, dict) and str(item.get("key")) == key), None)
        if field is None:
            return
        default = skill.setting_defaults.get(key, field.get("default"))
        value = self.skill_settings.get(skill.id, key, default)
        if str(field.get("type") or "toggle") == "choice":
            options = [str(pair[0]) for pair in field.get("options") or []
                       if isinstance(pair, (list, tuple)) and len(pair) == 2]
            if not options:
                return
            current = str(value) if str(value) in options else options[0]
            self.skill_settings.set(skill.id, key,
                                    options[(options.index(current) + 1) % len(options)])
        else:
            self.skill_settings.set(skill.id, key, not bool(value))
        self._skill_settings_changed(skill)

    def skill_text_changed(self, skill_id: str, key: str, text: str) -> None:
        """A typed settings value: keep it, and let the skill react at once."""
        self.skill_settings.set(skill_id, key, str(text))
        skill = self.by_id.get(skill_id)
        if skill is not None:
            self._skill_settings_changed(skill)
        self.flash = (f"{skill.name if skill is not None else skill_id}: saved", 1.4)

    def _skill_settings_changed(self, skill) -> None:
        """Tell the skill, now: a toggle that only takes effect next launch is a lie."""
        hook = getattr(getattr(skill, "instance", None), "on_settings", None)
        if not callable(hook):
            return
        try:
            hook(self.ctx)
        except Exception as exc:                      # noqa: BLE001
            self.log(f"{skill.id} settings hook failed: {exc}")

    def do_skill_model(self, ident: str, action: str) -> None:
        """A button on a skill's settings page, handed to that skill."""
        skill = self.by_id.get(ident)
        instance = skill.instance if skill is not None else None
        if instance is None or not hasattr(instance, "settings_action"):
            return
        try:
            instance.settings_action(self.ctx, action)
        except Exception as exc:                      # noqa: BLE001
            self.log(f"{ident} settings action failed: {exc}")

    def export_skill(self, ident: str) -> None:
        """Zip one skill so it can be shared or kept."""
        skill = self.by_id.get(ident)
        if skill is None:
            return
        try:
            target = export_package(skill.folder, self.data_dir / "skills-export")
        except Exception as exc:                      # noqa: BLE001
            self.flash = (f"Could not export: {exc}", 3.0)
            return
        self.flash = (f"{target.name} written", 2.4)
        self._open_folder(target.parent)

    def install_skill_update(self, ident: str) -> None:
        """Take a skill's new version in the background, then reload."""
        skill = self.by_id.get(ident)
        if skill is None or self.skill_updates is None:
            return
        updates = self.skill_updates

        def work() -> None:
            try:
                updates.install(skill)
            except Exception as exc:                  # noqa: BLE001
                updates.status = f"Update failed: {type(exc).__name__}"

        import threading
        self.flash = (f"Updating {skill.name}", 2.4)
        threading.Thread(target=work, name="echo-skill-install", daemon=True).start()

    def _open_folder(self, folder) -> None:
        if IS_WINDOWS:
            try:
                os.startfile(str(folder))
            except OSError as exc:
                self.log(f"could not open {folder}: {exc}")

    def log(self, message: str) -> None:
        try:
            path = self.data_dir / "notch.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size > 2 * 1024 * 1024:
                for index in range(4, 0, -1):
                    older = path.with_name(f"notch.{index}.log")
                    newer = path if index == 1 else path.with_name(f"notch.{index - 1}.log")
                    if newer.is_file():
                        newer.replace(older)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%H:%M:%S')} {message}\n")
        except OSError:
            pass

    # -- springs for the controls ---------------------------------------
    def toggle(self, ident: str, on: bool) -> Spring:
        spring = self.springs.get("toggle:" + ident)
        if spring is None:
            spring = Spring(1.0 if on else 0.0)
            self.springs["toggle:" + ident] = spring
        spring.target = 1.0 if on else 0.0
        spring.step(self._frame_dt, 0.20, 0.92)
        return spring

    def segment(self, ident: str, index: float) -> Spring:
        spring = self.springs.get("segment:" + ident)
        if spring is None:
            spring = Spring(index)
            self.springs["segment:" + ident] = spring
        spring.target = index
        spring.step(self._frame_dt, 0.26, 0.95)
        return spring

    def glide(self, ident: str, value: float, response: float = 0.35) -> float:
        """A reading (CPU, memory, volume) that moves to its new value."""
        spring = self.springs.get("glide:" + ident)
        if spring is None:
            spring = self.springs["glide:" + ident] = Spring(value)
        spring.target = value
        spring.step(self._frame_dt, response, 1.0)
        return spring.value

    def hot(self, ident: str) -> bool:
        return bool(ident) and self.hover == ident

    # -- geometry --------------------------------------------------------
    @property
    def island(self) -> bool:
        return str(self.settings.get("mode", "notch")) == "island"

    @property
    def peek_extra(self) -> float:
        return float(self.settings.get("peek_extra", 120))

    @property
    def expanded_w(self) -> float:
        return float(self.settings.get("expanded_width", 560))

    @property
    def expanded_h(self) -> float:
        return float(self.settings.get("expanded_height", 268))

    def fit_height(self) -> float:
        """The height the open panel needs for what the active skill draws.

        A skill with two rows of files should not have its second row cut off,
        and a skill with one line should not leave a hole under it.
        """
        floor = self.expanded_h
        skill = self.by_id.get(self.active)
        if skill is None or skill.error:
            return floor
        compact = bool(self.settings.get("compact_tabs", False))
        header = (8 + 24 + 8) if compact else (12 + 30 + 10)
        drawn = skill.height(self.ctx, self.expanded_w - 32.0)
        if drawn > 0:
            return max(floor, min(header + drawn + 16.0, CANVAS_H - 40.0))
        if not skill.view:
            return floor
        try:
            data = skill.state(self.ctx)
            data.setdefault("time", self.time)
            content = measure_view(skill.view, self.expanded_w - 32.0, data)
        except Exception:
            return floor
        wanted = header + content + 16.0
        return max(floor, min(wanted, CANVAS_H - 40.0))

    def outline(self, progress: float = 0.0):
        """Corner radius, edge flare and corner style: setting first, then theme."""
        radius = float(self.settings.get("notch_radius", 0)) or self.theme.number("radius", 20)
        ear = float(self.settings.get("ear", -1))
        if ear < 0:
            ear = self.theme.number("ear", 0)
        style = str(self.settings.get("corner", "theme"))
        smooth = self.theme.smooth if style == "theme" else style == "smooth"
        ear = 0.0 if self.island else ear * (1.0 - _clamp(progress))
        return radius + 6.0 * _clamp(progress), ear, smooth

    def body_rect(self):
        top = 8.0 if self.island else 0.0
        # While opening, the shape leans toward where the pointer touched it and
        # settles back to the centre once it is fully open.
        drift = self.bias.value * 26.0 * (1.0 - _clamp(self.progress.value))
        return ((CANVAS_W - self.w) / 2.0 + drift, top, self.w, self.h)

    def panel_rect(self):
        scale = 0.97 + 0.03 * _clamp(self.panel_anim.value)
        width = panel.PANEL_W * scale
        height = panel.PANEL_H * scale
        x = (CANVAS_W - width) / 2.0
        y = (min(self.collapsed_h + 14.0, CANVAS_H - panel.PANEL_H - 16.0)
             + (1.0 - _clamp(self.panel_anim.value)) * 14.0)
        return x, y, width, height

    # -- state -----------------------------------------------------------
    def set_open(self, value: bool) -> None:
        self.open = bool(value)
        if self.open:
            self.dim_w.target = self.expanded_w
            self.dim_h.target = self.expanded_h
            self.progress.target = 1.0
        else:
            self.dim_w.target = self.collapsed_w
            self.dim_h.target = self.collapsed_h
            self.progress.target = 0.0
            self.peek.target = 0.0
        if not self.open:
            self.pinned = False

    def set_settings(self, value: bool) -> None:
        value = bool(value)
        if value == self.settings_open:
            return
        self.settings_open = value
        self.presence = presence.decide(self.settings, self.env, value)
        if value:
            # The window has the room; the notch goes back to being a notch.
            self.set_open(False)
            self.pinned = False

    # -- windows notifications -------------------------------------------
    def watch_windows_notifications(self) -> None:
        """Start or stop reading what other apps put in Windows' own centre."""
        wanted = bool(self.settings.get("windows_notifications", True))
        if wanted and self.win_reader is None:
            self.win_reader = winnotify.Reader(self.on_windows_notification)
            self.win_reader.start()
            if self.win_reader.error:
                self.log("windows notifications: " + self.win_reader.error)
        elif not wanted and self.win_reader is not None:
            self.win_reader.stop()
            self.win_reader = None

    def on_windows_notification(self, item: dict) -> None:
        """Thread-safe handoff from the Windows database reader to the UI loop."""
        if isinstance(item, dict):
            self._windows_inbox.put(dict(item))

    def _consume_windows_notifications(self) -> None:
        # The reader runs on a worker thread. All persistent state, animation,
        # and scene changes stay on the Python/UI thread.
        for _ in range(32):
            try:
                item = self._windows_inbox.get_nowait()
            except queue.Empty:
                break
            if not self.settings.get("windows_notifications", True):
                continue
            app_name = str(item.get("app") or "Windows")
            entry = self.notifications.add(
                item.get("title") or app_name, item.get("body", ""),
                app=app_name, icon="app", actions=[], ignore_dnd=True,
                timestamp=item.get("time"))
            if entry is None:
                continue
            entry["source"] = "windows"
            entry["external_id"] = str(item.get("external_id") or "")
            entry["chat_app"] = item.get("chat_app", "")
            entry["chat"] = item.get("chat", "")
            self.notifications.save()
            self.badge("bell", "notifications")
            self.toast_notification(entry)

    def badge(self, icon: str = "circle", tab: str = "") -> None:
        """A short visual cue beside the notch. Nothing is stored."""
        if (self.notifications.data["dnd"] or not self.settings.get("badges", True)
                or self.presence["game"]):
            return
        self.idle = 0.0
        self.satellites = [sat for sat in self.satellites if sat.icon != icon][-2:]
        self.satellites.append(Satellite(icon, tab))
        self.alert = 1.0

    def notify(self, title: str, body: str = "", icon: str = "circle", tab: str = "",
               actions=None) -> None:
        """A real notification: kept in the notification centre, plus a badge."""
        entry = self.notifications.add(title, body, icon=icon, actions=actions,
                                       ignore_dnd=True)
        if entry is not None:
            self.badge(icon, tab)
            # A bare badge (a dot with nothing in it) is not worth a card.
            if str(title or "").strip() or str(body or "").strip():
                self.toast_notification(entry)

    def toast_notification(self, entry: dict) -> None:
        """A notification gets a few seconds in the notch, not just a dot beside it."""
        title = str(entry.get("title") or "")
        body = str(entry.get("body") or "")
        if not (title or body):
            return
        if not self.settings.get("notch_toasts", True) or self.notifications.data["dnd"]:
            return
        item = {"app": str(entry.get("app") or "echo"), "title": title, "body": body,
                "id": str(entry.get("id") or ""), "left": 4.5}
        if self.toast is None:
            self.toast = item
        else:
            self.toasts = (self.toasts + [item])[-3:]

    def dismiss_toast(self) -> None:
        self.toast = self.toasts.pop(0) if self.toasts else None

    def _draw_toast(self, canvas, x, y, w, h, alpha: float) -> None:
        theme = self.theme
        card = self.toast or {}
        app_name = str(card.get("app") or "echo")
        lift = (1.0 - _clamp(self.toast_anim.value)) * 6.0
        cy = y + h / 2.0 + lift
        body = " ".join(str(card.get("body") or "").split())
        app_icon(canvas, app_name, x + 34, cy, 36, alpha=alpha)
        tx, tw = x + 62, w - 80
        top = cy - (26.0 if body else 17.0)
        canvas.text(app_name, tx, top, tw, 14, 9.5, fade(theme.color("muted"), alpha))
        canvas.text(str(card.get("title") or ""), tx, top + 16, tw, 18, 13,
                    fade(theme.color("text"), alpha), "left", True)
        if body:
            canvas.text(body[:105], tx, top + 36, tw, 16, 11,
                        fade(theme.color("muted"), alpha))
        canvas.hit("notch.toast", x, y, w, h)

    # -- input -----------------------------------------------------------
    def mark_trust(self) -> None:
        """Official or unofficial: checked once each time skills load.

        The badge follows the signature for every skill, shipped ones included,
        so a skill that ships with echo and is not signed says so instead of
        borrowing the word. A skill this app does not trust keeps running, but
        its declared permissions are dropped: an unofficial skill cannot ask for
        the microphone or the network just by writing it in its manifest. A
        skill shipped inside the app keeps them, because its code came with the
        app rather than from a dropped zip.
        """
        from .skillstore import verify as verify_skill
        trusted = self.settings.get("trusted_keys") or {}
        for skill in self.all_skills:
            skill.declared_permissions = list(skill.permissions)
            try:
                skill.trust = verify_skill(skill.folder, skill.manifest, trusted)
            except Exception:                          # noqa: BLE001
                skill.trust = {"kind": "unofficial", "reason": "could not read it", "key": ""}
            if skill.trust.get("kind") == "official":
                continue
            if getattr(skill, "builtin", False):
                skill.trust = {"kind": "built-in", "key": "",
                               "reason": skill.trust.get("reason") or "not signed"}
                continue
            skill.permissions = []

    def attach_skill_updates(self) -> None:
        """Each skill updates from the source its own manifest names."""
        if self.skill_updates is None:
            self.skill_updates = SkillUpdates(
                self.root / "skills", self.data_dir,
                self.settings.get("trusted_keys") or {},
                str(self.settings.get("update_repo") or ""))
            self.skill_updates.on_change = self._skills_changed
        else:
            self.skill_updates.trusted = self.settings.get("trusted_keys") or {}

    def _skills_changed(self) -> None:
        self._reload_pending = True
        self.auto_install_skill_updates()

    def attach_updater(self) -> None:
        """GitHub releases for this app, checked once a day in the background."""
        if getattr(self, "updater", None) is not None:
            return
        try:
            from .update import Updater
            self.updater = Updater(self.root, self.data_dir,
                                   str(self.settings.get("update_repo", "") or "Meto-ce/echo"))
            self.updater.on_ready = lambda: self.outbox.append({"t": "quit"})
            self.updater.on_found = self.update_found
            self.updater.on_checked = self.update_checked
            if self.auto_install:
                self.updater.auto_check()
        except Exception:                  # noqa: BLE001 - updates must never stop the notch
            self.updater = None

    def update_tick(self) -> None:
        """One look every six hours: the app first, then each skill's own source."""
        if self.updater is not None:
            self.updater.auto_check()
        if self.skill_updates is not None:
            self.skill_updates.check_all(self.all_skills)

    def update_found(self, latest: dict) -> None:
        """A newer release exists: say so once, and keep it in the notification centre."""
        version = str((latest or {}).get("version") or "")
        if not version:
            return
        self.notify(f"تحديث جديد {version}", f"echo {version} نزل", icon="download",
                    tab="settings", actions=["update"])
        self.flash = (f"تحديث جديد {version}", 2.6)
        self.log("update: " + version + " available")

    def update_checked(self, status: str, available: bool) -> None:
        """Every check says what it found: silence looks exactly like a broken updater."""
        note = str(status or "").strip()
        if not note:
            return
        self.log("update check: " + note)
        self.flash = (note if len(note) <= 40 else note[:38] + "...", 2.0)

    def auto_install_skill_updates(self) -> None:
        """An official skill takes its own new version; anything else asks first."""
        updates = getattr(self, "skill_updates", None)
        if updates is None or updates.busy:
            return
        ready = [skill for skill in self.all_skills
                 if updates.available(skill) is not None
                 and str(getattr(skill, "trust", {}).get("kind", "")) == "official"]
        if not ready:
            note = str(getattr(updates, "status", "") or "")
            if note:
                self.flash = (note if len(note) <= 40 else note[:38] + "...", 1.8)
            return
        names = ", ".join(skill.name for skill in ready[:3])
        self.notify("تحديث للسكيلات", names, icon="download")
        self.flash = (f"Updating {names}", 2.6)
        for skill in ready:
            self.install_skill_update(skill.id)

    def attach_mock(self) -> None:
        """mock lives in the core, so every skill can reach it and it can reach them."""
        if getattr(self, "mock", None) is not None:
            return
        try:
            from .mock.service import MockService
            self.mock = MockService(self.data_dir / "mock", self)
        except Exception:                  # noqa: BLE001 - a broken mock must not stop the notch
            self.mock = None

    def select(self, skill_id: str) -> None:
        if skill_id == "settings":
            self.set_settings(not self.settings_open)
            return
        if self.settings_open:
            self.set_settings(False)
            self.pinned = True
            self.set_open(True)
        if skill_id in self.by_id and skill_id != self.active:
            old = self.tabs.index(self.active) if self.active in self.tabs else 0
            self.tab_direction = 1.0 if self.tabs.index(skill_id) > old else -1.0
            if not self.open:
                self.badge(self.by_id[skill_id].icon, skill_id)
            self.active = skill_id
            self._fit = None
            self.settings.set("start_tab", skill_id)
            self.tab_anim.snap(0.0)

    # -- text input ------------------------------------------------------
    def begin_typing(self, ident: str, initial=None) -> None:
        if initial is not None:
            self.field_values[ident] = str(initial)
        self.field_id = ident
        self.field_caret = len(self.field_values.get(ident, ""))
        if not self.typing:
            self.typing = True
            self.outbox.append({"t": "type", "on": True})
        self.pinned = True
        self.set_open(True)
        self.idle = 0.0

    def end_typing(self) -> None:
        if not self.typing:
            return
        self.typing = False
        self.field_id = ""
        self.outbox.append({"t": "type", "on": False})

    def field_text(self, ident: str, fallback: str = "") -> str:
        return self.field_values.get(ident, fallback)

    def set_field_text(self, ident: str, value: str) -> None:
        self.field_values[ident] = str(value)
        if self.field_id == ident:
            self.field_caret = len(self.field_values[ident])

    def key(self, ch=None, code: str = "") -> None:
        """One keystroke from the host, applied to the focused field."""
        if not self.typing or not self.field_id:
            return
        ident = self.field_id
        value = self.field_values.get(ident, "")
        if ch is not None:
            try:
                code_point = int(ch)
            except (TypeError, ValueError):
                return
            if code_point >= 32:
                self.field_values[ident] = (
                    value[:self.field_caret] + chr(code_point) + value[self.field_caret:])
                self.field_caret += 1
            return
        if code == "back":
            if self.field_caret:
                self.field_values[ident] = value[:self.field_caret - 1] + value[self.field_caret:]
                self.field_caret -= 1
        elif code == "delete":
            if self.field_caret < len(value):
                self.field_values[ident] = value[:self.field_caret] + value[self.field_caret + 1:]
        elif code == "left":
            self.field_caret = max(0, self.field_caret - 1)
        elif code == "right":
            self.field_caret = min(len(value), self.field_caret + 1)
        elif code == "home":
            self.field_caret = 0
        elif code == "end":
            self.field_caret = len(value)
        elif code == "enter":
            text = value.strip()
            hook = self.field_submit
            self.end_typing()
            # A settings field may be cleared on purpose; every other field with
            # nothing in it is just a stray Enter.
            if not text and "settings.skilltext:" not in ident:
                return
            # «وقف» while something runs or waits stops it and goes no further.
            if ident.endswith(("instinct.say", "chat.say")) and self.commands.is_stop(text) \
                    and self.working:
                self.set_field_text(ident, "")
                self.stop_all()
                self.flash = ("⛔ وقفت", 2.0)
                return
            # A line typed into a chat box may be a command for echo itself.
            # It is offered before the skill sees it, so the thread shows the
            # result instead of the raw command; anything else goes through.
            if self.commands.offer(ident, text):
                self.set_field_text(ident, "")
                return
            # «تأكيد» typed in echo's own chat confirms the same hold.
            if ident.endswith("chat.say") and self.commands.confirm(text):
                self.set_field_text(ident, "")
                return
            # A line he typed in a chat box arms the hands layer: a reply to it
            # may carry work for this machine. Nothing else in the app does.
            self.hands.note_typed(ident, text)
            if ident.endswith("instinct.say"):
                self.chain.watch(text)        # no answer in time: the next hop takes it
            if hook and hook[0] == ident:
                hook[1](text)
                return
            # A field declared in a skill's view.json: hand the submit to that
            # skill's action(), the same way a button click arrives.
            name = ident.split(":", 1)[-1]
            skill_id = name.split(".", 1)[0]
            skill = self.by_id.get(skill_id)
            if skill is not None:
                skill.action(self.ctx, name[len(skill_id) + 1:], 0.0, 0.0)
        elif code in ("escape", "blur"):
            self.end_typing()

    def input_widget(self, canvas, box, ident: str, placeholder: str = "", size: float = 12.0,
                     on_submit=None) -> str:
        """A text field: draws itself, takes the keyboard on click, returns its value."""
        if on_submit is not None:
            self.field_submit = (ident, on_submit)
        focused = self.typing and self.field_id == ident
        value = self.field_values.get(ident, "")
        theme = self.theme
        radius = min(9.0, box.h / 2.0)
        caret = self.field_caret if focused else -1
        if focused and int(self.time * 2.2) % 2 != 0:
            caret = -1                      # the blink, off half the time
        if not getattr(self, "_field_logged", False):
            self._field_logged = True
            self.outbox.append({"t": "log", "text":
                                f"field {ident} value={len(value)} placeholder={len(placeholder)} "
                                f"size={size} w={round(box.w)} caret={caret}"})
        canvas.field(box.x, box.y, box.w, box.h, radius, size, value, caret,
                     theme.color("card_alt"),
                     theme.color("accent") if focused else theme.color("line"),
                     theme.color("text"), theme.color("muted"), placeholder)
        canvas.hit(ident, box.x, box.y, box.w, box.h)
        return value

    def draggable(self, ident: str, path) -> None:
        """Mark a drawn region as a file that can be dragged out of the notch."""
        self.drag_payload[ident] = str(path)

    def dropped(self, paths) -> None:
        """Files dropped on the notch: whoever takes them, then show the result."""
        for path in paths:
            if str(path).lower().endswith(".zip") and looks_like_skill(path):
                self.offer_skill(path)
                return
        taken = False
        for skill in self.skills:
            if skill.enabled and skill.drop(self.ctx, paths):
                taken = True
                self.badge(skill.icon, skill.id)
                self.active = skill.id
                break
        self.pinned = True
        self.set_open(True)
        self.idle = 0.0
        if not taken:
            self.flash = ("No skill took that file", 1.6)

    def pointer(self, kind: str, x: float, y: float, ident: str = "") -> None:
        if kind == "outside":
            # A click anywhere else is the signal to put the notch away.
            if self.typing:
                self.end_typing()
            self.set_open(False)
            self.pinned = False
            self.hovering = False
            self.set_settings(False)
            return
        if kind == "leave":
            self.press = None
            if self.typing:
                return
            # A short grace period: crossing the gap to a bubble or brushing the
            # edge must not slam the notch shut.
            self.pointer_at = None
            self.hover = ""
            self.leave_at = self.time + float(self.settings.get("close_delay", 300)) / 1000.0
            return
        if kind == "enter":
            self.idle = 0.0
            self.leave_at = 0.0
            if not self.hovering:
                self.hover_since = self.time
            self.hovering = True
            self.pointer_at = (x, y)
            return
        if kind == "down":
            self.press = (ident, x, y)
            self.idle = 0.0
            return
        if kind == "move":
            self.idle = 0.0
            if self.press is not None:
                pressed, px, py = self.press
                path = self.drag_payload.get(pressed)
                if path and (abs(x - px) + abs(y - py)) > 6:
                    self.press = None
                    self.outbox.append({"t": "drag", "path": path})
                    return
            self.leave_at = 0.0
            self.hovering = True
            self.pointer_at = (x, y)
            return
        if kind == "wheel":
            self.idle = 0.0
            direction = 1 if y >= 0 else -1      # y carries the wheel direction
            if self.open and not self.settings_open and self.active in self.by_id:
                if self.by_id[self.active].wheel(self.ctx, direction):
                    return                   # a list that scrolls keeps the wheel
            what = self.settings.get("wheel_action", "volume")
            if self.settings_open or what == "off":
                return
            if what == "tabs" and self.tabs:
                index = self.tabs.index(self.active) if self.active in self.tabs else 0
                self.select(self.tabs[(index - direction) % len(self.tabs)])
                return
            self.system.volume_step(direction)
            self.flash = ("Volume +" if direction > 0 else "Volume \u2212", 1.1)
            return
        if kind != "click":
            return
        self.press = None
        self._fit = None
        self.idle = 0.0
        self.pointer_at = (x, y)
        # Lean only when this click is about to open the notch: leaning on every
        # click slid the small buttons out from under the pointer.
        if not self.open and (ident in ("", "notch.body") or ident.startswith("peek.")):
            self._aim(x)
        if ident and ident != "notch.body":
            for hit, hx, hy, hw, hh in self._hits:
                if hit == ident:
                    self.ripples = self.ripples[-3:] + [[x, y, 0.0, (hx, hy, hw, hh)]]
                    break
        if ident:
            if ident == "panel.close":
                self.set_settings(False)
                return
            if ident.startswith("tab:"):
                self.select(ident[4:])
                return
            if ident == "satellite" and self.satellites:
                tab = self.satellites[-1].tab
                if tab:
                    self.select(tab)
                return
            if ident.startswith("input:"):
                self.begin_typing(ident)
                return
            if ident in ("peek.clock", "peek.date"):
                self.pinned = True
                self.set_open(True)
                return
            if ident == "notch.toast":
                self.dismiss_toast()
                self.pinned = True
                if "notifications" in self.by_id:
                    self.select("notifications")
                self.set_open(True)
                return
            if ident == "notch.body":
                if self.settings_open:
                    self.set_settings(False)
                    return
                if self.open:
                    self.pinned = False
                    self.set_open(False)
                else:
                    self.pinned = True
                    self.set_open(True)
                return
            if ident == "notch.close":
                self.set_open(False)
                return
            if ident.startswith("settings."):
                self._settings_action(ident)
                return
            if ident == "notifications.test":
                self.notify("Test notification", "Echo's notch notification preview is working.",
                            icon="bell", tab="notifications")
                return
            for skill in self.skills:
                if ident.startswith(skill.id + "."):
                    # A control was clicked: it never doubles as "open the notch".
                    skill.action(self.ctx, ident[len(skill.id) + 1:], x, y)
                    return
        if self.settings_open:
            return
        if not self.open:
            if bool(self.settings.get("click_open", True)):
                self.pinned = True
                self.set_open(True)

    def _aim(self, x: float) -> None:
        half = max(1.0, self.expanded_w / 2.0)
        self.bias_target = max(-1.0, min(1.0, (x - CANVAS_W / 2.0) / half))

    def _settings_action(self, ident: str) -> None:
        action, _, argument = ident.partition(":")
        settings = self.settings
        if action.startswith("settings.skill"):
            self._skill_action(action, argument)
        elif action == "settings.page":
            self.settings_page = argument
        elif action == "settings.themepage":
            self.theme_page += 1
        elif action == "settings.theme" and argument:
            settings.set("theme", argument)
            settings.set("accent", "")
        elif action == "settings.accent":
            settings.set("accent", argument)
        elif action == "settings.set":
            key, _, value = argument.partition(":")
            settings.set(key, int(value) if key == "fps_limit" else value)
        elif action == "settings.flip":
            if argument == "autostart":
                self.env["autostart"] = not self.env.get("autostart")
                self.outbox.append({"t": "autostart", "on": bool(self.env["autostart"])})
            elif argument in DEFAULTS:
                settings.set(argument, not settings.get(argument))
        elif action == "settings.step":
            key, _, sign = argument.partition(":")
            low, high, step = NUMBERS[key]
            if key == "monitor":
                high = max(1, int(self.env.get("monitors", 1) or 1))
            value = float(settings.get(key))
            if key == "notch_radius" and not value:
                value = self.theme.number("radius", 10)
            if key == "ear" and value < 0:
                value = self.theme.number("ear", 0)
                low = 0
            settings.set(key, round(max(low, min(high, value + step * int(sign))), 2))
        elif action == "settings.reset":
            settings.reset()
            self.load_skills()
        elif action == "settings.resetsize":
            for key in ("expanded_width", "expanded_height", "collapsed_width",
                        "collapsed_height", "notch_radius", "ear", "corner", "peek_extra", "offset_x",
                        "offset_y", "monitor"):
                settings.set(key, DEFAULTS[key])
        elif action == "settings.datafolder":
            self._open_folder(self.data_dir)
        elif action == "settings.gameapp" and self.last_fullscreen:
            name = presence.exe_name(self.last_fullscreen)
            games = list(settings.get("game_apps"))
            games.remove(name) if name in games else games.append(name)
            settings.set("game_apps", games)
        elif action == "settings.updatecheck":
            if self.updater is not None:
                self.updater.check()
        elif action == "settings.updateinstall":
            if self.updater is not None:
                self.updater.install()
        elif action == "settings.updatenone":
            pass
        elif action == "settings.gameclear":
            settings.set("game_apps", [])
        self.apply_settings()

    # -- frame -----------------------------------------------------------
    def frame(self, dt: float):
        """Advance and paint in one call (tests, offline frames)."""
        self.step(dt)
        return self.draw()

    def step(self, dt: float) -> None:
        self._consume_windows_notifications()
        self.commands.step(dt)
        # Only looks for a new reply and starts a thread: never a frame's work.
        self.hands.poll()
        self.voiceloop.step()
        self.chain.step()
        # Updates look themselves up every few hours, never on the render thread.
        if self.auto_install and time.time() >= self._update_due:
            self._update_due = time.time() + 6 * 3600.0
            self.update_tick()
        if self._reload_pending:
            self._reload_pending = False
            self.load_skills(fresh=True)
        # A stall must not teleport the animation: a 300 ms frame is 18 frames of
        # motion, and integrating all of it at once looks like a jump cut.
        dt = 0.0 if dt <= 0.0 else min(dt, 1.0 / 30.0)
        self._dt = dt
        self._frame_dt = min(0.1, self._frame_dt + dt)
        if self._theme_mix < 1.0:
            self._theme_mix = min(1.0, self._theme_mix + dt / THEME_FADE)
            t = self._theme_mix * self._theme_mix * (3.0 - 2.0 * self._theme_mix)
            self.theme = (self._theme_to if self._theme_mix >= 1.0
                          else self._theme_from.mixed(self._theme_to, t))
        self.time += dt
        self.idle += dt
        self._ambient_phase = (self._ambient_phase + dt * 0.72) % 1.0
        response, damping = MOTIONS.get(str(self.settings.get("motion", "smooth")),
                                        MOTIONS["smooth"])

        self.dim_w.target = self.expanded_w
        # The panel is as tall as the open skill needs: a second row of files
        # must not be cut off, and one line must not leave a hole under it.
        # Measuring calls the skill's state(), so once a frame is plenty: this
        # runs for every 1/120 s step.
        if self.open or self.settings_open:
            if self._fit is None:
                self._fit = self.fit_height()
            self.dim_h.target = self._fit
        else:
            self.dim_h.target = self.expanded_h
        self.dim_w.step(dt, 0.30, 1.0)
        self.dim_h.step(dt, 0.30, 1.0)
        self.progress.target = 1.0 if self.open else 0.0
        self.progress.step(dt, response, damping)
        if self.progress.value > 0.98 or not self.open:
            self.bias_target = 0.0
        self.bias.target = self.bias_target
        self.bias.step(dt, 0.50, 0.90)
        peeking = (self.hovering and not self.open and not self.settings_open
                   and bool(self.settings.get("hover_open", True))
                   and self.time - self.hover_since
                   >= float(self.settings.get("hover_delay", 0)) / 1000.0)
        self.peek.target = 1.0 if peeking else 0.0
        self.peek.step(dt, 0.34, 0.95)
        self.panel_anim.target = 1.0 if self.settings_open else 0.0
        self.panel_anim.step(dt, 0.30, 0.86)
        self.tab_anim.target = 1.0
        self.tab_anim.step(dt, 0.24, 0.90)
        self.alert = max(0.0, self.alert - dt * 0.7)

        if self.leave_at and self.time >= self.leave_at:
            self.leave_at = 0.0
            self.hovering = False
            if (self.settings.get("hover_open", True) and not self.pinned
                    and not self.settings_open):
                self.set_open(False)
        if self.flash[1] > 0:
            self.flash = (self.flash[0], max(0.0, self.flash[1] - dt))
        if self.hud["left"] > 0:
            self.hud["left"] = max(0.0, self.hud["left"] - dt)
        if self.toast is not None:
            # A card you are pointing at, or one behind an open notch, waits instead
            # of expiring where nobody can see it.
            visible = not (self.open or self.settings_open)
            if visible and self.hover != "notch.toast":
                self.toast["left"] = float(self.toast.get("left", 0.0)) - dt
            if visible and self.toast["left"] <= 0.02:
                self.dismiss_toast()
        self.toast_anim.target = 1.0 if self.toast is not None else 0.0
        self.toast_anim.step(dt, 0.34, 0.86)
        for ripple in self.ripples:
            ripple[2] += dt
        self.ripples = [r for r in self.ripples if r[2] < 0.45]
        self.controls.target = 1.0 if self.hovering and not self.open else 0.0
        self.controls.step(dt, 0.28, 0.90)
        self.track_anim.target = 1.0
        self.track_anim.step(dt, 0.45, 0.90)
        index = float(self.tabs.index(self.active)) if self.active in self.tabs else 0.0
        if self.settings_open:
            index = float(len(self.tabs))
        if not self._tab_marker_ready:
            self._tab_marker_ready = True
            self.tab_slide.snap(index)
        self.tab_slide.target = index
        self.tab_slide.step(dt, 0.24, 0.82)
        self.tab_trail.target = index
        if abs(self.tab_trail.value - index) > len(self.tabs) + 1:
            self.tab_trail.snap(index)
        self.tab_trail.step(dt, 0.38, 0.92)
        self.press_anim.target = 1.0 if self.press is not None and self.press[0] else 0.0
        self.press_anim.step(dt, 0.14, 1.0)
        if self.hud["left"] > 0 and isinstance(self.hud["value"], (int, float)):
            self.hud_fill.target = _clamp(float(self.hud["value"]))
        self.hud_fill.step(dt, 0.22, 1.0)

        progress = _clamp(self.progress.value)
        peek = _clamp(self.peek.value)
        peeked = self.collapsed_w + self.peek_extra * peek
        peeked += max(0.0, TOAST_WIDTH - peeked) * _clamp(self.toast_anim.value)
        swing = max(-0.03, min(1.08, self.progress.value))   # keeps the bounce
        self.w = peeked * (1.0 - swing) + self.dim_w.value * swing
        toast_h = TOAST_HEIGHT * _clamp(self.toast_anim.value)
        caption_h = CAPTION_HEIGHT * _clamp(self.caption_anim.value)
        self.h = ((self.collapsed_h + toast_h + caption_h) * (1.0 - swing)
                  + self.dim_h.value * swing)

        for satellite in list(self.satellites):
            satellite.update(dt)
            if not satellite.alive:
                self.satellites.remove(satellite)

        if self.time >= self.next_blink and progress < 0.2:
            self.blink = 0.16
            self.next_blink = self.time + 2.6 + (self.time * 7.0) % 3.0
        elif self.blink > 0:
            self.blink = max(0.0, self.blink - dt)

        media = self.media.snapshot()
        # One short line under the player, when a skill has one (lyrics). It is
        # read from the skill's own cache, so this costs a dictionary lookup.
        busy = self.toast is not None or self.hud["left"] > 0 or self.flash[1] > 0
        caption = "" if busy else self._caption_text()
        if caption != self._caption:
            # One line replacing another cross-fades; the row arriving or
            # leaving does not, the notch's own growth already covers that.
            self._caption_prev = self._caption if (caption and self._caption) else ""
            self.caption_fade.snap(0.0 if self._caption_prev else 1.0)
            self._caption = caption
        self.caption_fade.target = 1.0
        # Quicker than the rest of the motion: a line change should read as a
        # dissolve, not as an animation to watch.
        self.caption_fade.step(dt, 0.16, 0.92)
        self.caption_anim.target = 1.0 if caption else 0.0
        self.caption_anim.step(dt, response, damping)
        title = media.get("title")
        key = (title, media.get("artist"))
        if media.get("has_session") and title and key != self._last_media:
            first = self._last_media is None
            self._last_media = key
            self.track_anim.snap(0.0)
            if progress < 0.5 and not first:
                self.badge("media", "media")

        playing = bool(media.get("playing"))
        self.energy.target = 1.0 if playing else 0.0
        self.energy.step(dt, 0.45, 1.0)
        self._wave_phase += dt * (1.0 + 5.0 * _clamp(self.energy.value))
        self._media = media

        # hover highlight glides from control to control
        rect = self._hover_target()
        self.hover_alpha.target = 1.0 if rect else 0.0
        self.hover_alpha.step(dt, 0.22, 1.0)
        if rect:
            for spring, value in zip(self.hover_rect, rect):
                if self.hover_alpha.value < 0.08:
                    spring.snap(value)
                spring.target = value
        for spring in self.hover_rect:
            spring.step(dt, 0.22, 0.90)

    def _hover_target(self):
        ident = self.hover
        if not ident or ident in ("notch.body", "media.seek", "satellite") \
                or ident.startswith(("peek.", "settings.", "tab:settings")) and ident != "tab:settings":
            return None
        for hit, hx, hy, hw, hh in self._hits:
            if hit == ident:
                return hx, hy, hw, hh
        return None

    # -- shared animated widgets ------------------------------------------
    def equalizer(self, canvas: Canvas, x: float, cy: float, colour: str, height: float = 16.0,
                  bars: int = 5, width: float = 3.0, gap: float = 2.4) -> None:
        """Bars that rise when the music starts and settle when it stops."""
        energy = _clamp(self.energy.value)
        phase = self._wave_phase
        for index in range(bars):
            wave = 0.55 * abs(math.sin(phase * (1.0 + index * 0.17) + index * 1.9)) \
                 + 0.45 * abs(math.sin(phase * (1.9 - index * 0.21) + index * 0.7))
            bar = 3.0 + (height - 3.0) * wave * energy
            canvas.rrect(x + index * (width + gap), cy - bar / 2, width, bar, width / 2, colour)

    def marquee(self, canvas: Canvas, value: str, x: float, y: float, w: float, h: float,
                size: float, colour: str, bold: bool = False) -> None:
        """One line of text; when it does not fit it glides to the end and back."""
        if w <= 1:
            return
        need = text_width(value, size, bold)
        if need <= w:
            canvas.text(value, x, y, w, h, size, colour, "left", bold)
            return
        self._scrolling = True
        travel = need - w
        move = travel / 28.0                     # pixels per second
        hold = 1.6
        t = self.time % (2 * (hold + move))
        if t < hold:
            offset = 0.0
        elif t < hold + move:
            offset = (t - hold) * 28.0
        elif t < 2 * hold + move:
            offset = travel
        else:
            offset = travel - (t - 2 * hold - move) * 28.0
        canvas.clip(x, y, w, h)
        canvas.text(value, x - offset, y, need + 40, h, size, colour, "left", bold)
        canvas.unclip()

    def _draw_feedback(self, canvas: Canvas) -> None:
        alpha = _clamp(self.hover_alpha.value)
        if alpha > 0.02:
            x, y, w, h = (s.value for s in self.hover_rect)
            radius = min(w, h) / 2 if abs(w - h) < 6 else 9.0
            text = self.theme.color("text")
            press = _clamp(self.press_anim.value)
            inset = press * min(2.0, w * 0.04)       # the control gives a little
            canvas.rrect(x + inset, y + inset, w - inset * 2, h - inset * 2, radius,
                         fade(text, (0.08 + 0.10 * press) * alpha))
        for rx, ry, age, rect in self.ripples:
            t = age / 0.45
            canvas.clip(*rect)
            canvas.circle(rx, ry, 4.0 + 36.0 * (1 - (1 - t) ** 3),
                          fade(self.theme.color("text"), 0.14 * (1 - t)))
            canvas.unclip()

    def draw(self):
        media = self._media or self.media.snapshot()
        self._scrolling = False
        progress = _clamp(self.progress.value)
        peek = _clamp(self.peek.value)
        playing = bool(media.get("playing"))
        canvas = Canvas()
        if self.presence["mini"]:
            return self._draw_mini(canvas)
        x, y, w, h = self.body_rect()
        radius, ear, smooth = self.outline(progress)
        accent = self.theme.color("accent")
        glow_on = bool(self.settings.get("glow", True))

        # Light reacts to state: nearly nothing at rest, a little while music
        # plays, a brief swell for a notification.
        state = 0.10
        if playing:
            state = 0.28
        if self.alert > 0:
            state = 0.28 + 0.60 * self.alert
        state *= self.theme.number("glow", 0.5) * 2.0
        depth = self.theme.number("shadow", 0.5)
        if glow_on:
            canvas.shadow(x + 10, y + 4, w - 20, h - 4, radius + 4,
                          fade(accent, min(0.8, state * 0.55)), 20)
        canvas.shadow(x + 6, y + 2, w - 12, h - 4, radius,
                      fade("#000000", depth * (0.55 + 0.35 * progress)), 18)

        rim = self.theme.color("rim")
        if self.alert > 0:
            rim = mix(rim, fade(accent, 0.75), self.alert)
        bg = self.theme.color("bg")
        lower = self.theme.data.get("bg_to") or ""
        if lower and progress > 0.02:
            lower = mix(bg, lower, progress)
        else:
            lower = ""
        if self.island:
            canvas.shape(x, y, w, h, radius, radius, bg, 0.0, smooth, lower, rim)
        else:
            canvas.shape(x, y, w, h, 0.0, radius, bg, ear, smooth, lower, rim)

        # A single cross-over point: the collapsed face is gone before the panel
        # starts, so the two never draw on top of each other.
        if progress < 0.22:
            self._draw_collapsed(canvas, x, y, w, h, 1.0 - progress / 0.22, media)
        if progress > 0.22:
            self._draw_expanded(canvas, x, y, w, h, (progress - 0.22) / 0.78)

        shapes = [(x, y, w, h)]

        peek_alpha = _clamp(self.peek.value) * (1.0 - progress)
        clock_room = 0.0
        if peek_alpha > 0.01:
            pills = self._draw_peek(canvas, x, y, w, h, peek_alpha)
            if pills:
                shapes.extend(pills)
                left = min([x] + [r[0] for r in pills])
                right = max([x + w] + [r[0] + r[2] for r in pills])
                top, tall = pills[0][1], pills[0][3]
                # An all-but-invisible bridge: Windows lets the mouse fall through
                # fully transparent pixels, which would drop the hover in the gaps.
                canvas.ops.insert(0, ["rect", round(left, 2), round(top, 2),
                                      round(right - left, 2), round(tall, 2), "#00000001"])
                shapes.append((left, top, right - left, tall))
                if right > x + w:
                    clock_room = right - (x + w)

        # Round badges ride on the notch's right shoulder.
        radius_sat = 20.0 * (0.86 + 0.14 * progress)
        centre_y = y + h / 2.0
        cursor = x + w + 10.0 + clock_room
        for satellite in self.satellites:
            if not satellite.visible:
                continue
            satellite.draw(canvas, cursor + radius_sat, centre_y, radius_sat, self.theme)
            canvas.hit("satellite", cursor, centre_y - radius_sat, radius_sat * 2, radius_sat * 2)
            shapes.append((cursor, centre_y - radius_sat - 4, radius_sat * 2, radius_sat * 2 + 8))
            cursor += radius_sat * 2 + 8.0

        opened = _clamp(self.panel_anim.value)
        if opened > 0.01:
            px, py, pw, ph = self.panel_rect()
            panel.draw(self, canvas, px, py, pw, ph, opened)
            shapes.append((px, py, pw, ph))

        self._draw_feedback(canvas)

        self._update_hover(canvas.hits)
        self._update_fps(media)
        self._frame_dt = 0.0
        self._fit = None
        return canvas.frame(shape=(x, y, w, h), shapes=shapes, size=(CANVAS_W, CANVAS_H))

    def _draw_mini(self, canvas: Canvas):
        """A click-through sliver with the time, for full screen and games."""
        label = self._pill_text() or self._clock_text()
        w = max(72.0, text_width(label, 10.5, True) + 24.0)
        x, y, h = (CANVAS_W - w) / 2.0, 0.0, 18.0
        canvas.rrect(x, y, w, h, 9, self.theme.color("bg"))
        canvas.text(label, x, y, w, h, 10.5, self.theme.color("text"), "center", True)
        self._update_hover([])
        self.wanted_fps = 4
        return canvas.frame(shape=(x, y, w, h), shapes=[(x, y, w, h)], size=(CANVAS_W, CANVAS_H))

    # -- the two bubbles that slide out on hover --------------------------
    def _clock_text(self) -> str:
        if self.settings.get("clock_24h", True):
            return time.strftime("%H:%M")
        return time.strftime("%I:%M %p").lstrip("0")

    def _date_text(self) -> str:
        now = time.localtime()
        if self.settings.get("date_language", "ar") == "en":
            return f"{ENGLISH_DAYS[now.tm_wday]} {now.tm_mday} {ENGLISH_MONTHS[now.tm_mon - 1]}"
        return f"{ARABIC_DAYS[now.tm_wday]} {now.tm_mday} {ARABIC_MONTHS[now.tm_mon - 1]}"

    def _draw_peek(self, canvas: Canvas, x, y, w, h, alpha: float):
        theme = self.theme
        cy = y + h / 2.0
        slide = (1.0 - alpha) * 8.0
        rects = []

        def pill(px, py, pw, ph, label, ident):
            canvas.shadow(px + 2, py + 4, pw - 4, ph - 4, ph / 2, fade("#000000", 0.5 * alpha), 14)
            canvas.rrect(px, py, pw, ph, ph / 2, fade(theme.color("bg"), 0.98 * alpha))
            canvas.srect(px + 0.5, py + 0.5, pw - 1, ph - 1, ph / 2,
                         fade(theme.color("rim"), alpha), 1)
            canvas.text(label, px, py, pw, ph, 11.5, fade(theme.color("text"), alpha), "center")
            canvas.hit(ident, px, py, pw, ph)
            rects.append((px, py, pw, ph))

        ph = max(26.0, h * 0.82)
        py = cy - ph / 2.0
        if self.settings.get("peek_date", True):
            label = self._date_text()
            pw = max(104.0, 22.0 + len(label) * 6.4)
            pill(x - 8.0 - pw - slide, py, pw, ph, label, "peek.date")
        if self.settings.get("peek_clock", True):
            label = self._clock_text()
            pw = max(78.0, 24.0 + text_width(label, 11.5))
            pill(x + w + 8.0 + slide, py, pw, ph, label, "peek.clock")
        return rects

    def _update_hover(self, hits) -> None:
        self._hits = hits
        if self.pointer_at is None:
            self.hover = ""
            return
        x, y = self.pointer_at
        found = ""
        for ident, hx, hy, hw, hh in hits:
            if hx <= x < hx + hw and hy <= y < hy + hh:
                found = ident
        self.hover = found

    def _update_fps(self, media) -> None:
        """60 while something moves, 30 for steady ambient motion, 10 at rest."""
        moving = [self.progress, self.dim_w, self.dim_h, self.panel_anim, self.tab_anim,
                  self.peek, self.hover_alpha, self.controls, self.track_anim, self.energy,
                  self.tab_slide, self.tab_trail, self.press_anim, self.toast_anim,
                  self.caption_anim, self.caption_fade, self.hud_fill, self.bias,
                  *self.hover_rect, *self.springs.values()]
        busy = (self.typing or self._theme_mix < 1.0 or bool(self.ripples)
                or bool(self.satellites) or self.blink > 0 or self.alert > 0
                or self.flash[1] > 0 or self.hud["left"] > 0
                or not all(s.settled() for s in moving))
        ambient = self._scrolling or (
            bool(media.get("playing")) and self.settings.get("show_media_bars", True))
        rate = 60 if busy else 30 if ambient or self.hovering else 10
        self.wanted_fps = min(rate, int(self.settings.get("fps_limit", 60)))
        if self.presence["hide"]:
            self.wanted_fps = 5            # nobody can see it

    # -- collapsed face --------------------------------------------------
    def show_hud(self, kind: str, value=None, muted: bool = False,
                 seconds: float = 1.6, text: str = "", style: str = "bar") -> None:
        """A short bar in the closed pill: the volume, the brightness, anything."""
        self.hud = {"kind": str(kind), "value": value, "muted": bool(muted),
                    "left": float(seconds), "text": str(text), "style": str(style)}
        if kind not in ("caps", "power"):
            self.pinned = True

    def _draw_hud(self, canvas: Canvas, x, y, w, h, alpha: float) -> None:
        theme = self.theme
        accent = theme.color("accent")
        cy = y + h / 2.0
        icon = "mute" if self.hud["muted"] else {
            "brightness": "sun", "caps": "keyboard", "power": "power"}.get(self.hud["kind"], "volume")
        draw_icon(canvas, icon, x + 24, cy, 18, fade(theme.color("text"), alpha))
        value = self.hud["value"]
        words = str(self.hud.get("text") or "")
        if words:
            extra = f"  {int(round(float(value) * 100))}%" if isinstance(value, (int, float)) else ""
            canvas.text(words + extra, x + 40, y, max(10.0, w - 52), h, 12.5,
                        fade(theme.color("text"), alpha), "center", True)
            return
        span = max(40.0, w - 108)
        bar_x = x + 44
        if self.hud.get("style") == "segments" and isinstance(value, (int, float)):
            lit = int(round(_clamp(self.hud_fill.value) * 16))
            each = (span - 15 * 2.0) / 16
            on = theme.color("muted") if self.hud["muted"] else accent
            for index in range(16):
                canvas.rrect(bar_x + index * (each + 2.0), cy - 5, each, 10, 2,
                             fade(on if index < lit else theme.color("line"), alpha))
            label = "Muted" if self.hud["muted"] else f"{int(round(float(value) * 100))}%"
            canvas.text(label, x + w - 62, y, 48, h, 11,
                        fade(theme.color("text"), alpha), "right", True)
            return
        canvas.rrect(bar_x, cy - 3, span, 6, 3, fade(theme.color("line"), alpha))
        if isinstance(value, (int, float)):
            filled = max(6.0, span * _clamp(self.hud_fill.value))
            canvas.rrect(bar_x, cy - 3, filled, 6, 3,
                         fade(accent if not self.hud["muted"] else theme.color("muted"), alpha))
        label = "Muted" if self.hud["muted"] else (
            f"{int(round(float(value) * 100))}%" if isinstance(value, (int, float)) else "")
        canvas.text(label, x + w - 62, y, 48, h, 11,
                    fade(theme.color("text"), alpha), "right", True)

    def _pill_text(self) -> str:
        for skill in self.skills:
            value = skill.pill(self.ctx)
            if value:
                return value
        return ""

    def _draw_collapsed(self, canvas: Canvas, x, y, w, h, alpha: float, media) -> None:
        alpha = _clamp(alpha)
        cy = y + h / 2.0
        playing = bool(media.get("playing"))
        # Registered first: the buttons drawn on top of it win the click.
        canvas.hit("notch.body", x, y, w, h)
        pill = self._pill_text()
        has_media = (media.get("has_session") and self.settings.get("show_media_bars", True)
                     and "media" in self.by_id)

        if self.toast is not None and self.toast_anim.value > 0.01:
            self._draw_toast(canvas, x, y, w, h, alpha * _clamp(self.toast_anim.value))
        elif self.hud["left"] > 0:
            self._draw_hud(canvas, x, y, w, h, alpha)
        elif self.flash[1] > 0:
            canvas.text(self.flash[0], x, y, w, h, 13,
                        fade(self.theme.color("text"), alpha * min(1.0, self.flash[1] * 4)),
                        "center", True)
        elif has_media:
            caption_h = CAPTION_HEIGHT * _clamp(self.caption_anim.value)
            self._draw_mini_player(canvas, x, y, w, h - caption_h, alpha, media, pill)
            if self._caption and caption_h > 6.0:
                self._draw_caption(canvas, x, y, w, h, caption_h, alpha)
        elif pill:
            draw_icon(canvas, "clock", x + 22, cy, 15, fade(self.theme.color("accent"), alpha))
            canvas.text(pill, x, y, w, h, 15, fade(self.theme.color("text"), alpha), "center", True)
        elif self.settings.get("idle_face") == "clock":
            canvas.text(self._clock_text(), x, y, w, h, 14,
                        fade(self.theme.color("text"), alpha), "center", True)
        elif self.settings.get("idle_face") == "eyes":
            self._draw_eyes(canvas, x + w / 2.0, cy, alpha)

        # A thin track position under the mini player, and only under it: it
        # used to run through notifications and the volume bar as well.
        duration = float(media.get("duration") or 0.0)
        busy = self.toast is not None or self.hud["left"] > 0 or self.flash[1] > 0
        if has_media and duration > 0 and not busy:
            accent = self.theme.color("accent")
            span = w - 56
            done = min(1.0, live_position(media) / duration)
            canvas.rrect(x + 28, y + h - 3.5, span, 2, 1, fade(self.theme.color("line"), alpha))
            canvas.rrect(x + 28, y + h - 3.5, max(2.0, span * done), 2, 1, fade(accent, alpha))

    def _caption_text(self) -> str:
        """The first line a skill wants under the player; nothing is the norm."""
        for skill in self.skills:
            value = skill.caption(self.ctx)
            if value:
                return value
        return ""

    def _draw_caption(self, canvas: Canvas, x, y, w, h, row: float, alpha: float) -> None:
        """The lyric under the player: centred, with air, and a soft change.

        The row sits under the player at a fixed height and the notch's own
        growth uncovers it. A line replacing another rises a few pixels while
        the old one fades out, and a line too wide for the notch runs to the
        edges under a soft mask rather than being cut with an ellipsis.
        """
        body = self.theme.color("bg")
        t = _clamp(self.caption_fade.value)
        top = y + h - row
        canvas.clip(x, top, w, row)
        if self._caption_prev and t < 0.98:
            self._caption_line(canvas, self._caption_prev, x, top, w, row, body,
                               alpha * (1.0 - t), -12.0 * t)
        if self._caption:
            self._caption_line(canvas, self._caption, x, top, w, row, body,
                               alpha * (0.35 + 0.65 * t), 12.0 * (1.0 - t))
        canvas.unclip()

    def _caption_line(self, canvas: Canvas, text: str, x, top, w, row: float, body: str,
                      alpha: float, rise: float) -> None:
        """One line, centred (right for Arabic), or masked at both ends if it overflows."""
        if alpha <= 0.02 or not text:
            return
        room = w - CAPTION_TEXT_PAD * 2
        top = top + 5.0 + rise
        colour = fade(self.theme.color("text"), alpha * 0.94)
        need = measure_text(text, CAPTION_SIZE, False, 1.0, self.font_name)
        if need <= room:
            canvas.text(text, x + CAPTION_TEXT_PAD, top, room, 15.0, CAPTION_SIZE, colour,
                        "right" if rtl(text) else "center")
            return
        # Wider than the notch: keep whole words, then let the ends run under a
        # mask so the line reads as continuing rather than as being chopped.
        shown = cut_words(text, room * 1.6, CAPTION_SIZE, False, self.font_name)
        wide = measure_text(shown, CAPTION_SIZE, False, 1.0, self.font_name)
        edge = min(CAPTION_FADE, max(12.0, (wide - room) / 2.0 + 8.0), w * 0.22)
        # The mask lives inside the notch's own corners, so a masked end can
        # never paint the body colour outside the rounded shape.
        canvas.clip(x + CAPTION_INSET, top, w - CAPTION_INSET * 2.0, row)
        canvas.text(shown, x + (w - wide) / 2.0, top, wide + 2.0, 15.0, CAPTION_SIZE, colour,
                    "left")
        canvas.grad(x + CAPTION_INSET, top - 1.0, edge, 17.0, 0.0, body, fade(body, 0.0), 0)
        canvas.grad(x + w - CAPTION_INSET - edge, top - 1.0, edge, 17.0, 0.0,
                    fade(body, 0.0), body, 0)
        canvas.unclip()

    def _draw_mini_player(self, canvas: Canvas, x, y, w, h, alpha, media, pill) -> None:
        """Cover, scrolling title and live bars; hovering swaps in the controls."""
        theme = self.theme
        accent = theme.color("accent")
        text = theme.color("text")
        cy = y + h / 2.0
        playing = bool(media.get("playing"))
        controls = _clamp(self.controls.value)
        arrive = _clamp(self.track_anim.value)

        art = max(18.0, h - 14.0)
        ax, ay = x + 10.0, cy - art / 2.0 - 1
        canvas.grad(ax, ay, art, art, 7, fade(accent, alpha),
                    fade(theme.color("accent_alt"), alpha), 130)
        draw_icon(canvas, "music", ax + art / 2, ay + art / 2, art * 0.62,
                  fade(theme.color("on_accent"), alpha))
        if media.get("art"):
            canvas.image(media["art"], ax, ay, art, art, 7, alpha * arrive)

        bars_w = 5 * 3.0 + 4 * 2.4
        rest_w = bars_w + 14.0 + (text_width(pill, 11, True) + 8 if pill else 0)
        full_w = 3 * 26.0 + 10.0
        right_w = rest_w + (full_w - rest_w) * controls

        tx = ax + art + 9.0
        tw = x + w - right_w - 6.0 - tx
        title = media.get("title") or media.get("app") or "Playing"
        if media.get("artist"):
            title = f"{title} \u00b7 {media['artist']}"
        self.marquee(canvas, title, tx + (1 - arrive) * 10, y + 3, tw, h - 9, 12,
                     fade(text, alpha * (0.3 + 0.7 * arrive)))

        if controls < 0.5:
            fading = alpha * (1.0 - controls * 2)
            bx = x + w - bars_w - 14.0
            self.equalizer(canvas, bx, cy - 1, fade(accent, fading * (1.0 if playing else 0.5)),
                           height=min(18.0, h - 16))
            if pill:
                canvas.text(pill, x + w - rest_w - 4, y, rest_w - bars_w - 14, h, 11,
                            fade(text, fading), "right", True)
            canvas.hit("media.playpause", bx - 6, y + 4, bars_w + 12, h - 8)
        else:
            showing = alpha * (controls - 0.5) * 2
            cx = x + w - 24.0
            size = min(26.0, h - 8)
            for name, ident in (("next", "media.next"),
                                ("pause" if playing else "play", "media.playpause"),
                                ("prev", "media.prev")):
                primary = ident == "media.playpause"
                if primary:
                    canvas.circle(cx, cy - 1, size / 2, fade(accent, showing))
                draw_icon(canvas, name, cx, cy - 1, 11 if primary else 10,
                          fade(theme.color("on_accent") if primary else text, showing))
                canvas.hit(ident, cx - 13, cy - 1 - size / 2, 26, size)
                cx -= 28.0

    def _draw_eyes(self, canvas: Canvas, cx: float, cy: float, alpha: float) -> None:
        text = self.theme.color("text")
        # a soft bloom under the face so the black pill has some depth
        canvas.shadow(cx - 48, cy - 9, 96, 18, 9,
                      fade(self.theme.color("accent"), 0.16 * alpha), 22)
        blink = 0.14 if self.blink > 0 else 1.0
        sleeping = self.idle > 90
        breathe = 1.0 + 0.05 * math.sin(self.time * 1.7)
        height = 16.0 * blink * (0.32 if sleeping else 1.0) * breathe
        width = 7.0
        strength = alpha * (0.85 if sleeping else 1.0)
        for side in (-1, 1):
            look = 0.0
            if self.pointer_at is not None:
                look = max(-1.0, min(1.0, (self.pointer_at[0] - cx) / 90.0)) * 5.0
            ex = cx + side * 15.0 - width / 2.0 + look
            canvas.grad(ex, cy - height / 2, width, height, width / 2,
                        fade(text, strength), fade(text, strength * 0.66), 90)

    # -- expanded face ---------------------------------------------------
    def _draw_expanded(self, canvas: Canvas, x, y, w, h, alpha: float) -> None:
        alpha = _clamp(alpha)
        accent = self.theme.color("accent")
        padding = 16.0
        compact = bool(self.settings.get("compact_tabs", False))

        close_x = x + w - 24.0
        close_y = y + 18.0
        close_hover = self.hot("notch.close")
        canvas.circle(close_x, close_y, 10.0,
                      fade(self.theme.color("card_alt"), alpha * (1.0 if close_hover else 0.7)))
        draw_icon(canvas, "close", close_x, close_y, 11.0,
                  fade(self.theme.color("text" if close_hover else "muted"), alpha))
        canvas.hit("notch.close", close_x - 12.0, close_y - 12.0, 24.0, 24.0)

        tabs = list(self.tabs) + ["settings"]
        header_y = y + (8 if compact else 12)
        header_h = 24.0 if compact else 30.0
        icon_size = 24.0 if compact else 30.0
        gap = 6.0 if compact else 8.0
        total = len(tabs) * icon_size + max(0, len(tabs) - 1) * gap
        cursor = x + (w - total) / 2.0
        step = icon_size + gap
        front, back = self.tab_slide.value, self.tab_trail.value
        left = cursor + min(front, back) * step
        right = cursor + max(front, back) * step + icon_size
        canvas.rrect(left, header_y, right - left, header_h, 10, fade(accent, alpha * 0.20))
        for index, tab in enumerate(tabs):
            active = tab == self.active or (tab == "settings" and self.settings_open)
            reveal = _clamp((alpha - index * 0.05) / 0.6)
            tint = alpha * reveal
            name = "gear" if tab == "settings" else (
                self.by_id[tab].icon if tab in self.by_id else "circle")
            colour = fade(self.theme.color("text"), tint) if active else fade(
                self.theme.color("muted"), tint * 0.85)
            draw_icon(canvas, name, cursor + icon_size / 2, header_y + header_h / 2 - 1,
                      14 if compact else 17, colour)
            canvas.hit(f"tab:{tab}", cursor, header_y, icon_size, header_h)
            cursor += icon_size + gap

        body_y = header_y + header_h + (8 if compact else 10)
        body = Box(x + padding, body_y, w - padding * 2, y + h - body_y - 14)

        self.drag_payload.clear()          # skills register what is draggable as they draw
        fade_in = _clamp(self.tab_anim.value)
        content_alpha = alpha * (0.35 + 0.65 * fade_in)

        skill = self.by_id.get(self.active)
        if skill is None:
            canvas.text("No skills installed. Drop a folder into skills/.", body.x, body.y,
                        body.w, body.h, 13, fade(self.theme.color("muted"), alpha), "center")
            return
        if skill.error:
            canvas.text(f"{skill.name}: {skill.error.splitlines()[0][:70]}", body.x, body.y,
                        body.w, body.h, 11.5, fade(self.theme.color("danger"), alpha), "center")
            return

        # Content slides in from the side of the tab you picked, and is clipped to
        # the notch so a long list can never spill onto the desktop.
        clip = (x + 4, body_y - 6, w - 8, max(0.0, y + h - body_y))
        body.x += (1.0 - fade_in) * 22.0 * self.tab_direction
        first_hit = len(canvas.hits)
        canvas.clip(*clip)
        rendered = False
        if skill.id == "notifications" and skill.instance is not None:
            try:
                from .notification_ui import draw_notification_skill
                rendered = draw_notification_skill(skill.instance, self.ctx, canvas, body)
            except Exception as exc:
                self.log("notification renderer: " + str(exc))
        if not rendered and not skill.draw(self.ctx, canvas, body):
            data = skill.state(self.ctx)
            data.setdefault("time", self.time)
            render_view(skill.view, data, self.theme, body, canvas, content_alpha,
                        prefix=skill.id + ".", progress=alpha, notch=self)
        canvas.unclip()

        kept = []
        for ident, hx, hy, hw, hh in canvas.hits[first_hit:]:
            if hy + hh > clip[1] + clip[3] + 1:
                continue
            # A field declared in view.json is already named for its skill
            # ("input:note.write"), so prefixing it again would hide it from
            # the click that focuses it.
            if ident.startswith("input:"):
                pass
            elif not ident.startswith(skill.id + "."):
                ident = f"{skill.id}.{ident}"
            kept.append([ident, hx, hy, hw, hh])
        canvas.hits[first_hit:] = kept
