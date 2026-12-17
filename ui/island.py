"""
The notch.

A small pill at the top of the screen that lives on springs: it leans toward
you on hover, peeks a line of text when something happens, and opens into a
panel with chat, media and system control. It is also the "host" the panels
talk to (send, rate, approve, notify, run_async ...), so they never reach into
each other.
"""
from __future__ import annotations

import math
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget,
)

from core import ui_state
from core.bus import (ANSWER, APPROVE, CAMERA, FEEDBACK, LEARNED, MEDIA, MOOD, NOTIFY, STATE, STT,
                      SYSTEM, TOAST, USER_INPUT)
from ui import icons
from ui import shape as shape_module
from senses.audio_meter import AudioMeter
from senses.camera import Camera
from senses.tts import Speaker
from senses.voice import Voice
from core import i18n
from core.i18n import tr, tr_text
from core.mood_clock import ambient_mood
from core.lang import detect
from senses.system import battery_state
from ui.badge import draw_badge
from ui.bubble import Bubble
from ui.chat_panel import ChatPanel
from ui.controls import IconButton, TabBar
from ui import localize
from ui.confetti import Confetti
from ui.eyes import Eyes
from ui.media_panel import MediaPanel
from ui.motion import Spring, clamp, lerp
from ui.notify_panel import NotifyPanel
from ui.pager import Pager
from ui.search_view import SearchView
from ui.shape import island_path
from ui.system_panel import SystemPanel
from ui.theme import mix, qcolor
from ui.waveform import Bars, draw_levels, draw_wave

SECTIONS = (
    ("chat", "chat", "الشات"),
    ("media", "media", "الميديا"),
    ("system", "system", "النظام"),
    ("notify", "bell", "الإشعارات"),
)
DAYS_AR = ("الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
HEADER_H = 54
PAD = 14
NOTE_QUEUE_MAX = 40


class Bridge(QObject):
    """Bus handlers run on other threads; these signals bring everything onto the UI thread."""

    answer = Signal(dict)
    media = Signal(dict)
    system = Signal(dict)
    toast = Signal(str)
    state = Signal(str)
    mood = Signal(dict)
    learned = Signal(dict)
    notify = Signal(dict)
    stt = Signal(dict)
    camera = Signal(dict)
    call = Signal(object)


class Island(QWidget):
    def __init__(self, rt, themes, log, sense, controller, media_sensor, system_sensor, root) -> None:
        super().__init__()
        self.rt = rt
        self.bus = rt.bus
        self.settings = rt.settings
        self.themes = themes
        self.log = log
        self.sense = sense
        self.controller = controller
        self.media_sensor = media_sensor
        self.system_sensor = system_sensor
        self.root = root

        ui = self.settings.get("ui", {})
        self.theme = themes.get(ui.get("theme"))
        self.shape_mode = ui.get("shape", shape_module.ATTACHED)
        self.state = "IDLE"
        self.waiting = False
        self.is_open = False
        self.hovering = False
        self.phase = 0.0
        self.section = "chat"
        self.peek_text = ""
        self.peek_until = 0.0
        self.media_playing = False
        self.media_title = ""
        self.media_app = ""
        self.listening = False
        self.mic_muted = bool(((self.settings.get('sensors', {}) or {}).get('microphone', {}) or {}).get('muted', False))
        self.face: tuple[float, float, float] | None = None       # x, y, when seen
        self.absent_since = time.time()
        self.last_greet = 0.0
        self.note: dict | None = None
        self.note_queue: list[dict] = []
        self.note_until = 0.0
        self._notes_state = ""
        self.search_view = None
        self.last_search: dict = {}
        self._swipe_from: float | None = None
        self.settings_window = None
        self.chat_bubble = None
        self.quit_callback = None
        self._last_touch = time.time()
        self._last_tick = time.perf_counter()
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="echo-ui")

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        self.bridge = Bridge()
        self.meter = AudioMeter()
        self.bars = Bars(9)
        self.mini = Bars(4)                  # the little proof-of-play bars in the minimised pill
        self.voice = Voice(self.bus, root, self.settings)
        self.speaker = Speaker()
        self.voice_state = "idle"            # idle | wake | listening | muted
        self.voice_turn = False             # the message in flight was spoken, so answer out loud
        self.auto_opened = False
        self.user_lang = "ar"
        self.camera = Camera(self.bus, self.settings, root)
        self.eyes = Eyes(ui.get("eyes") or {})
        self._read_geometry()
        self.w = Spring(self.closed_w, stiffness=380, damping=26)
        self.h = Spring(self.closed_h, stiffness=380, damping=26)
        self.openness = Spring(0.0, stiffness=300, damping=30, precision=0.004)
        self.morph = Spring(0.0, stiffness=170, damping=17, precision=0.004)     # eyes -> media bars
        self.resize(self.closed_w, self.closed_h)

        self.confetti = Confetti()
        self._ambient_at = 0.0
        self._sent_times: list[float] = []
        self._started = time.time()

        self._build()
        self._wire()
        self._place()
        localize.apply(self)

        self.clock = QTimer(self)
        self.clock.setInterval(16)
        self.clock.timeout.connect(self._tick)
        self.clock.start()
        from core import perf
        self.stall_watch = perf.StallWatch(root / "data" / "perf.log")          # why it froze, written down
        if (self.settings.get("performance") or {}).get("stall_watch", True):
            self.stall_watch.start(self)

        self.set_section(ui_state.load(root).get("section", "chat"), save=False)
        if (self.settings.get("sensors", {}).get("camera", {}) or {}).get("enabled"):
            QTimer.singleShot(1200, lambda: self.set_camera(True))
        QTimer.singleShot(1400, self.start_voice)
        if (self.settings.get("notifications", {}) or {}).get("windows"):
            QTimer.singleShot(1500, self._start_windows_notifications)

    # -- configuration -----------------------------------------------------------
    def _read_geometry(self) -> None:
        ui = self.settings.get("ui", {})
        closed, attention, opened = ui.get("closed", {}), ui.get("attention", {}), ui.get("open", {})
        self.closed_w, self.closed_h = int(closed.get("width", 120)), int(closed.get("height", 36))
        self.closed_r = int(closed.get("radius", 18))
        self.att_w, self.att_h = int(attention.get("width", 168)), int(attention.get("height", 40))
        self.att_r = int(attention.get("radius", 20))
        self.open_w, self.open_h = int(opened.get("width", 600)), int(opened.get("height", 372))
        self.open_r = int(opened.get("radius", 26))
        self.peek_cfg = ui.get("peek", {}) or {}
        eyes_cfg = ui.get("eyes", {}) or {}
        self.sleep_after = max(0.5, float(eyes_cfg.get("sleep_after_minutes", 8))) * 60.0
        self.night_only = bool(eyes_cfg.get("night_only", True))
        self.night = (int(eyes_cfg.get("night_start_hour", 23)), int(eyes_cfg.get("night_end_hour", 6)))
        self.close_on_blur = bool(ui.get("close_on_blur", True))
        self.closed_view = ui.get("closed_view", "eyes")
        self.media_takeover = bool(ui.get("media_takeover", True))
        media_cfg = ui.get("media", {}) or {}
        self.media_show_title = bool(media_cfg.get("show_title", False))
        self.media_idle_waveform = bool(media_cfg.get("waveform_when_idle", True))
        notes = self.settings.get("notifications", {}) or {}
        self.notes_enabled = bool(notes.get("enabled", True))
        self.note_ms = max(1500, int(notes.get("duration_ms", 4200)))
        self.rt.notifications.configure(self.settings)

    def _screen(self):
        screens = QApplication.screens()
        index = int(self.settings.get("ui", {}).get("screen", 0))
        return screens[index] if 0 <= index < len(screens) else QApplication.primaryScreen()

    def _place(self) -> None:
        geo = self._screen().geometry()
        self.screen_geo = geo
        w, h = int(round(self.w.value)), int(round(self.h.value))
        self.setGeometry(geo.left() + (geo.width() - w) // 2, geo.top() + shape_module.top_offset(self.shape_mode), w, h)

    # -- widgets -----------------------------------------------------------------
    def _build(self) -> None:
        self.content = QWidget(self)
        self.content.setFixedSize(self.open_w, self.open_h)
        self.fade = QGraphicsOpacityEffect(self.content)
        self.content.setGraphicsEffect(self.fade)
        self.content.hide()

        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(PAD, 0, PAD, PAD)
        layout.setSpacing(6)

        self.header = QWidget(self.content)
        self.header.setFixedHeight(HEADER_H)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(0, 8, 0, 6)
        head.setSpacing(8)
        head.addSpacing(64)                                   # the eyes are painted here
        self.status = QLabel("", self.header)
        head.addWidget(self.status, 1)
        self.tabs = TabBar([(k, i, tr(l)) for k, i, l in SECTIONS], self.theme, self.header)
        self.tabs.changed.connect(self.set_section)
        head.addWidget(self.tabs)
        head.addStretch(0)
        self.settings_button = IconButton("settings", self.theme, size=32, tip="الإعدادات", parent=self.header)
        self.settings_button.clicked.connect(self.open_settings)
        self.collapse_button = IconButton("chevron", self.theme, size=32, tip="اقفل (Esc)", parent=self.header)
        self.collapse_button.clicked.connect(self.close_island)
        head.addWidget(self.settings_button)
        head.addWidget(self.collapse_button)
        layout.addWidget(self.header)

        self.pager = Pager(self.content)
        self.chat_panel = ChatPanel(self, compact=True)
        self.media_panel = MediaPanel(self)
        self.system_panel = SystemPanel(self)
        self.notify_panel = NotifyPanel(self)
        for page in (self.chat_panel, self.media_panel, self.system_panel, self.notify_panel):
            self.pager.add(page)
        layout.addWidget(self.pager, 1)
        self.apply_theme(self.theme)

    def _wire(self) -> None:
        bridge, bus = self.bridge, self.bus
        bridge.answer.connect(self._on_answer)
        bridge.media.connect(self._on_media)
        bridge.toast.connect(lambda text: self.peek(text))
        bridge.state.connect(self.set_state)
        bridge.mood.connect(self._on_mood)
        bridge.learned.connect(self._on_learned)
        bridge.notify.connect(self._on_notify)
        bridge.stt.connect(self._on_stt)
        bridge.camera.connect(self._on_camera)
        bridge.call.connect(lambda fn: fn())
        bus.on(ANSWER, lambda **p: bridge.answer.emit(p))
        bus.on(MEDIA, lambda **p: bridge.media.emit(p))
        bus.on(SYSTEM, lambda **p: bridge.system.emit(p))
        bus.on(TOAST, lambda text="", **_: bridge.toast.emit(text))
        bus.on(STATE, lambda state="IDLE", **_: bridge.state.emit(state))
        bus.on(MOOD, lambda **p: bridge.mood.emit(p))
        bus.on(LEARNED, lambda **p: bridge.learned.emit(p))
        bus.on(NOTIFY, lambda **p: bridge.notify.emit(p))
        bus.on(STT, lambda **p: bridge.stt.emit(p))
        bus.on(CAMERA, lambda **p: bridge.camera.emit(p))
        self.themes.watch(self._themes_changed)

    # -- host API (used by the panels) -------------------------------------------
    def send(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self._touch()
        if text.startswith("/notify "):                      # handy for trying the notch out
            self.rt.notifications.post("echo", "تنبيه", text[8:].strip())
            return
        if text.strip() == "/clear":
            self.log.clear()
            return
        self.user_lang = detect(text, self.user_lang)
        self._sent_times.append(time.time())
        self.log.add("user", text)
        self.waiting = True
        self.set_state("THINKING")
        self.bus.emit(USER_INPUT, text=text)

    def rate(self, entry: dict, good: bool) -> None:
        self.log.update(entry, rated="up" if good else "down")
        self.bus.emit(FEEDBACK, prompt=entry.get("prompt", ""), reply=entry.get("text", ""),
                      source=entry.get("source", ""), good=good)
        self.eyes.set_mood("love" if good else "sadness", 0.6, 2.5)
        self.notify("شكراً، اتعلمت ✓" if good else "تمام، مش هكررها", 1800)

    def approve(self, entry: dict, approved: bool) -> None:
        meta = entry.get("meta") or {}
        self.log.update(entry, actions=None, resolved="done" if approved else "cancelled")
        self.waiting = True
        self.bus.emit(APPROVE, skill=meta.get("skill", ""), args=meta.get("args") or {}, approved=approved)

    def notify(self, text: str, ms: int = 2400) -> None:
        self.peek(text, ms)

    def run_async(self, fn, then=None, notify: bool = False) -> None:
        """Run fn off the UI thread; `then()` and an optional toast of its result come back on it."""
        def job() -> None:
            try:
                result = fn()
            except Exception as error:
                result = f"{type(error).__name__}: {error}"
            def finish() -> None:
                if notify and isinstance(result, str) and result:
                    self.notify(result)
                if then is not None:
                    then()
            self.bridge.call.emit(finish)
        self._pool.submit(job)

    def poll_media(self) -> None:
        self.media_sensor.poll_now()

    def poll_system(self) -> None:
        self.system_sensor.poll_now()

    # -- state -------------------------------------------------------------------
    def set_state(self, state: str) -> None:
        self.state = state
        self.eyes.set_state(state)
        self.update()

    def _back_to_idle(self) -> None:
        if self.state in ("SPEAKING", "ALERT", "ATTENTION") and not self.waiting:
            self.set_state("IDLE")

    def _touch(self) -> None:
        self._last_touch = time.time()
        self.eyes.touch()

    def _is_night(self) -> bool:
        hour = time.localtime().tm_hour
        start, end = self.night
        return hour >= start or hour < end if start > end else start <= hour < end

    # -- bus handlers (UI thread) --------------------------------------------------
    def _on_answer(self, payload: dict) -> None:
        ok, text, error = bool(payload.get("ok")), payload.get("text") or "", payload.get("error") or ""
        source = payload.get("source") or "mock"
        self.waiting = False
        entry_text = text if ok else (error or "حصلت مشكلة.")
        extra: dict = {"source": source, "prompt": payload.get("prompt") or None}
        meta = payload.get("meta") or {}
        if source == "approval":
            extra["actions"] = True
            extra["meta"] = {"skill": meta.get("skill"), "args": meta.get("args") or {}}
        elif source == "search":
            extra["meta"] = {"query": meta.get("query", "")}
            self.show_search(meta.get("query", ""), meta.get("results") or [], response=dict(meta))
        elif meta:
            extra["meta"] = meta
        self.log.add("echo", entry_text, **extra)
        if ok and ((source == "skill" and meta.get("ok")) or (source == "search" and meta.get("results"))):
            self.celebrate()
        self.set_state("SPEAKING" if ok else "ALERT")
        QTimer.singleShot(2600, self._back_to_idle)
        if not self.is_open and source != "search":
            self.peek(entry_text)
        speak_all = bool(((self.settings.get("sensors", {}) or {}).get("speech", {}) or {}).get("speak_replies", False))
        if ok and source not in ("search", "approval") and (self.voice_turn or speak_all):
            self.speak(entry_text, detect(entry_text, self.user_lang))
        self.voice_turn = False

    def _on_media(self, payload: dict) -> None:
        before_title, before_playing = self.media_title, self.media_playing
        self.media_playing = bool(payload.get("playing"))
        self.media_title = payload.get("title") or ""
        current = payload.get("current")
        sessions = payload.get("sessions") or []
        chosen = next((s for s in sessions if s.get("id") == current), sessions[0] if sessions else {})
        self.media_app = chosen.get("app") or ""
        position = chosen.get("position")
        if position is not None and chosen.get("playing") and chosen.get("stamp"):
            position = float(position) + max(0.0, time.time() - float(chosen["stamp"])) * float(chosen.get("rate") or 1.0)
        self.meter.set_track(position, self.media_app)                  # the clock tier follows the track
        if self.media_playing:
            self.meter.set_playing(True)                 # opens the device once, never blocks the UI thread
        else:
            self.meter.set_playing(False)
        if (not self.is_open and self.media_playing and self.media_title and not self.media_takeover
                and self.media_title != before_title and self.peek_cfg.get("enabled", True)):
            self.peek("♪ " + self.media_title)
        elif self.media_playing and not before_playing:
            self.eyes.poke()

    # -- notifications ---------------------------------------------------------------
    def _on_notify(self, item: dict) -> None:
        if not self.notes_enabled:
            return
        if self.is_open and self.section == "notify":
            self.notify_panel.refresh()
        self.note_queue.append(item)                # queued while the notch is open too: nothing is dropped
        del self.note_queue[:-NOTE_QUEUE_MAX]        # ...unless a flood arrives; the list panel keeps every one
        self.eyes.poke()

    def _start_windows_notifications(self) -> None:
        from senses.notifications import WindowsNotifications
        self.win_notes = WindowsNotifications(self.rt.notifications)
        self.win_notes.start()
        self._watch_windows_notes()

    def _watch_windows_notes(self) -> None:
        """Say once, in one line, what happened to the Windows listener - never a traceback."""
        notes = getattr(self, "win_notes", None)
        if notes is None or notes.state == self._notes_state:
            return
        self._notes_state = notes.state
        if notes.state in ("denied", "asking", "missing", "failed"):
            self.notify(notes.status_line(), 5200)
        self.notify_panel.refresh()                     # the panel header carries the same one line

    def _note_span(self, item: dict) -> float:
        """Seconds a notification stays: the configured time, longer for longer text, shorter when many wait."""
        extra = min(4.0, len(item.get("body", "")) * 0.03)
        crowd = 0.55 if len(self.note_queue) >= 3 else 1.0
        return max(1.5, (self.note_ms / 1000.0 + extra) * crowd)

    def _sync_windows_notifications(self) -> None:
        """Switch the Windows listener on or off as soon as the setting changes (no restart needed)."""
        wanted = bool((self.settings.get("notifications", {}) or {}).get("windows"))
        notes = getattr(self, "win_notes", None)
        if wanted and notes is None:
            self._start_windows_notifications()
        elif wanted and notes is not None and not notes.running and notes.state in ("off", "asking", "denied", "failed"):
            notes.restart()
        elif not wanted and notes is not None:
            notes.stop()

    def retry_windows_notifications(self) -> None:
        notes = getattr(self, "win_notes", None)
        if notes is None:
            self._start_windows_notifications()
        else:
            self._notes_state = ""
            notes.restart()

    def _next_note(self) -> None:
        if self.note is None and self.note_queue and not self.is_open:
            if self.speaker.speaking or self.waiting:       # never over a spoken turn or a pending reply
                return
            self.note = self.note_queue.pop(0)
            span = self._note_span(self.note)
            self.note_until = time.time() + span
            self.set_state("ATTENTION")
            QTimer.singleShot(int(span * 1000) + 200, self._back_to_idle)

    # -- voice ---------------------------------------------------------------------------
    def _mic_cfg(self) -> dict:
        return (self.settings.get("sensors", {}) or {}).get("microphone", {}) or {}

    def toggle_listening(self) -> None:
        """The mic button: start listening now, or stop if already listening."""
        if self.voice_state == "listening":
            self.voice.start("wake") if self._mic_cfg().get("wake_word") else self.voice.stop()
            return
        if not self._mic_cfg().get("enabled"):
            self.notify("فعّل الميكروفون الأول من الإعدادات ← الصوت والكاميرا", 3600)
            return
        self.speaker.stop()
        self.voice.listen()

    def toggle_mute(self) -> None:
        self.mic_muted = not self.mic_muted
        self.voice.set_muted(self.mic_muted)
        self._mic_cfg()["muted"] = self.mic_muted
        self.settings.setdefault("sensors", {}).setdefault("microphone", {})["muted"] = self.mic_muted
        from core import config as config_module
        config_module.save(self.settings)
        for panel in self._chats():
            panel.set_muted(self.mic_muted)
        self.notify("الميكروفون مكتوم 🔇" if self.mic_muted else "الميكروفون شغّال 🎙️", 1800)

    def _chats(self) -> list:
        return [self.chat_panel] + ([self.full_chat] if self.chat_bubble is not None else [])

    def start_voice(self) -> None:
        """Called at launch: arm the wake word when the user asked for it."""
        cfg = self._mic_cfg()
        self.voice.muted = self.mic_muted
        if cfg.get("enabled") and cfg.get("wake_word"):
            self.voice.start("wake")

    def _on_stt(self, payload: dict) -> None:
        kind, text = payload.get("kind"), payload.get("text") or ""
        panels = self._chats()
        if kind == "state":
            self.voice_state = text
            self.listening = text == "listening"
            for panel in panels:
                panel.set_listening(self.listening)
            if self.listening:
                self.set_state("LISTENING")
            elif not self.waiting:
                self.set_state("IDLE")
                if self.auto_opened and self.is_open and not self.speaker.speaking:
                    QTimer.singleShot(5000, self._close_if_auto)
        elif kind == "wake":
            self.eyes.poke()
            self.eyes.set_mood("curiosity", 0.9, 3.0)
            if not self.is_open:
                self.auto_opened = True
                self.open_island()
            self.set_section("chat")
        elif kind == "partial":
            for panel in panels:
                panel.set_partial(text)
        elif kind == "final":
            for panel in panels:
                panel.set_partial("")
            self.voice_turn = True
            self.user_lang = detect(text, self.user_lang)
            self.voice.set_language(self.user_lang)
            if self._mic_cfg().get("auto_send", True):
                self.send(text)
            else:
                self.chat_panel.set_partial(text)
        elif kind == "error":
            self.listening = False
            self.notify(text, 5200)
            self.log.add("echo", text, source="none")

    def _close_if_auto(self) -> None:
        if self.auto_opened and self.voice_state != "listening" and not self.speaker.speaking and not self.waiting:
            self.auto_opened = False
            self.close_island()

    # -- speaking back -------------------------------------------------------------------
    def speak(self, text: str, lang: str) -> None:
        """Read a reply aloud; the mic is held meanwhile, and a conversation keeps going afterwards."""
        speech = (self.settings.get("sensors", {}) or {}).get("speech", {}) or {}
        conversation = bool(self._mic_cfg().get("conversation", True)) and self.voice_turn
        self.voice.hold(True)

        def finished() -> None:
            self.voice.hold(False)
            if conversation and self.voice.running and not self.mic_muted:
                self.voice.listen()                    # keep the conversation going without the wake word
            self.bridge.call.emit(self._back_to_idle)
        if not self.speaker.speak(text, lang, on_done=finished):
            self.voice.hold(False)

    def set_camera(self, on: bool) -> bool:
        if on:
            ok = self.camera.start()
            if not ok:
                self.notify(self.camera.last_error or "مقدرتش أشغل الكاميرا", 4200)
            return ok
        self.camera.stop()
        self.face = None
        return True

    def _on_camera(self, payload: dict) -> None:
        cfg = self.settings.get("sensors", {}).get("camera", {}) or {}
        if payload.get("present"):
            self.face = (float(payload.get("x", 0.0)), float(payload.get("y", 0.0)), time.time())
            expr = payload.get("expr")
            self.eyes.set_mimic(expr if (expr and cfg.get("mimic", True)) else None)
            if payload.get("changed"):
                away = time.time() - self.absent_since
                if cfg.get("greet", True) and away > 120 and time.time() - self.last_greet > 600:
                    self.last_greet = time.time()
                    self.peek("أهلاً بيك 👋", 2600)
                if away > 20:
                    self.eyes.welcome()                      # quick wake, two blinks, a small wave
        else:
            self.face = None
            self.absent_since = time.time()
            self.eyes.set_mimic(None)

    # -- search --------------------------------------------------------------------------
    def show_search(self, query: str, results: list[dict], error: str = "", response: dict | None = None) -> None:
        self.last_search = {"query": query, "results": results, "response": response, "error": error}
        if self.search_view is None:
            self.search_view = SearchView(self.theme, getattr(self.rt, "search_history", None))
            self.search_view.submitted.connect(self.run_search)
        view = self.search_view
        view.show_results(query, results, error, response)
        if not view.isVisible():
            view.show_centered(self._notch_rect())
            self.close_island()
        if response and results and not error:
            self._ai_summary(query, response)

    def reopen_search(self) -> None:
        """Bring back the last search bubble (menu / tray), or an empty one with the recent queries."""
        last = self.last_search
        if last:
            self.show_search(last["query"], last["results"], last.get("error", ""), last.get("response"))
        else:
            if self.search_view is None:
                self.search_view = SearchView(self.theme, getattr(self.rt, "search_history", None))
                self.search_view.submitted.connect(self.run_search)
            self.search_view.show_centered(self._notch_rect())
            self.close_island()

    def _ai_summary(self, query: str, response: dict) -> None:
        """Optional: ask the provider for a short summary of the snippets and add it to the answer card."""
        if not (self.settings.get("search", {}) or {}).get("ai_summary", False):
            return
        response = {**response, "query": query}

        def done() -> None:
            text = box.get("text", "")
            if text and self.search_view is not None and self.search_view.current_query == query:
                self.search_view.set_summary(text)
        box: dict = {}

        def work() -> str:
            box["text"] = self.rt.summarize_search(response)
            return ""
        self.run_async(work, then=done)

    def run_search(self, query: str) -> None:
        query = (query or "").strip()
        if not query:
            return
        if self.search_view is not None and self.search_view.isVisible():
            self.search_view.show_busy(query)
        limit = int((self.settings.get("search", {}) or {}).get("limit", 8))
        box: dict = {}

        def work() -> str:
            try:
                box["response"] = self.rt.search(query, limit)
            except Exception as error:
                box["error"] = str(error) or "البحث مشتغلش"
            return ""

        def done() -> None:
            response = box.get("response") or {}
            self.show_search(query, response.get("results") or [], box.get("error", ""), response or None)
        self.run_async(work, then=done)

    def _on_mood(self, payload: dict) -> None:
        dim = payload.get("mood")
        if dim:
            self.eyes.set_mood(dim, float(payload.get("strength") or 0.6))

    def celebrate(self) -> None:
        """A small silent confetti burst when something finishes."""
        if not (self.settings.get("ui", {}) or {}).get("celebrate", True):
            return
        self.confetti.burst(self.width() / 2, self.height() * (0.55 if not self.is_open else 0.2),
                            count=34 if not self.is_open else 48)
        self.eyes.set_mood("joy", 1.0, 2.2)

    def _ambient_mood(self) -> None:
        """Every minute, let the time of day and your usage colour echo's mood a little."""
        now = time.time()
        if now - self._ambient_at < 60:
            return
        self._ambient_at = now
        if not (self.settings.get("ui", {}) or {}).get("mood_clock", True) or self.eyes._mood_left > 0:
            return
        self._sent_times = [t for t in self._sent_times if now - t < 3600]
        mood = ambient_mood(datetime.now(), len(self._sent_times), (now - self._started) / 60.0,
                            (now - self._last_touch) / 60.0)
        if mood:
            self.eyes.set_mood(mood[0], mood[1], 25.0)

    def _on_learned(self, payload: dict) -> None:
        total = int(payload.get("total") or 0)
        if total:
            self.peek(f"اتعلمت {total} حاجة جديدة ✨", 2600)
            self.eyes.set_mood("curiosity", 0.8, 3.0)
            self.celebrate()

    def peek(self, text: str, ms: int | None = None) -> None:
        """Show a line of text in the closed pill for a moment."""
        if self.is_open or not text or not self.peek_cfg.get("enabled", True):
            return
        text = tr_text(" ".join(str(text).split()))
        self.peek_text = text if len(text) <= 46 else text[:44] + "…"
        self.peek_until = time.time() + (ms or int(self.peek_cfg.get("duration_ms", 3200))) / 1000.0
        self.eyes.poke()

    # -- sections ------------------------------------------------------------------
    def set_section(self, name: str, save: bool = True) -> None:
        keys = [key for key, _, _ in SECTIONS]
        if name not in keys:
            name = "chat"
        self.section = name
        if save:                                                      # a real click, not the restore at startup
            self.rt.usage.hit("section", name)
        self.tabs.set_active(name)
        self.pager.set_index(keys.index(name), animate=self.is_open)
        if name == "media":
            self.poll_media()
        elif name == "system":
            self.poll_system()
        elif name == "notify" and getattr(self, "win_notes", None) is not None:
            self.win_notes.poke()
        if save:
            ui_state.save(self.root, section=name)
        if name == "chat" and self.is_open:
            QTimer.singleShot(60, self.chat_panel.focus_input)

    # -- opening and closing ---------------------------------------------------------
    def open_island(self) -> None:
        if self.is_open:
            return
        self.is_open = True
        self.peek_text = ""
        self.content.show()
        self.eyes.poke()
        self.activateWindow()
        self.raise_()
        self.setFocus()
        if self.section == "chat":
            QTimer.singleShot(80, self.chat_panel.focus_input)

    def close_island(self) -> None:
        if not self.is_open:
            return
        self.is_open = False
        self.set_state("IDLE")

    def toggle(self) -> None:
        self.close_island() if self.is_open else self.open_island()

    def _bubble_visible(self) -> bool:
        return any(w is not None and w.isVisible() for w in (self.settings_window, self.chat_bubble, self.search_view))

    def _notch_rect(self) -> QRect:
        """Where the closed pill sits, in screen coordinates: bubbles grow out of it."""
        geo = self._screen().geometry()
        return QRect(geo.left() + (geo.width() - self.closed_w) // 2,
                     geo.top() + shape_module.top_offset(self.shape_mode), self.closed_w, self.closed_h)

    def open_chat_bubble(self) -> None:
        source = self._notch_rect()
        if self.chat_bubble is None:
            self.chat_bubble = Bubble(self.theme, "echo", (480, 620))
            self.full_chat = ChatPanel(self, compact=False)
            self.chat_bubble.set_content(self.full_chat)
        self.chat_bubble.show_centered(source)
        self.full_chat.focus_input()
        self.close_island()

    def ensure_settings(self):
        """The settings window, built once. It is also built ahead of time, in idle moments, so the
        first click only has to show it."""
        if self.settings_window is None:
            from ui.settings_window import SettingsWindow
            self.settings_window = SettingsWindow(self)
        return self.settings_window

    def prewarm_settings(self, delay_ms: int = 2500) -> None:
        QTimer.singleShot(delay_ms, self._prewarm_settings)

    def _prewarm_settings(self) -> None:
        if self.settings_window is None and not self.is_open:
            try:
                self.ensure_settings()
            except Exception as error:                  # never let a warm-up break the notch
                print(f"[settings] prewarm failed: {error}")

    def open_settings(self) -> None:
        window = self.ensure_settings()
        if window.isVisible() and not window._closing:   # a second click while it is open or opening
            window.show_centered(None)
            return
        window.show_centered(self._notch_rect())
        self.close_island()

    def apply_settings(self) -> None:
        """Re-read geometry, shape and theme from the settings dict (the settings window calls this)."""
        ui = self.settings.get("ui", {})
        self.shape_mode = ui.get("shape", shape_module.ATTACHED)
        self._read_geometry()
        self.eyes.configure(ui.get("eyes") or {})
        self.content.setFixedSize(self.open_w, self.open_h)
        self.media_panel.set_idle_waveform(self.media_idle_waveform)
        poll_ms = int((ui.get("media") or {}).get("poll_ms", 2000))
        self.media_sensor.poll_ms = max(500, poll_ms)
        self.media_sensor.album_art = bool((ui.get("media") or {}).get("album_art", True))
        self.media_sensor.poke()
        self._sync_windows_notifications()
        always_on_top = bool(self.settings.get("app", {}).get("always_on_top", True))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, always_on_top)
        if self.isVisible():
            self.show()
        wanted = self.themes.get(ui.get("theme"))
        if wanted is not self.theme:
            self.apply_theme(wanted)
        self._place()
        self.update()

    def _themes_changed(self) -> None:
        self.bridge.call.emit(lambda: self.apply_theme(self.themes.get(self.settings.get("ui", {}).get("theme"))))

    def apply_theme(self, theme) -> None:
        self.theme = theme
        self.content.setStyleSheet(theme.qss())
        self.status.setFont(theme.qfont(9.5, 500))
        self.status.setStyleSheet(f"color:{theme.muted}; background:transparent;")
        for part in (self.tabs, self.settings_button, self.collapse_button,
                     self.chat_panel, self.media_panel, self.system_panel, self.notify_panel):
            part.set_theme(theme)
        for window in (self.settings_window, self.chat_bubble, self.search_view):
            if window is not None:
                window.set_theme(theme)
        if self.chat_bubble is not None:
            self.full_chat.set_theme(theme)
        self.update()

    # -- animation loop ----------------------------------------------------------------
    def _closed_mode(self) -> str:
        """What the closed pill shows right now: note > peek > media > the view chosen in settings."""
        now = time.time()
        if self.note is not None and now < self.note_until:
            return "note"
        if self.peek_text and now < self.peek_until:
            return "peek"
        if self.media_takeover and self.media_playing:
            return "media"
        return self.closed_view if self.closed_view in ("eyes", "clock", "battery", "date", "stats") else "eyes"

    def _target_size(self) -> tuple[int, int]:
        if self.is_open:
            return self.open_w, self.open_h
        mode = self._closed_mode()
        if mode == "note":
            metrics = QFontMetricsF(self.theme.qfont(10, 600))
            width = max(metrics.horizontalAdvance(self.note.get("title", "")),
                        metrics.horizontalAdvance(self.note.get("body", "")) * 0.9) + 110
            return int(clamp(width + (36 if self.note_queue else 0), 230, 470)), 50
        if mode == "peek":
            metrics = QFontMetricsF(self.theme.qfont(9.5, 500))
            width = metrics.horizontalAdvance(self.peek_text) + 108
            return int(clamp(width, self.att_w, 460)), self.att_h + 4
        if mode == "media":
            return self.att_w + 56, self.att_h + (4 if self.hovering else 0)
        if mode in ("clock", "date", "stats", "battery"):
            return max(self.closed_w, 132) + (28 if self.hovering else 0), self.closed_h + (4 if self.hovering else 0)
        if self.hovering or self.state in ("ATTENTION", "THINKING", "ALERT", "LISTENING"):
            return self.att_w, self.att_h
        return self.closed_w, self.closed_h

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, now - self._last_tick)
        self._last_tick = now
        self.phase += dt
        if self.peek_text and time.time() >= self.peek_until:
            self.peek_text = ""
        if self.note is not None and time.time() >= self.note_until:
            if self.hovering:
                self.note_until = time.time() + 0.4          # the pointer is on it: keep it while it is being read
            else:
                self.note = None
        self._next_note()
        self._watch_windows_notes()

        mode = self._closed_mode() if not self.is_open else "open"
        tw, th = self._target_size()
        self.w.target, self.h.target = float(tw), float(th)
        self.openness.target = 1.0 if self.is_open else 0.0
        self.morph.target = 1.0 if mode == "media" else 0.0
        moving = (self.w.step(dt) | self.h.step(dt) | self.openness.step(dt) | self.morph.step(dt))
        # the bars follow the sound whenever something plays, in every closed view, not only in media mode:
        # the small ones in the minimised pill are the proof that it is still playing
        if self.media_playing:
            self.bars.step(self.meter.levels(self.bars.count), dt)
            self.mini.step(self.meter.levels(self.mini.count), dt)
        else:
            # paused or stopped: the bars fall and stay down, whether or not they are drawn
            self.bars.step([0.0] * self.bars.count, dt)
            self.mini.step([0.0] * self.mini.count, dt)

        idle = time.time() - self._last_touch
        no_one = self.camera.running and self.face is None and time.time() - self.absent_since > 120
        self.eyes.sleeping = (not self.is_open and (no_one or (idle > self.sleep_after
                              and (self._is_night() or not self.night_only))))
        centre = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
        cam = self.settings.get("sensors", {}).get("camera", {}) or {}
        if self.face is not None and time.time() - self.face[2] < 1.5 and cam.get("look_at_user", True):
            self.eyes.look_at(self.face[0] * 0.9, self.face[1] * 0.9)       # look straight at the user
        else:
            cursor = QCursor.pos()
            self.eyes.look_at((cursor.x() - centre.x()) / 420.0, (cursor.y() - centre.y()) / 260.0)
        # the eyes learn how long nobody has been in front of the screen (camera on only)
        self.eyes.set_alone(time.time() - self.absent_since if (self.camera.running and self.face is None) else None)
        self.eyes.roam_range = max(0.0, self.w.value / 2 - 34) if (not self.is_open and mode == "eyes") else 0.0
        self.eyes.tick(dt)
        if self.confetti.alive:
            self.confetti.step(dt, self.height())
            moving = True
        self._ambient_mood()

        if moving:
            self._place()
        self._layout_content()
        text = tr(self.eyes.status_text)
        if self.status.text() != text:
            self.status.setText(text)
        self.update()
        self._pace(moving, mode)

    def _pace(self, moving: bool, mode: str) -> None:
        """Frame interval follows need: 60 fps while anything moves, 30 when the closed notch idles, 10 asleep."""
        busy = (moving or self.is_open or self.hovering or mode == "media" or self.confetti.alive
                or self.media_playing            # the bars move every frame, wherever they are drawn
                or self.note is not None or bool(self.peek_text) or not self.openness.settled)
        if busy:
            wanted = 16
        elif getattr(self.eyes, "is_asleep", False):
            wanted = 100
        else:
            wanted = 33
        if wanted != self.clock.interval():
            self.clock.setInterval(wanted)

    def _layout_content(self) -> None:
        t = clamp((self.openness.value - 0.35) / 0.55)
        self.fade.setOpacity(t)
        self.fade.setEnabled(t < 0.999)          # nested effects misbehave; only fade while fading
        visible = self.openness.value > 0.04 or self.is_open
        if visible != self.content.isVisible():
            self.content.setVisible(visible)
        self.content.move((self.width() - self.open_w) // 2, 0)
        if not self.is_open and self.openness.settled:
            self.content.hide()

    # -- painting ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        o = clamp(self.openness.value)
        closed_radius = self.att_r if self.state in ("ATTENTION", "THINKING", "ALERT",
                                                       "LISTENING", "SPEAKING") else self.closed_r
        radius = int(lerp(closed_radius, self.open_r, o))
        if self.h.value < 2 * radius:
            radius = int(self.h.value / 2)
        path = island_path(w, h, radius, self.shape_mode)

        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(self.theme.surface, self.theme.surface_alpha))
        painter.drawPath(path)
        if o > 0.02:
            wash = QLinearGradient(0, 0, 0, h)
            wash.setColorAt(0.0, self.theme.q("accent", int(22 * o)))
            wash.setColorAt(0.5, self.theme.q("accent", 0))
            painter.setBrush(wash)
            painter.drawPath(path)

        accent = qcolor(self.theme.state(self.state))
        glow = 0.0
        if self.state == "THINKING":
            glow = 0.5 + 0.5 * math.sin(self.phase * 7.0)
        elif self.state == "ALERT":
            glow = 0.5 + 0.5 * math.sin(self.phase * 12.0)
        elif self.state in ("SPEAKING", "ATTENTION"):
            glow = 0.55
        border = mix(self.theme.q("accent", 255), accent, glow)
        border.setAlpha(int(lerp(38, 74, o) + 90 * glow * self.theme.glow))
        painter.setPen(QPen(border, 1.1))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)

        if o < 0.6:
            self._paint_closed(painter, w, h, 1.0 - clamp(o / 0.6))
        painter.setClipping(False)
        if self.confetti.alive:
            painter.save()
            painter.setClipPath(path)                      # the confetti stays inside the notch
            self.confetti.paint(painter)
            painter.restore()
        if o > 0.3:
            eyes_alpha = clamp((o - 0.5) / 0.4)
            left = (w - self.open_w) / 2 + PAD + 24
            self.eyes.paint(painter, left, HEADER_H / 2 + 1, 1.0, self.theme, eyes_alpha)
        painter.end()

    def _paint_closed(self, painter: QPainter, w: int, h: int, alpha: float) -> None:
        mode = self._closed_mode()
        morph = clamp(self.morph.value)
        scale = clamp(h / 36.0, 0.8, 1.1) * 0.9
        font = self.theme.qfont(9.5, 500)

        if mode == "note":
            item = self.note or {}
            more = len(self.note_queue)
            room = int(w - (96 if more else 66))          # leave the "+N" badge its own space
            if self.media_playing:
                room -= 22                                # and the proof-of-play bars theirs
            draw_badge(painter, QRectF(10, (h - 30) / 2, 30, 30), item.get("app", "?"), self.theme.qfont(11, 700), alpha)
            painter.setPen(qcolor(self.theme.text, int(240 * alpha)))
            painter.setFont(self.theme.qfont(10, 600))
            painter.drawText(QRectF(50, 5, room, 20), Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(item.get("title", ""), Qt.ElideRight, room))
            painter.setPen(qcolor(self.theme.muted, int(230 * alpha)))
            painter.setFont(self.theme.qfont(8.8))
            painter.drawText(QRectF(50, 25, room, 18), Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(item.get("body", "") or item.get("app", ""), Qt.ElideRight, room))
            if self.media_playing:
                self._paint_mini_bars(painter, w, h, alpha, right=62)
            if more:                                              # "+3": more are waiting behind this one
                badge = QRectF(w - 40, (h - 20) / 2, 30, 20)
                painter.setPen(Qt.NoPen)
                painter.setBrush(self.theme.q("accent", int(255 * alpha)))
                painter.drawRoundedRect(badge, 10, 10)
                painter.setPen(qcolor(self.theme.on_accent, int(255 * alpha)))
                painter.setFont(self.theme.qfont(8.5, 700))
                painter.drawText(badge, Qt.AlignCenter, f"+{more}")
            return

        if mode == "peek":
            self.eyes.paint(painter, 32.0, h / 2, scale * 0.75, self.theme, alpha)
            painter.setPen(qcolor(self.theme.text, int(235 * alpha)))
            painter.setFont(font)
            painter.drawText(QRectF(66, 0, w - 100, h), Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(self.peek_text, Qt.ElideRight, int(w - 106)))
            if self.media_playing:
                self._paint_mini_bars(painter, w, h, alpha)
            return

        # the eyes slide to the right and turn into bars while something plays
        bars_cx = w - 34.0
        eyes_x = (w / 2.0) + (bars_cx - w / 2.0) * morph if mode in ("eyes", "media") else w / 2.0
        if mode == "eyes" or morph > 0.02:
            self.eyes.paint(painter, eyes_x, h / 2, scale * (1.0 - 0.35 * morph), self.theme,
                            alpha * (1.0 - morph) if mode == "media" or morph > 0.02 else alpha)
        if morph > 0.02:
            box = QRectF(bars_cx - 20, h * 0.24, 40, h * 0.52)
            painter.setOpacity(alpha * morph)
            draw_levels(painter, box, self.bars, qcolor(self.theme.accent), gap_ratio=0.42)
            if morph > 0.5:
                app = (self.media_title if self.media_show_title and self.media_title
                       else self.media_app) or "ميديا"
                draw_badge(painter, QRectF(10, (h - 22) / 2, 22, 22), app, self.theme.qfont(9, 700), (morph - 0.5) * 2 * alpha)
                painter.setPen(qcolor(self.theme.text, int(225 * (morph - 0.5) * 2 * alpha)))
                painter.setFont(self.theme.qfont(9, 600))
                painter.drawText(QRectF(40, 0, w - 90, h), Qt.AlignVCenter | Qt.AlignLeft,
                                 painter.fontMetrics().elidedText(app, Qt.ElideRight, int(w - 90)))
            painter.setOpacity(1.0)
            return
        if mode == "eyes":
            if self.media_playing:
                self._paint_mini_bars(painter, w, h, alpha)
            self._paint_dots(painter, w, h)
            return
        text, small = self._glance(mode)
        if self.media_playing:
            self._paint_mini_bars(painter, w, h, alpha)
        painter.setPen(qcolor(self.theme.text, int(240 * alpha)))
        painter.setFont(self.theme.qfont(11 if mode != "stats" else 9.5, 700))
        painter.drawText(QRectF(0, 0, w, h - (6 if small and self.hovering else 0)), Qt.AlignCenter, text)
        if small and self.hovering:
            painter.setPen(qcolor(self.theme.muted, int(220 * alpha)))
            painter.setFont(self.theme.qfont(7.5))
            painter.drawText(QRectF(0, h - 14, w, 12), Qt.AlignCenter, small)
        self._paint_dots(painter, w, h)

    def _paint_mini_bars(self, painter: QPainter, w: int, h: int, alpha: float, right: float = 28.0) -> None:
        """Four small bars inside the minimised pill: the proof that something is still playing.

        They are drawn in every closed view while media plays (eyes, clock, date, battery,
        stats, a peek line, a notification), not only when media takes the pill over, because
        "is it still playing?" is the question the minimised notch has to answer at a glance.
        """
        box = QRectF(w - right, h * 0.26, 18, h * 0.48)
        painter.setOpacity(max(0.0, min(1.0, alpha)))
        draw_levels(painter, box, self.mini, qcolor(self.theme.accent), gap_ratio=0.34,
                    caps=False, min_width=2.6)

    def _glance(self, mode: str) -> tuple[str, str]:
        """The one line a non-eyes closed view shows, and a smaller line for hover."""
        moment = datetime.now()
        if mode == "clock":
            colon = ":" if int(self.phase * 1.6) % 2 == 0 else " "
            return f"{moment.hour:02d}{colon}{moment.minute:02d}", f"{tr(DAYS_AR[moment.weekday()])} {moment.day}/{moment.month}"
        if mode == "date":
            return f"{tr(DAYS_AR[moment.weekday()])} {moment.day}/{moment.month}", f"{moment.hour:02d}:{moment.minute:02d}"
        if mode == "battery":
            state = battery_state() if self.sense.windows else None
            if state is None:
                return "—", "مفيش بطارية"
            return f"{'⚡ ' if state['plugged'] else ''}{state['percent']}%", "بيشحن" if state["plugged"] else "على البطارية"
        stats = self.rt.lexicon.stats()
        return f"{stats['words'] + stats['expressions']} كلمة", f"{stats['parts']} جزء جملة"

    def _paint_dots(self, painter: QPainter, w: int, h: int) -> None:
        """Small status lights: unread, camera on, microphone (listening / waiting for the wake word / muted)."""
        painter.setPen(Qt.NoPen)
        if self.rt.notifications.unread() and self.notes_enabled:
            pulse = 0.65 + 0.35 * math.sin(self.phase * 4.0)
            painter.setBrush(self.theme.q("accent", int(255 * pulse)))
            painter.drawEllipse(QRectF(w - 15, 6, 7, 7))
        if self.camera.running:
            painter.setBrush(qcolor(self.theme.good))
            painter.drawEllipse(QRectF(9, h - 13, 5, 5))
        if self.mic_muted:
            icons.draw(painter, "mic_off", QRectF(7, 4, 12, 12), qcolor(self.theme.bad), weight=1.4)
        elif self.listening:
            pulse = 0.5 + 0.5 * math.sin(self.phase * 8.0)
            painter.setBrush(qcolor(self.theme.bad, int(120 + 135 * pulse)))
            painter.drawEllipse(QRectF(9, 6, 7, 7))
        elif self.voice_state == "wake":
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(qcolor(self.theme.muted, 170), 1.2))
            painter.drawEllipse(QRectF(10, 7, 5, 5))

    def enterEvent(self, event) -> None:
        self._touch()
        self.hovering = True
        self.eyes.set_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hovering = False
        self.eyes.set_hover(False)
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._swipe_from is not None and self.note is not None:
            if abs(event.position().x() - self._swipe_from) > 46:          # flicked away
                self._swipe_from = None
                self.dismiss_note()
        super().mouseMoveEvent(event)

    def dismiss_note(self) -> None:
        """Drop the note being shown; the next queued one (if any) takes its place."""
        self.note = None
        self.note_until = 0.0

    def mousePressEvent(self, event) -> None:
        self._touch()
        if event.button() == Qt.LeftButton and not self.is_open:
            self.eyes.blink_now()                             # a press makes the eyes blink
            if self.note is not None:
                self._swipe_from = event.position().x()      # wait: it may be a swipe, not a click
            else:
                self.open_island()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._swipe_from is not None and self.note is not None:        # a click on a note: open the list
            self._swipe_from = None
            self.note, self.note_queue = None, []
            self.open_island()
            self.set_section("notify")
        self._swipe_from = None
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self.is_open and event.pos().y() > HEADER_H:
            return
        menu = QMenu(self)
        menu.setStyleSheet(self.theme.qss())
        menu.addAction("افتح" if not self.is_open else "اقفل", self.toggle)
        for key, _, label in SECTIONS:
            menu.addAction(tr(label), lambda k=key: (self.open_island(), self.set_section(k)))
        menu.addSeparator()
        menu.addAction(tr("افتح الميكروفون" if self.mic_muted else "اكتم الميكروفون"), self.toggle_mute)
        menu.addAction(tr("آخر بحث"), self.reopen_search)
        menu.addAction(tr("الإعدادات"), self.open_settings)
        flip = "خليه عايم" if self.shape_mode == shape_module.ATTACHED else "الزقه في الحافة"
        menu.addAction(flip, self._flip_shape)
        if self.quit_callback is not None:
            menu.addSeparator()
            menu.addAction("اقفل echo", self.quit_callback)
        menu.exec(event.globalPos())

    def _flip_shape(self) -> None:
        ui = self.settings.setdefault("ui", {})
        ui["shape"] = (shape_module.FLOATING if self.shape_mode == shape_module.ATTACHED
                       else shape_module.ATTACHED)
        self.apply_settings()
        from core import config as config_module
        config_module.save(self.settings)

    def keyPressEvent(self, event) -> None:
        self._touch()
        key = event.key()
        if key == Qt.Key_Escape and self.is_open:
            self.close_island()
            return
        if self.is_open and event.modifiers() & Qt.ControlModifier and Qt.Key_1 <= key <= Qt.Key_4:
            self.set_section(SECTIONS[key - Qt.Key_1][0])
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (event.type().name == "ActivationChange" and self.is_open and self.close_on_blur
                and not self.isActiveWindow()):
            QTimer.singleShot(180, self._blur_check)

    def _blur_check(self) -> None:
        if self.is_open and not self.isActiveWindow() and not self._bubble_visible():
            if QApplication.activePopupWidget() is None:
                self.close_island()

    def shutdown(self) -> None:
        self.clock.stop()
        self.stall_watch.stop()
        try:
            self.rt.usage.flush()
        except Exception:
            pass
        self.meter.shutdown()
        self.voice.stop()
        self.speaker.stop()
        self.camera.stop()
        if getattr(self, "win_notes", None) is not None:
            self.win_notes.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)

