"""Instinct in the notch: the real conversation, with files and voice notes.

Linking opens Instinct's own login page in a small window. The session is kept
encrypted on this machine and only ever sent to api.instinct.com. One worker
thread does all the talking to the server; the drawing only reads state.
"""
from __future__ import annotations

import hashlib
import importlib.util
import mimetypes
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from echo import agent, autonomy, health, report, speech
from echo.extensions import Extensions
from echo.plans import Plans

HERE = Path(__file__).resolve().parent
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
WEB_URL = "https://app.instinct.com/"
LOGIN_URL = "https://app.instinct.com/login"
LOGIN_WAIT = 16 * 60
KEEP = 60                 # messages kept between runs
MAX_FILES = 8

# What echo puts in front of a line it wrote into the thread itself (kept in
# step with ``echo.commands.MARK``). This skill is also dropped into older
# trees on its own, so it reads the mark from the text and never assumes.
MARK = "echo: "


def _module(name: str):
    full = f"echo_skill_instinct_{name}"
    spec = importlib.util.spec_from_file_location(full, HERE / f"instinct_{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


api = _module("api")
store_module = _module("store")
media = _module("media")
ui = _module("ui")
player_module = _module("player")
panels = _module("panels")

TEXT = {
    "ar": {
        "linked": "متصل", "connecting": "بيتصل...", "offline": "مفيش اتصال — هحاول تاني",
        "blocked": "إنستنكت رافض الطلب مؤقتًا — هحاول تاني", "out": "مش متصل",
        "typing": "{name} بيكتب...", "uploading": "بيرفع الملف...", "copied": "اتنسخ",
        "welcome": "اتكلم مع {name} من النوتش",
        "how": "دوس ربط الحساب، وهتفتح صفحة إنستنكت. سجّل برقمك والكود اللي بيوصلك، والنافذة هتقفل لوحدها.",
        "phone": "هتسجّل برقمك {phone}", "link": "ربط الحساب", "trouble": "مش بتفتح معايا؟",
        "installing": "بجهّز نافذة الدخول... أول مرة ممكن تاخد دقيقة",
        "open": "سجّل دخولك في النافذة اللي اتفتحت", "checking": "بتأكد من الحساب...",
        "waiting_hint": "لو النافذة مش ظاهرة، بص عليها في شريط المهام.", "cancel": "إلغاء",
        "step1": "افتح صفحة إنستنكت في المتصفح وسجّل دخولك.",
        "step2": "دوس F12، وبعدين Application ثم Cookies ثم api.instinct.com.",
        "step3": "انسخ قيمة __Host-instinct_session والصقها هنا.",
        "open_page": "افتح صفحة إنستنكت", "cookie": "الجلسة", "paste": "لصق", "done": "تم",
        "back": "رجوع", "write": "اكتب لـ{name}...", "send": "إرسال", "mic_wait": "بفتح المايك...",
        "empty": "ابدأ الكلام مع {name}",
        "empty_hint": "اكتب رسالة، أو سجّل رسالة صوتية، أو اسحب ملف هنا.",
        "latest": "الأحدث ↓", "sending": "بيتبعت...", "failed": "ماتبعتتش",
        "confirm_out": "خروج؟", "expired": "الجلسة انتهت — اربط الحساب تاني.",
        "no_clip": "مفيش حاجة تتلصق", "too_big": "{name}: أكبر من ٢٥ ميجا",
        "too_many": "أقصى حاجة ٨ ملفات في الرسالة", "short": "التسجيل قصير قوي",
        "no_mic": "المايك مش شغال — راجع إذن المايك في ويندوز", "no_file": "مقدرتش أقرا الملف",
        "no_open": "مقدرتش أفتح الملف", "no_reply": "لسه مفيش رد — هيظهر هنا أول ما ييجي",
        "closed": "قفلت النافذة قبل ما تسجّل.", "timeout": "النافذة قعدت كتير من غير دخول.",
        "no_window": "نافذة الدخول مش بتشتغل على الجهاز ده — استخدم المتصفح.",
        "cancelled": "", "bad_cookie": "اللي اتلصق مش جلسة.",
        "network": "مفيش اتصال بإنستنكت — راجع النت.", "server": "إنستنكت رد بخطأ — جرّب تاني.",
        "busy": "طلبات كتير — استنى شوية.", "bad": "إنستنكت رد بحاجة مش مفهومة.",
        "browser": "مقدرتش أفتح المتصفح.",
        "audio_loading": "بيجهّز الصوت...", "no_play": "مقدرتش أشغّل الرسالة الصوتية.", "voice_note": "رسالة صوتية", "attachment": "مرفق",
        "tab_chat": "الشات", "tab_scan": "فحص الجهاز", "tab_plans": "الخطط", "tab_tools": "أدوات",
        "no_voice": "مفيش صوت للغة دي — ضيفه من إعدادات ويندوز > Time & language > Speech",
        "no_control": "مهارة control مش متاحة", "need_link": "اربط الحساب الأول من تاب الشات",
        "voice_on": "هقرا الردود بصوت", "voice_off": "قفلت قراءة الردود",
        "scan_title": "فحص شامل للجهاز", "scan_hint": "الأقراص، الرامات، الحماية، التعريفات، الأخطاء والشبكة. قراءة بس، مش بيغيّر حاجة.",
        "scan_now": "ابدأ الفحص", "scanning": "بفحص الجهاز... ممكن ياخد دقيقة", "rescan": "تاني",
        "report": "التقرير", "ask_fix": "اسأل {name}", "read": "اقرا", "scan_failed": "مقدرتش أفحص الجهاز",
        "fix_prompt": "فحص جهازي طلع: {items}. أصلحها إزاي؟", "fine_prompt": "فحصت جهازي وكله سليم، تنصحني بإيه؟",
        "no_plans": "لسه مفيش خطط", "no_plans_hint": "اطلب من {name} خطة لأي هدف وهتظهر هنا بخطواتها.",
        "new_plan": "خطة جديدة مع {name}", "plan_prompt": "اعملي خطة بخطة plan.create لـ ",
        "tool_scan": "فحص الجهاز", "tool_read": "اقرا آخر رد", "tool_hush": "وقف الصوت",
        "tool_reports": "التقارير", "tool_scripts": "السكربتات", "tool_teach": "عرّف {name} الإمكانيات",
        "nothing": "مفيش رد أقراه", "taught": "بعت الإمكانيات",
        "mode_ask": "اسألني", "mode_auto": "تلقائي", "mode_full": "كامل",
        "hint_ask": "أي خطوة خطيرة بتستنى «تأكيد»", "hint_auto": "الملفات من غير سؤال، والكود بيسأل",
        "hint_full": "كود وأوامر من غير سؤال — المسح والطاقة بيسألوا",
        "full_warning": ("التحكم الكامل شغال: كل خطوة بتتنفذ من غير سؤال، و{name} مش مسؤول عن أي غلط. "
                         "المسح والطاقة والقفل بيسألوا برضه. ترجع لأي مستوى من الزرار فوق."),
        "full_warning_short": "التحكم الكامل شغال — من غير سؤال. {name} مش مسؤول عن الأخطاء.",
        "full_ask": ("هتشغّل التحكم الكامل: الكود والأوامر والسكربتات هتتنفذ من غير سؤال. "
                     "لو حصل غلط، {name} مش مسؤول — المسؤولية عليك. توافق؟"),
        "full_ack": "أنا مسؤول، شغّله", "full_cancel": "بلاش",
        "full_keeps": ("اللي لسه بيسأل في كل المستويات: مسح الملفات، الطاقة، القفل، إعدادات echo، "
                       "وأي ملف شكله سر. وتقدر ترجع لـ«اسألني» في أي وقت."),
        "from_app": "التحكم من التطبيق", "from_notch": "التحكم من النوتش", "control_idle": "مفيش دور مفتوح",
        "steps_used": "{used}/{budget} خطوة", "last_step": "آخر خطوة: {op}",
        "scripts_title": "السكربتات المحفوظة", "no_scripts": "لسه مفيش سكربتات — {name} بيعملها بـ scripts.create",
        "run_it": "شغّل", "open_it": "افتح", "delete_it": "امسح", "delete_ask": "متأكد؟",
        "run_ask": "متأكد؟", "open_folder": "المجلد",
        "review_waiting": "سؤال مستني: {count}",
        "level": "مستوى التحكم",
        "level_ask": "بيسألني", "level_auto": "تلقائي", "level_full": "كامل",
        "ctl_from": "التحكم من", "ctl_steps": "الخطوات", "ctl_last": "آخر خطوة",
        "ctl_wait": "مستني سؤال", "src_app": "التطبيق", "src_notch": "النوتش",
        "src_none": "مفيش دور مفتوح", "dash": "—",
        "via_echo": "من echo",
        "scripts_hint": "«شغّل» بيسأل الأول، و«امسح» بينقل السكربت لسلة المهملات.",
        "script_new": "جديد", "script_running": "بيشغّل {op}...",
        "script_out": "آخر تشغيل: {op}", "script_none": "لسه متشغلش",
        "script_prompt": "اعملي سكربت ",
        "script_ran": "شغلت {op}", "script_gone": "نقلت {op} لسلة المهملات", "script_kept": "مفيش سكربت بالاسم ده",
        "tool_stop": "وقف كل حاجة", "extensions": "الإضافات", "no_ext": "لسه مفيش — {name} يقدر يعمل واحدة",
        "trust": "وثّق", "trusted": "موثوقة ✓", "run_plan": "نفّذ", "fix": "صلّح", "sent": "بعت لـ{name}", "later": "مش دلوقتي — في حاجة شغالة",
        "watch_found": "الفحص التلقائي لقى حاجات محتاجة انتباه",
    },
    "en": {
        "linked": "Connected", "connecting": "Connecting...", "offline": "Offline, will retry",
        "blocked": "Instinct refused for now, will retry", "out": "Not connected",
        "typing": "{name} is typing...", "uploading": "Uploading...", "copied": "Copied",
        "welcome": "Talk to {name} from the notch",
        "how": "Press Link account. Instinct's page opens: sign in with your number and the code, and the window closes by itself.",
        "phone": "Sign in with {phone}", "link": "Link account", "trouble": "Window not working?",
        "installing": "Preparing the sign-in window... the first time can take a minute",
        "open": "Sign in inside the window that opened", "checking": "Checking the account...",
        "waiting_hint": "If you cannot see the window, look on the taskbar.", "cancel": "Cancel",
        "step1": "Open Instinct in your browser and sign in.",
        "step2": "Press F12, then Application, Cookies, api.instinct.com.",
        "step3": "Copy the value of __Host-instinct_session and paste it here.",
        "open_page": "Open the Instinct page", "cookie": "Session", "paste": "Paste", "done": "Done",
        "back": "Back", "write": "Message {name}...", "send": "Send", "mic_wait": "Opening the mic...",
        "empty": "Say hello to {name}",
        "empty_hint": "Type a message, record a voice note, or drop a file here.",
        "latest": "Newest ↓", "sending": "Sending...", "failed": "Not sent",
        "confirm_out": "Sign out?", "expired": "The session ended. Link the account again.",
        "no_clip": "Nothing to paste", "too_big": "{name}: larger than 25 MB",
        "too_many": "Up to 8 files per message", "short": "That recording is too short",
        "no_mic": "The microphone did not open. Check Windows microphone access.",
        "no_file": "Could not read the file", "no_open": "Could not open the file",
        "no_reply": "No reply yet. It will show here when it arrives.",
        "closed": "The window was closed before you signed in.", "timeout": "Sign-in took too long.",
        "no_window": "The sign-in window does not work on this PC. Use the browser.",
        "cancelled": "", "bad_cookie": "That is not a session.",
        "network": "Cannot reach Instinct. Check the connection.", "server": "Instinct returned an error.",
        "busy": "Too many requests. Wait a moment.", "bad": "Instinct sent something unexpected.",
        "browser": "Could not open the browser.",
        "audio_loading": "Preparing the audio...", "no_play": "Could not play this voice note.", "voice_note": "Voice note", "attachment": "Attachment",
        "tab_chat": "Chat", "tab_scan": "Health", "tab_plans": "Plans", "tab_tools": "Tools",
        "no_voice": "No voice for this language. Add one in Windows Settings > Time & language > Speech.",
        "no_control": "The control skill is not available", "need_link": "Link your account first, in the Chat tab",
        "voice_on": "Replies will be read aloud", "voice_off": "Reading replies is off",
        "scan_title": "Full PC check-up", "scan_hint": "Disks, memory, protection, drivers, errors and network. Read-only: nothing is changed.",
        "scan_now": "Start the check", "scanning": "Checking the PC... this can take a minute", "rescan": "Again",
        "report": "Report", "ask_fix": "Ask {name}", "read": "Read", "scan_failed": "Could not check the PC",
        "fix_prompt": "My PC check found: {items}. How do I fix these?", "fine_prompt": "My PC check came back clean. Any advice?",
        "no_plans": "No plans yet", "no_plans_hint": "Ask {name} for a plan and its steps show up here.",
        "new_plan": "New plan with {name}", "plan_prompt": "Use plan.create to plan: ",
        "tool_scan": "Check the PC", "tool_read": "Read last reply", "tool_hush": "Stop talking",
        "tool_reports": "Reports", "tool_scripts": "Scripts", "tool_teach": "Teach {name}",
        "nothing": "No reply to read", "taught": "Capabilities sent",
        "mode_ask": "Ask me", "mode_auto": "Auto", "mode_full": "Full",
        "hint_ask": "Every risky step waits for your confirmation", "hint_auto": "Files without asking; code still asks",
        "hint_full": "Code and commands run unasked. Delete and power still ask",
        "full_warning": ("Full control is on: every step runs unasked and {name} is not responsible for "
                         "mistakes. Delete, power and lock still ask. Any level is one button above."),
        "full_warning_short": "Full control is on, unasked. {name} is not responsible for mistakes.",
        "full_ask": ("Full control lets code, commands and scripts run without asking. If something goes "
                     "wrong, {name} is not responsible: that is on you. Turn it on?"),
        "full_ack": "My responsibility, turn it on", "full_cancel": "Not now",
        "full_keeps": ("What still asks at every level: deleting files, power, lock, echo's own "
                       "settings, and anything that looks like a secret. You can go back to "
                       "Ask me any time."),
        "from_app": "Control from the app", "from_notch": "Control from the notch", "control_idle": "No open turn",
        "steps_used": "{used}/{budget} steps", "last_step": "Last step: {op}",
        "scripts_title": "Saved scripts", "no_scripts": "No scripts yet. {name} makes them with scripts.create",
        "run_it": "Run", "open_it": "Open", "delete_it": "Delete", "delete_ask": "Sure?",
        "run_ask": "Sure?", "open_folder": "Folder",
        "review_waiting": "{count} question waiting",
        "level": "Control level",
        "level_ask": "Asks first", "level_auto": "Auto", "level_full": "Full",
        "ctl_from": "From", "ctl_steps": "Steps", "ctl_last": "Last step",
        "ctl_wait": "Waiting", "src_app": "the app", "src_notch": "the notch",
        "src_none": "no open turn", "dash": "—",
        "via_echo": "from echo",
        "scripts_hint": "Run asks first. Delete moves the script to the bin.",
        "script_new": "New", "script_running": "Running {op}...",
        "script_out": "Last run: {op}", "script_none": "Not run yet",
        "script_prompt": "Make me a script that ",
        "script_ran": "Ran {op}", "script_gone": "Moved {op} to the bin", "script_kept": "No script by that name",
        "tool_stop": "Stop everything", "extensions": "Extensions", "no_ext": "None yet. {name} can make one.",
        "trust": "Trust", "trusted": "Trusted ✓", "run_plan": "Run", "fix": "Fix it", "sent": "Sent to {name}", "later": "Not now: something is running",
        "watch_found": "The automatic check found things that need attention",
    },
}


def safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")[-90:]
    if re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name):
        name = "_" + name
    return name or "file"


def create(ctx):
    return InstinctSkill(ctx)


class InstinctSkill:
    def __init__(self, ctx, start: bool = True) -> None:
        self.ctx = ctx
        self.store = store_module.Store(ctx.notch.data_dir)
        self.lock = threading.RLock()
        self.jobs = queue.Queue()
        self.recorder = media.Recorder(self._ensure)
        self.player = player_module.Player(self._ensure, self._play_failed)
        self.button_down = player_module.button_down
        self.bars = {}              # "message:file" -> (x, width) of its waveform
        self.drag = None            # (key, fraction) while the waveform is dragged
        self.ended_press = None
        self.client = None
        self.messages = []          # from the server, oldest first
        self.outbox = []            # ours, not yet seen in the history
        self.tray = []              # files waiting for the next message
        self.reply = None
        self.layouts = {}
        self.thumbs = {}
        self.scroll = self.max_scroll = 0.0
        self.chat_id = self.user_id = self.who = ""
        self.older = None          # cursor for the page before; None = not asked yet
        self.seen_id = ""           # newest message the user has had on screen
        self.notified_id = ""
        self.unread = 0
        self.pending_notes = []     # notifications, raised from the drawing thread
        self.signed_in = False
        self.state_word = "out"     # linked | connecting | offline | blocked | out
        self.manual_face = False
        self.link_step = ""         # "" when no login is running
        self.login_process = None
        self.login_turn = 0
        self.generation = 0
        self.failures = 0
        self.waiting_since = 0.0
        self.next_poll = 0.0
        self.error_key = ""
        self.error_until = 0.0
        self.error_args = {}
        self.flash_text = ""
        self.flash_until = 0.0
        self.armed_until = 0.0
        self.uploading = False
        self.tab = "chat"           # chat | scan | plans | tools
        self.scan = {"state": "idle"}
        self.plan_id = ""
        self.panel_scroll = self.panel_max = 0.0
        self._plans_cache = (0.0, [])
        self.plans_store = Plans(ctx.notch.data_dir)
        self.extensions = Extensions(ctx.notch.data_dir)
        self._ext_cache = (0.0, [])
        self.pending_full = False   # the full-mode warning is on screen, waiting for his word
        self.scripts_open = False   # the tools tab is showing the saved scripts
        self.armed = ""             # "run:name" / "delete:name" waiting for a second press
        self._scripts_cache = (0.0, [])
        self.script_run = None      # {"name", "ok", "out"} of the last script run
        self.script_running = ""    # the script a worker is running now
        self.next_watch = time.time() + 120
        self.watch_due = self.watch_done = False
        self._load(ctx)
        if start:
            threading.Thread(target=self._work, name="echo-instinct", daemon=True).start()

    # -- small things ------------------------------------------------------
    def setting(self, key: str, fallback=""):
        try:
            value = self.ctx.skill_settings("instinct").get(
                key, self.ctx.skill_defaults("instinct").get(key, fallback))
        except Exception:                    # noqa: BLE001
            return fallback
        return fallback if value is None else value

    @property
    def t(self) -> dict:
        return TEXT.get(str(self.setting("language", "ar")), TEXT["ar"])

    @property
    def name(self) -> str:
        return str(self.setting("name", "") or "").strip() or "Instinct"

    def fail(self, key: str, seconds: float = 8.0, **args) -> None:
        self.error_key, self.error_args = key, args
        self.error_until = time.time() + seconds

    def _ensure(self, module: str) -> bool:
        return api.ensure(module, install=bool(getattr(self.ctx.notch, "auto_install", True)))

    def viewing(self) -> bool:
        notch = self.ctx.notch
        return bool(getattr(notch, "open", False)) and getattr(notch, "active", "") == "instinct" \
            and not getattr(notch, "settings_open", False)

    # -- disk --------------------------------------------------------------
    def _load(self, ctx) -> None:
        stored = self.store.load()
        self.chat_id = str(stored.get("chat_id") or "")
        self.user_id = str(stored.get("user_id") or "")
        self.who = str(stored.get("who") or "")
        self.seen_id = self.notified_id = str(stored.get("seen_id") or "")
        self.messages = [m for m in stored.get("messages") or []
                         if isinstance(m, dict) and m.get("id") and "files" in m]
        # A session kept by the old version lived in the settings file: move it.
        try:
            settings = ctx.skill_settings("instinct")
            old = str(settings.get("cookie", "") or "")
            if old:
                store_module.write_session(self.store.session, old, str(settings.get("gated", "") or ""))
                settings.set("cookie", "")
                settings.set("gated", "")
        except Exception:                    # noqa: BLE001
            self.store.log("could not move the old session")
        cookie, gated = store_module.read_session(self.store.session)
        if cookie:
            self.signed_in = True            # show the thread at once, verify behind it
            self.state_word = "connecting"
            self.jobs.put(("connect", self.generation, cookie, gated))

    def _save(self) -> None:
        with self.lock:
            if not self.signed_in:
                return
            keep = [dict(m, files=[dict(f, local="") for f in m["files"]])
                    for m in self.messages[-KEEP:]]
            data = {"chat_id": self.chat_id, "user_id": self.user_id, "who": self.who,
                    "seen_id": self.seen_id, "messages": keep}
        self.store.save(data)

    # -- the worker thread -------------------------------------------------
    def _work(self) -> None:
        while True:
            wait = max(0.2, self.next_poll - time.time()) if self.signed_in else 30.0
            try:
                job = self.jobs.get(timeout=min(wait, 30.0))
            except queue.Empty:
                job = None
            try:
                self.run_job(job)
            except Exception as exc:         # noqa: BLE001 - the thread must live
                self.store.log(f"worker: {type(exc).__name__}: {exc}")
                time.sleep(1.0)

    def run_job(self, job) -> None:
        """One job, or with None a poll when one is due."""
        if job is None:
            if self.client is None or not self.signed_in or time.time() < self.next_poll:
                if self.signed_in and self.client is None and time.time() >= self.next_poll:
                    cookie, gated = store_module.read_session(self.store.session)
                    job = ("connect", self.generation, cookie, gated)
                else:
                    return
            elif not (self.viewing() or self.waiting_since or self.setting("background", True)):
                self.next_poll = time.time() + 10
                return
            else:
                job = ("sync", self.generation)
        kind, generation, *args = job
        if generation != self.generation:
            return                           # from before a sign out
        try:
            getattr(self, "_job_" + kind)(*args)
            if kind in ("connect", "sync", "send"):
                self.failures = 0
                if self.signed_in:
                    self.state_word = "linked"
        except api.ApiError as exc:
            self.store.log(f"{kind}: {exc.code}: {exc}")
            self._api_failed(exc, kind)
        finally:
            self.next_poll = time.time() + self._interval()

    def _interval(self) -> float:
        if self.failures:
            return min(60.0, 4.0 * 2 ** min(self.failures, 4))
        if self.waiting_since:
            waited = time.time() - self.waiting_since
            if waited < 30:
                return 0.6          # a reply is on its way: look often, so it lands at once
            if waited < 240:
                return 2.0
            self.waiting_since = 0.0
            self.fail("no_reply")
        return 6.0 if self.viewing() else 45.0

    def _api_failed(self, exc, kind: str) -> None:
        if exc.code == "expired":
            self._expired()
            return
        if kind in ("connect", "sync"):
            self.failures += 1
            self.state_word = "blocked" if exc.code == "blocked" else "offline"
        else:
            self.fail(exc.code if exc.code in self.t else "server")

    def _expired(self) -> None:
        with self.lock:
            self.signed_in = False
            self.client = None
            self.waiting_since = 0.0
            self.state_word = "out"
        try:
            self.store.session.unlink()
        except OSError:
            pass
        self.fail("expired", 3600)

    def _rotated(self, cookie: str, gated: str) -> None:
        store_module.write_session(self.store.session, cookie, gated)

    def make_client(self, cookie: str, gated: str):
        return api.Client(cookie, gated, on_rotate=self._rotated)

    def _job_connect(self, cookie: str, gated: str) -> None:
        """Verify a session and load the conversation."""
        client = self.make_client(cookie, gated)
        ident, who = client.whoami()
        chat_id = client.ensure_chat()
        with self.lock:
            if ident != self.user_id:        # a different account: nothing carries over
                self.messages, self.seen_id, self.notified_id = [], "", ""
            self.client, self.user_id, self.who, self.chat_id = client, ident, who, chat_id
            self.signed_in, self.manual_face, self.link_step = True, False, ""
            self.error_key = ""
        store_module.write_session(self.store.session, client.cookie, client.gated)
        self._job_sync()

    def _job_sync(self) -> None:
        events, cursor = self.client.history(self.chat_id)
        page = [m for m in (api.to_message(e) for e in events) if m]
        with self.lock:
            if events:
                first = str(events[0].get("id") or "")
                before = [m for m in self.messages if m["id"] < first]
                if not before or self.older is None:
                    self.older = cursor
                self.messages = before + page
            sent = {m["client_id"] for m in page if m["client_id"]}
            self.outbox = [m for m in self.outbox if m["client_id"] not in sent]
            self._news(page)
        self._save()
        self._fetch_thumbs(page)

    def _news(self, page: list) -> None:
        fresh = [m for m in page if m["role"] == "assistant"]
        heard = [m for m in fresh if self.notified_id and m["id"] > self.notified_id and m["text"]]
        if heard and self.setting("speak", False):
            speech.speaker.say(heard[-1]["text"], self.setting("speak_rate", 0))
        newest = page[-1]["id"] if page else ""
        if self.waiting_since and fresh and fresh[-1]["id"] > self.waiting_after:
            self.waiting_since = 0.0
        if not self.notified_id:             # first load: history is not news
            self.notified_id = self.seen_id = newest
            return
        for message in fresh:
            if message["id"] > self.notified_id and not self.viewing():
                self.unread += 1
                if self.setting("notify", True):
                    preview = message["text"] or self.t["attachment"]
                    self.pending_notes.append(" ".join(preview.split())[:120])
        self.notified_id = max(self.notified_id, newest)

    waiting_after = ""

    def _job_older(self) -> None:
        if not self.older:
            return
        events, cursor = self.client.history(self.chat_id, cursor=self.older)
        page = [m for m in (api.to_message(e) for e in events) if m]
        with self.lock:
            have = {m["id"] for m in self.messages}
            self.messages = [m for m in page if m["id"] not in have] + self.messages
            self.older = cursor if events and cursor != self.older else ""
        self._fetch_thumbs(page)

    def _job_send(self, local_id: str) -> None:
        item = next((m for m in self.outbox if m["id"] == local_id), None)
        if item is None:
            return
        try:
            if self.client is None:
                raise api.ApiError("not connected", "network")
            uploads = []
            for file in item["attachments"]:
                if not file.get("upload"):
                    self.uploading = True
                    try:
                        data = Path(file["path"]).read_bytes()
                    except OSError:
                        raise api.ApiError("cannot read " + file["name"], "bad") from None
                    file["upload"] = self.client.upload(
                        file["name"], file["mime"], data, file.get("duration", 0),
                        file.get("waveform", ""))
                uploads.append(file["upload"])
            self.client.send(self.chat_id, item["text"], item["client_id"], uploads, item["reply_to"])
        except Exception:                    # noqa: BLE001 - never stuck on "sending"
            item["state"] = "failed"
            for file in item["attachments"]:
                file.pop("upload", None)     # an old upload slot may have expired
            raise
        finally:
            self.uploading = False
        item["state"] = "sent"
        for file in item["attachments"]:
            if file.get("temp"):
                try:
                    Path(file["path"]).unlink()
                except OSError:
                    pass
        with self.lock:
            self.waiting_after = self.messages[-1]["id"] if self.messages else ""
            self.waiting_since = time.time()
        try:
            self._job_sync()
        except api.ApiError as exc:          # it went out; the next poll will show it
            self.store.log(f"after send: {exc}")

    def _job_react(self, event_id: str, emoji: str) -> None:
        self.client.react(self.chat_id, event_id, emoji)
        self._job_sync()

    def _cached(self, url: str, name: str, folder: Path) -> Path:
        """A stable place for a file: signed links change, their path does not."""
        key = hashlib.sha1(url.split("?")[0].encode()).hexdigest()[:10]
        return folder / f"{key}-{safe_name(name)}"

    def _fetch_thumbs(self, page: list) -> None:
        for message in page[-12:]:
            for file in message["files"]:
                url = file.get("thumb") or ""
                if file["kind"] != "image" or not url:
                    continue
                path = self._cached(url, "thumb.jpg", self.store.cache)
                if not path.exists():
                    if url in self.thumbs:
                        continue
                    self.thumbs[url] = True
                    try:
                        store_module.atomic_write(path, self.client.download(url, 4 << 20))
                    except (api.ApiError, OSError):
                        continue
                file["local"] = str(path)

    def _download_file(self, message_id: str, index: int):
        file = self._file(message_id, index)
        if not file or not file.get("url"):
            return None
        path = self._cached(file["url"], file["name"], self.store.downloads)
        if not path.exists():
            try:
                data = self.client.download(file["url"])
            except api.ApiError:
                self._job_sync()             # signed links expire: get a fresh one
                file = self._file(message_id, index)
                data = self.client.download(file["url"])
            store_module.atomic_write(path, data)
        return path

    def _job_open(self, message_id: str, index: int) -> None:
        path = self._download_file(message_id, index)
        if not path:
            return
        try:
            media.open_path(path)
        except OSError:
            self.fail("no_open")

    def _message(self, message_id: str):
        with self.lock:
            return next((m for m in self.messages + self.outbox if m["id"] == message_id), None)

    def _file(self, message_id: str, index: int):
        message = self._message(message_id)
        if message and 0 <= index < len(message["files"]):
            return message["files"][index]
        return None

    # -- voice notes -----------------------------------------------------------
    def _audio_path(self, message_id: str, index: int):
        """The note's file if it is already on this machine."""
        message = self._message(message_id)
        if not message or not 0 <= index < len(message["files"]):
            return None
        own = message.get("attachments") or []
        if index < len(own) and Path(own[index]["path"]).exists():
            return Path(own[index]["path"])
        url = message["files"][index].get("url")
        if url:
            path = self._cached(url, message["files"][index]["name"], self.store.downloads)
            if path.exists():
                return path
        return None

    def play(self, message_id: str, index: int, fraction=None) -> None:
        """Tap on the play button (fraction None) or on the waveform."""
        key = f"{message_id}:{index}"
        player = self.player
        if player.loading == key:
            if fraction is None:
                player.cancel()                  # a second tap: never mind
            return
        if player.key == key and player.pcm:
            if fraction is None:
                player.toggle()
                if not player.playing and player.position == 0:
                    self.fail("no_play", 4)
            else:
                player.seek(fraction)
            return
        if not self._file(message_id, index):
            return
        start = fraction if fraction is not None else player.resume.get(key, 0.0)
        ticket = player.prepare(key)
        path = self._audio_path(message_id, index)
        if path:
            self._load_audio(ticket, key, path, start)
        else:
            self.jobs.put(("audio", self.generation, message_id, index, ticket, start))

    def _load_audio(self, ticket, key, path, start) -> None:
        threading.Thread(target=self.player.load, args=(ticket, key, path, start), daemon=True).start()

    def _job_audio(self, message_id: str, index: int, ticket: int, start: float) -> None:
        if ticket != self.player.turn:
            return
        try:
            path = self._download_file(message_id, index)
        except Exception:
            if ticket == self.player.turn:
                self.player.cancel()
            raise
        if path:
            self._load_audio(ticket, f"{message_id}:{index}", path, start)
        else:
            self.player.cancel()

    def _play_failed(self, path) -> None:
        self.store.log(f"could not play {Path(path).suffix} file")
        self.fail("no_play")

    def _track_drag(self, ctx) -> None:
        """Follow the pointer while the button is held on a waveform."""
        press = getattr(ctx.notch, "press", None)
        if press and press is not self.ended_press and press[0].startswith("instinct.seek:"):
            key = press[0].split(":", 1)[1]
            pointer = getattr(ctx.notch, "pointer_at", None)
            if self.button_down():
                if pointer and key in self.bars:
                    x, width = self.bars[key]
                    self.drag = (key, max(0.0, min(1.0, (pointer[0] - x) / width)))
                return
            self.ended_press = press
        if self.drag:
            (key, fraction), self.drag = self.drag, None
            message_id, _, index = key.rpartition(":")
            self.play(message_id, int(index), fraction)

    # -- linking -------------------------------------------------------------
    def login(self, ctx) -> None:
        if self.link_step:
            return
        self.error_key, self.manual_face = "", False
        self.link_step = "installing"
        self.login_turn += 1
        threading.Thread(target=self._login_worker, args=(self.login_turn,), daemon=True).start()

    def spawn_login(self, session: Path, status: Path):
        return subprocess.Popen([sys.executable, str(HERE / "instinct_login.py"), str(session),
                                 str(status), str(self.store.profile)],
                                cwd=str(HERE), creationflags=NO_WINDOW,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _login_worker(self, turn: int) -> None:
        word = "error"
        with tempfile.TemporaryDirectory(prefix="echo-instinct-") as folder:
            session, status = Path(folder) / "session.bin", Path(folder) / "status"
            try:
                process = self.login_process = self.spawn_login(session, status)
                deadline = time.monotonic() + LOGIN_WAIT
                while time.monotonic() < deadline and turn == self.login_turn:
                    ended = process.poll() is not None
                    try:
                        word = status.read_text(encoding="utf-8").strip()
                    except OSError:
                        pass
                    if session.exists() or ended:
                        break
                    if word in ("installing", "open"):
                        self.link_step = word
                    time.sleep(0.4)
                cookie, gated = store_module.read_session(session)
                if turn == self.login_turn and not cookie and process.poll() is None:
                    word = "timeout"
                if process.poll() is None:
                    try:
                        process.wait(timeout=5 if cookie else 0.1)
                    except subprocess.TimeoutExpired:
                        process.kill()
            except OSError as exc:
                cookie, gated, word = "", "", f"error:{exc}"
        if turn != self.login_turn:
            return                           # cancelled
        self.store.log(f"login window: {'got a session' if cookie else word}")
        if cookie:
            self.adopt(cookie, gated)
            return
        self.link_step = ""
        if word == "closed":
            self.fail("closed", 60)
        elif word == "timeout":
            self.fail("timeout", 60)
        else:                                # the window cannot work here
            self.manual_face = True
            self.fail("no_window", 3600)

    def adopt(self, cookie: str, gated: str) -> None:
        """A session from the window or the paste box: keep it first, then verify."""
        store_module.write_session(self.store.session, cookie, gated)
        with self.lock:
            self.signed_in, self.client = True, None
            self.state_word, self.link_step, self.manual_face = "connecting", "", False
            self.error_key, self.failures = "", 0
        self.jobs.put(("connect", self.generation, cookie, gated))

    def cancel_login(self) -> None:
        self.login_turn += 1
        self.link_step = ""
        process, self.login_process = self.login_process, None
        if process is not None and process.poll() is None:
            process.kill()

    def link(self, ctx, from_clipboard: bool = False) -> None:
        typed = str(ctx.notch.field_text(ui.COOKIE_FIELD, "") or "").strip()
        if from_clipboard or not typed:
            kind, value = media.clipboard_read()
            typed = value if kind == "text" else typed
        cookie, gated = api.parse_cookie(typed)
        ctx.notch.set_field_text(ui.COOKIE_FIELD, "")     # a secret does not stay on screen
        if not cookie:
            self.fail("bad_cookie")
            return
        ctx.notch.end_typing()
        self.adopt(cookie, gated)

    def signout(self, ctx) -> None:
        self.cancel_login()
        self.recorder.stop()
        self.player.stop()
        speech.speaker.stop()
        self.drag = None
        with self.lock:
            self.generation += 1
            self.signed_in, self.client, self.manual_face = False, None, False
            self.messages, self.outbox, self.tray, self.reply = [], [], [], None
            self.chat_id = self.user_id = self.who = ""
            self.older = None
            self.seen_id = self.notified_id = ""
            self.unread, self.waiting_since, self.scroll = 0, 0.0, 0.0
            self.state_word, self.error_key = "out", ""
            self.layouts.clear()
        self.store.sign_out()

    # -- voice, check-up and plans -------------------------------------------
    def control(self):
        return self.ctx.skill("control")

    def flash(self, key: str) -> None:
        self.flash_text = self.t[key].format(name=self.name)
        self.flash_until = time.time() + 3

    def speak(self, text: str) -> None:
        control = self.control()
        if control is None:
            self.fail("no_control", 4)
            return
        if not control.call("voice.say", {"text": text, "rate": self.setting("speak_rate", 0)},
                            via="instinct").get("ok"):
            self.fail("no_play", 4)

    def toggle_voice(self) -> None:
        on = not self.setting("speak", False)
        self.ctx.skill_settings("instinct").set("speak", on)
        if not on:
            speech.speaker.stop()
        self.flash("voice_on" if on else "voice_off")

    def read_last(self) -> None:
        with self.lock:
            last = next((m for m in reversed(self.messages)
                         if m["role"] == "assistant" and m["text"]), None)
        if last:
            self.speak(last["text"])
        else:
            self.flash("nothing")

    @property
    def mode(self) -> str:
        return autonomy.mode_of(self.ctx.notch.settings)

    def added(self) -> list:
        at, cached = self._ext_cache
        if time.monotonic() - at > 1.0:
            cached = self.extensions.all()
            self._ext_cache = (time.monotonic(), cached)
        return cached

    def control_state(self) -> dict:
        """Where the open turn came from, how many steps it used, and its last step."""
        hands = getattr(self.ctx.notch, "hands", None)
        if hands is None:
            return {}
        try:
            state = hands.status()
            rows = hands.recent(1)
        except Exception:                    # noqa: BLE001 - a panel never breaks the tab
            return {}
        last = ""
        if rows:
            row = rows[-1]
            last = str(row.get("op") or row.get("target") or "")[:24]
        review = getattr(getattr(self.ctx.notch, "mock", None), "review", None)
        try:
            waiting = int(review.count()) if review is not None else 0
        except Exception:                    # noqa: BLE001
            waiting = 0
        return {"enabled": bool(state.get("enabled")), "busy": bool(state.get("busy")),
                "source": str(state.get("source") or ""), "steps": int(state.get("steps") or 0),
                "budget": int(state.get("budget") or 0), "last": last, "review": waiting}

    def scripts(self) -> list:
        """The saved scripts with what each one does, asked of control once a second."""
        at, cached = self._scripts_cache
        if time.monotonic() - at > 1.0:
            control, rows = self.control(), []
            if control is not None:
                try:
                    result = control.call("scripts.list", {}, via="instinct")
                    rows = [{"name": str(row.get("name") or ""),
                             "does": str(row.get("does") or "")}
                            for row in (result.get("rows") or []) if row.get("name")]
                    if not rows:                 # an older control: names only
                        rows = [{"name": line.strip(), "does": ""} for line in
                                str(result.get("out") or "").splitlines()[1:] if line.strip()]
                except Exception:            # noqa: BLE001
                    rows = []
            cached = rows
            self._scripts_cache = (time.monotonic(), cached)
        return [dict(row) for row in cached]

    def ask_instinct(self, goal: str) -> None:
        if not self.signed_in:
            self.fail("need_link", 4)
        elif agent.consult(self.ctx.notch, goal):
            self.tab = "chat"
            self.flash("sent")
        else:
            self.flash("later")

    def watch(self, ctx) -> None:
        """A check-up on a timer, if he asked for one; problems go to Instinct."""
        try:
            hours = float(self.setting("watch_hours", "0") or 0)
        except ValueError:
            hours = 0
        if hours and time.time() >= self.next_watch and self.scan["state"] != "running":
            self.next_watch = time.time() + hours * 3600
            self.watch_due = True
            self.start_scan(show=False)
        if self.watch_due and self.watch_done:
            self.watch_due = self.watch_done = False
            found = [f for f in self.scan.get("findings", []) if f["level"] in ("bad", "warn")]
            if not found:
                return
            ctx.notify(self.name, self.t["watch_found"], icon="shield", tab="instinct")
            if self.mode != "ask":
                agent.consult(ctx.notch, self.scan_prompt())

    def start_scan(self, show: bool = True) -> None:
        if show:
            self.tab, self.panel_scroll = "scan", 0.0
        control = self.control()
        if control is None:
            self.fail("no_control", 4)
            return
        if self.scan["state"] == "running":
            return
        self.scan = {"state": "running"}
        self.watch_done = False

        def work():
            try:
                result = control.call("health.scan", via="instinct")
                if result.get("findings") is None or result.get("score") is None:
                    self.scan = {"state": "failed"}
                    self.store.log(f"scan: {str(result.get('out'))[:200]}")
                else:
                    self.scan = {"state": "done", "findings": result["findings"],
                                 "head": health.summarise(result["findings"], str(self.setting("language", "ar"))),
                                 "path": result.get("path", "")}
            except Exception as exc:         # noqa: BLE001 - never stuck on "checking"
                self.scan = {"state": "failed"}
                self.store.log(f"scan: {type(exc).__name__}: {exc}")
            self.watch_done = True
        threading.Thread(target=work, daemon=True).start()

    def scan_prompt(self) -> str:
        bad = [f"{f['title']} ({f['detail']})" for f in self.scan.get("findings", [])
               if f["level"] in ("bad", "warn")]
        if not bad:
            return self.t["fine_prompt"]
        return self.t["fix_prompt"].format(items=" | ".join(bad[:5])[:420])

    def draft(self, ctx, text: str) -> None:
        """Put words in his message box. They are sent only when he presses Enter."""
        if not self.signed_in:
            self.fail("need_link", 4)
            return
        self.tab = "chat"
        ctx.notch.begin_typing(ui.FIELD, text)

    def plans(self) -> list:
        """The saved plans, re-read at most once a second while being drawn."""
        at, cached = self._plans_cache
        if time.monotonic() - at > 1.0:
            cached = self.plans_store.all()[:30]
            self._plans_cache = (time.monotonic(), cached)
        return cached

    def step_plan(self, number: int) -> None:
        plan = self.plans_store.get(self.plan_id)
        if plan is None or not 1 <= number <= len(plan["steps"]):
            return
        now = plan["steps"][number - 1]["status"]
        self.plans_store.update(plan["id"], number,
                                {"todo": "doing", "doing": "done", "done": "todo"}.get(now, "todo"))
        self._plans_cache = (0.0, [])

    def _script_action(self, ctx, what: str, name: str) -> None:
        """Run or bin one saved script, after a second press of the same button."""
        what = what.removeprefix("script_")          # "script_run" -> "run"
        key = f"{what}:{name}"
        if self.armed != key or self.armed_until <= time.time():
            self.armed, self.armed_until = key, time.time() + 4.0
            return
        self.armed, self.armed_until = "", 0.0
        if what == "run":
            self._run_script(ctx, name)
            return
        folder = Path(ctx.notch.data_dir) / "scripts"
        target = folder / name
        bin_folder = Path(ctx.notch.data_dir) / "scripts-trash"
        try:
            if not target.is_file() or target.parent != folder:
                raise OSError("no such script")
            bin_folder.mkdir(parents=True, exist_ok=True)
            target.replace(bin_folder / f"{int(time.time())}-{name}")
        except OSError:
            self.flash_text = self.t["script_kept"]
        else:
            self.flash_text = self.t["script_gone"].format(op=name)
        self.flash_until = time.time() + 4
        self._scripts_cache = (0.0, [])

    def fail_text(self, text: str) -> None:
        self.flash_text, self.flash_until = str(text)[:120], time.time() + 4

    def new_script(self, ctx) -> None:
        """Start one the way it is made: a sentence in the chat, which is where recipes run."""
        if not self.signed_in:
            self.fail("need_link", 4)
            return
        self.scripts_open, self.panel_scroll = False, 0.0
        self.draft(ctx, self.t["script_prompt"])

    def _run_script(self, ctx, name: str) -> None:
        """Run it on a worker: a script can take its whole timeout, and the notch draws.

        What it printed comes back into the panel, so pressing Run tells him what
        happened instead of only that something was started.
        """
        control = self.control()
        if control is None:
            self.fail("no_control", 4)
            return
        if self.script_running:
            return                          # one at a time: the output has one place
        self.script_running, self.script_run = name, None

        def work():
            try:
                result = control.call("scripts.run", {"name": name},
                                      guard=control.guard(confirmed=True), via="instinct")
                # The last line a script prints is the one that says how it went.
                lines = [line.strip() for line in str(result.get("out") or "").splitlines()
                         if line.strip()]
                out = (lines[-1] if lines else "") if result.get("ok") \
                    else str(result.get("out") or self.t["script_kept"]).strip()
                self.script_run = {"name": name, "ok": bool(result.get("ok")),
                                   "out": out[:400]}
            except Exception as exc:         # noqa: BLE001 - the panel stays usable
                self.script_run = {"name": name, "ok": False,
                                   "out": f"{type(exc).__name__}: {exc}"[:400]}
            finally:
                self.script_running = ""

        threading.Thread(target=work, name="echo-script", daemon=True).start()

    def open_script(self, name: str) -> None:
        folder = Path(self.ctx.notch.data_dir) / "scripts"
        target = folder / name
        if target.is_file() and target.parent == folder:
            report.open_file(target)
        else:
            self.fail_text(self.t["script_kept"])

    def open_folder(self, name: str) -> None:
        folder = Path(self.ctx.notch.data_dir) / name
        folder.mkdir(parents=True, exist_ok=True)
        report.open_file(folder)

    def _tool_action(self, ctx, name: str, rest: str) -> bool:
        control = self.control()
        if name == "tab" and rest in ("chat", "scan", "plans", "tools"):
            self.tab, self.panel_scroll, self.plan_id = rest, 0.0, ""
            if rest != "chat":
                ctx.notch.end_typing()
        elif name == "voice_toggle":
            self.toggle_voice()
        elif name == "scan":
            self.start_scan()
        elif name == "scan_report" and self.scan.get("path"):
            report.open_file(self.scan["path"])
        elif name == "scan_ask" and self.scan.get("state") == "done":
            if self.mode == "ask":
                self.draft(ctx, self.scan_prompt())
            else:
                self.ask_instinct(self.scan_prompt())
        elif name == "plan_run":
            plan = self.plans_store.get(self.plan_id)
            if plan:
                steps = " | ".join(f"{n}. {s['title']}" for n, s in enumerate(plan["steps"], 1)
                                   if s["status"] != "done")
                self.ask_instinct(f"نفّذ الخطة {plan['id']} ({plan['title']}) خطوة خطوة، وعلّم كل خطوة "
                                  f"خلصت بـ plan.update. الباقي: {steps}")
        elif name == "mode" and rest in autonomy.MODES:
            if rest == "full" and self.mode != "full" \
                    and not ctx.notch.settings.get("agent_full_ack", False):
                self.pending_full = True        # the warning first; his word switches it on
            elif rest != self.mode:
                ctx.notch.hands.stop()          # nothing carries over between levels
                ctx.notch.settings.set("agent_autonomy", rest)
                self.pending_full = False
        elif name == "full_ack":
            ctx.notch.settings.set("agent_full_ack", True)
            ctx.notch.hands.stop()
            ctx.notch.settings.set("agent_autonomy", "full")
            self.pending_full = False
        elif name == "full_cancel":
            self.pending_full = False
        elif name == "scripts_open":
            self.scripts_open, self.panel_scroll = True, 0.0
            self._scripts_cache = (0.0, [])
        elif name == "scripts_back":
            self.scripts_open, self.panel_scroll = False, 0.0
        elif name in ("script_run", "script_delete") and rest:
            self._script_action(ctx, name, rest)
        elif name == "trust":
            self.extensions.set_trust(rest, not self.extensions.trusted(rest))
            self._ext_cache = (0.0, [])
        elif name == "stop_all":
            ctx.notch.hands.stop()
            speech.speaker.stop()
        elif name == "scan_say" and self.scan.get("state") == "done":
            self.speak(health.text(self.scan["findings"], str(self.setting("language", "ar"))))
        elif name == "plan_open":
            self.plan_id, self.panel_scroll = rest, 0.0
        elif name == "plan_back":
            self.plan_id, self.panel_scroll = "", 0.0
        elif name == "plan_step" and rest.isdigit():
            self.step_plan(int(rest))
        elif name == "plan_export" and control is not None:
            control.call("plan.export", {"ident": self.plan_id}, via="instinct")
        elif name == "plan_new":
            self.draft(ctx, self.t["plan_prompt"])
        elif name == "read_last":
            self.read_last()
        elif name == "hush":
            speech.speaker.stop()
        elif name == "reports":
            self.open_folder("reports")
        elif name == "scripts_dir":
            self.open_folder("scripts")
        elif name == "scripts_new":
            self.new_script(ctx)
        elif name == "script_open" and rest:
            self.open_script(rest)
        elif name == "teach":
            if not self.signed_in:
                self.fail("need_link", 4)
            else:
                ctx.notch.commands.invoke("instinct.teach")
                self.tab = "chat"
        else:
            return False
        return True

    # -- composing -------------------------------------------------------------
    def attach(self, paths, temp: bool = False) -> int:
        added = 0
        for raw in paths:
            path = Path(str(raw))
            try:
                if not path.is_file():
                    self.fail("no_file")
                    continue
                size = path.stat().st_size
            except OSError:
                self.fail("no_file")
                continue
            if size > api.MAX_UPLOAD or not size:
                self.fail("too_big" if size else "no_file", name=path.name)
                continue
            with self.lock:
                if len(self.tray) >= MAX_FILES:
                    self.fail("too_many")
                    break
                if any(f["path"] == str(path) for f in self.tray):
                    continue
                self.tray.append({"path": str(path), "name": path.name, "size": size, "temp": temp,
                                  "mime": mimetypes.guess_type(path.name)[0]
                                  or "application/octet-stream"})
            added += 1
        return added

    def _attach_bytes(self, data: bytes, stem: str) -> None:
        path = self.store.outgoing / f"{stem}-{time.strftime('%H%M%S')}.png"
        store_module.atomic_write(path, data)
        self.attach([path], temp=True)

    def paste(self, ctx) -> None:
        kind, value = media.clipboard_read()
        if kind == "files":
            self.attach(value)
        elif kind == "image":
            self._attach_bytes(value, "pasted")
        elif kind == "text" and value:
            text = str(ctx.notch.field_text(ui.FIELD, "") or "")
            ctx.notch.begin_typing(ui.FIELD, text + " ".join(value.split()))
        else:
            self.fail("no_clip", 3)

    def shot(self) -> None:
        """A picture of the screen goes to the tray; it is sent only when you press send."""
        def work():
            try:
                data = media.screenshot()
                if data:
                    self._attach_bytes(data, "screen")
                else:
                    self.fail("no_file")
            except Exception as exc:         # noqa: BLE001
                self.store.log(f"screenshot: {exc}")
                self.fail("no_file")
        threading.Thread(target=work, daemon=True).start()

    def pick(self) -> None:
        def work():
            try:
                self.attach(media.pick_files(self.name))
            except Exception as exc:         # noqa: BLE001
                self.store.log(f"file dialog: {exc}")
                self.fail("no_file")
        threading.Thread(target=work, daemon=True).start()

    def queue_message(self, text: str, files: list, reply=None) -> None:
        client_id = secrets.token_hex(8)
        item = {"id": "~" + client_id, "client_id": client_id, "role": "user", "kind": "message",
                "text": text, "at": time.time(), "state": "sending", "attachments": files,
                "reply": reply["text"][:80] if reply else "", "reply_to": reply["id"] if reply else "",
                "files": [{"kind": f["mime"].split("/")[0] if f["mime"].split("/")[0] in
                           ("image", "audio", "video") else "file", "name": f["name"],
                           "size": f["size"], "duration": f.get("duration", 0),
                           "waveform": f.get("waveform", ""), "url": "",
                           "local": f["path"] if f["mime"].startswith("image/") else ""}
                          for f in files],
                "options": [], "link": "", "read": False, "mine": "", "theirs": "", "who": ""}
        with self.lock:
            self.outbox.append(item)
            self.scroll = 0.0
            self.error_key = ""
        self.jobs.put(("send", self.generation, item["id"]))

    def submit(self, ctx) -> None:
        if not self.signed_in:
            return
        text = str(ctx.notch.field_text(ui.FIELD, "") or "").strip()
        with self.lock:
            files, self.tray = self.tray, []
            reply, self.reply = self.reply, None
        if not text and not files:
            return
        ctx.notch.set_field_text(ui.FIELD, "")
        self.queue_message(text, files, reply)

    def voice_start(self, ctx) -> None:
        dictation = ctx.skill("voice") if hasattr(ctx, "skill") else None
        if dictation is not None and getattr(dictation, "listening", False):
            dictation.stop()                 # one owner for the microphone
        ctx.notch.end_typing()
        ctx.notch.pinned = True
        self.player.cancel()
        self.player.pause()
        self.recorder.start()

    def voice_send(self) -> None:
        if self.recorder.state != "recording":
            self.recorder.stop()
            return
        pcm = self.recorder.stop()
        if len(pcm) < media.RATE:            # under half a second
            self.fail("short", 3)
            return

        def work():
            try:
                note = media.save_voice(pcm, self.store.outgoing, self._ensure)
            except Exception as exc:         # noqa: BLE001
                self.store.log(f"voice: {exc}")
                self.fail("no_file")
                return
            with self.lock:
                reply, self.reply = self.reply, None
            self.queue_message("", [note], reply)
        threading.Thread(target=work, daemon=True).start()

    # -- echo's hooks ------------------------------------------------------------
    def drop(self, ctx, paths) -> bool:
        """Files dropped while this tab is up become attachments."""
        if not self.signed_in or getattr(ctx.notch, "active", "") != "instinct":
            return False                     # leave them to the shelf
        return bool(self.attach(paths)) or bool(self.tray)

    def wheel(self, ctx, direction: int) -> bool:
        if self.tab != "chat":
            self.panel_scroll = max(0.0, min(self.panel_max,
                                             self.panel_scroll + (-44 if direction > 0 else 44)))
            return True
        if not self.signed_in:
            return False
        self.scroll = max(0.0, min(self.max_scroll, self.scroll + (48 if direction > 0 else -48)))
        if direction > 0 and self.older and self.scroll >= self.max_scroll - 1:
            if not any(j[0] == "older" for j in list(self.jobs.queue)):
                self.jobs.put(("older", self.generation))
        return True

    def tick(self, ctx, dt: float) -> None:
        self.player.poll()
        self.watch(ctx)
        problem = speech.speaker.poll()
        if problem:
            self.fail("no_voice" if problem == "no_voice" else "no_play", 8)
        self._track_drag(ctx)
        if self.pending_notes:
            note, self.pending_notes = self.pending_notes[-1], []
            ctx.notify(self.name, note, icon="chat", tab="instinct")
        if self.viewing() and self.signed_in:
            with self.lock:
                self.unread = 0
                if self.messages:
                    self.seen_id = self.messages[-1]["id"]
            if self.next_poll - time.time() > 8 and not self.failures:
                self.next_poll = 0.0         # just opened: look now
                self.jobs.put(("sync", self.generation)) if self.client else None
        if self.recorder.state == "failed":
            self.store.log("microphone: " + self.recorder.error)
            self.recorder.stop()
            self.fail("no_mic")
        elif self.recorder.state == "recording" and self.recorder.seconds >= media.MAX_SECONDS:
            self.voice_send()

    def pill(self, ctx) -> str:
        if self.player.playing and not self.viewing():
            total = self.player.duration_ms
            return f"▶ {ui.clock(total * self.player.progress(self.player.key))} / {ui.clock(total)}"
        if self.unread and self.setting("badge", True):
            return f"{self.name} · {self.unread}"
        return ""

    def state(self, ctx) -> dict:
        return {}

    def face(self) -> str:
        if self.signed_in:
            return "chat"
        if self.link_step:
            return "linking"
        return "manual" if self.manual_face else "signed_out"

    def height(self, ctx, width: float) -> float:
        if self.tab != "chat":
            return 408.0
        return {"chat": 408.0, "manual": 334.0}.get(self.face(), 304.0)

    def snapshot(self, ctx) -> dict:
        t, now = self.t, time.time()
        with self.lock:
            face = self.face()
            shown = []
            for message in self.messages + [m for m in self.outbox]:
                item = dict(message, state=message.get("state", ""))
                if item["state"] == "sent":
                    item["state"] = ""
                # A line echo wrote into the thread carries the mark in its text,
                # so it still reads as echo's after the server sends it back.
                text = str(item.get("text") or "")
                if text.startswith(MARK):
                    item["origin"], item["text"] = "echo", text[len(MARK):].lstrip()
                else:
                    item["origin"] = "user" if item.get("role") == "user" else ""
                quoted = str(item.get("reply") or "")
                if quoted.startswith(MARK):
                    item["reply"] = quoted[len(MARK):].lstrip()
                stamp = time.localtime(item["at"])
                same_day = stamp[:3] == time.localtime(now)[:3]
                item["time"] = time.strftime("%H:%M" if same_day else "%d/%m %H:%M", stamp)
                shown.append(item)
            recorder = self.recorder
            status, tone = t[self.state_word], "ok" if self.state_word == "linked" else (
                "bad" if self.state_word in ("offline", "blocked") else "quiet")
            if face == "chat" and self.uploading:
                status = t["uploading"]
            elif face == "chat" and self.player.loading:
                status = t["audio_loading"]
            elif face == "chat" and self.waiting_since:
                status = t["typing"].format(name=self.name)
            elif self.flash_until > now:
                status = self.flash_text
            elif face == "chat" and self.who and self.state_word == "linked":
                status = f"{t['linked']} · {self.who}"
            error = ""
            if self.error_key and self.error_until > now:
                error = t.get(self.error_key, t["server"]).format(**{"name": "", **self.error_args})
            step = t.get("open" if self.link_step == "open" else self.link_step or "installing", "")
            return {"t": t, "mode": self.mode, "tab": self.tab, "speak": bool(self.setting("speak", False)),
                    "face": face, "name": self.name, "status": status, "tone": tone,
                    "level": t["level_" + self.mode],
                    "error": error, "link_step": step, "phone": str(self.setting("phone", "") or ""),
                    "messages": shown, "tray": list(self.tray), "reply": self.reply,
                    "waiting": bool(self.waiting_since), "armed": self.armed_until > now,
                    "full_ack": bool(self.ctx.notch.settings.get("agent_full_ack", False)),
                    "full_pending": self.pending_full, "control": self.control_state(),
                    "scripts_open": self.scripts_open,
                    "scripts": self.scripts() if self.scripts_open else [],
                    "armed_script": self.armed if self.armed_until > now else "",
                    "script_run": self.script_run, "script_running": self.script_running,
                    "recording": None if recorder.state not in ("starting", "recording") else {
                        "state": recorder.state, "seconds": recorder.seconds,
                        "level": recorder.level, "levels": recorder.levels[-40:]}}

    def draw(self, ctx, canvas, box) -> None:
        # Older echo sizes the panel from the view: keep a spacer of our height.
        skill = getattr(ctx.notch, "by_id", {}).get("instinct")
        if skill is not None and not hasattr(type(skill), "height"):
            skill.view = {"type": "spacer", "size": self.height(ctx, box.w)}
        ui.draw(self, ctx, canvas, box)

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("instinct.")
        name, _, rest = ident.partition(":")
        if name not in ("signout", "script_run", "script_delete"):
            self.armed_until = 0.0
        if self._tool_action(ctx, name, rest):
            return True
        if name == "login":
            self.login(ctx)
        elif name == "cancel_login":
            self.cancel_login()
        elif name == "manual":
            self.manual_face, self.error_key = True, ""
        elif name == "back":
            self.manual_face, self.error_key = False, ""
        elif name == "open_page":
            self._browse(LOGIN_URL)
        elif name == "web":
            self._browse(WEB_URL)
        elif name == "paste_cookie":
            self.link(ctx, from_clipboard=True)
        elif name == "link":
            self.link(ctx)
        elif name == "signout":
            if self.armed_until > time.time():
                self.armed_until = 0.0
                self.signout(ctx)
            else:
                self.armed_until = time.time() + 3.0
        elif name == "refresh":
            self.failures, self.next_poll = 0, 0.0
            self.jobs.put(("sync", self.generation) if self.client else
                          ("connect", self.generation, *store_module.read_session(self.store.session)))
        elif name == "send" or (name == "say" and not rest):
            self.submit(ctx)
        elif name == "attach":
            self.pick()
        elif name == "paste":
            self.paste(ctx)
        elif name == "shot":
            self.shot()
        elif name == "unattach":
            with self.lock:
                if rest.isdigit() and int(rest) < len(self.tray):
                    self.tray.pop(int(rest))
        elif name == "mic":
            self.voice_start(ctx)
        elif name == "voice_cancel":
            self.recorder.stop()
        elif name == "voice_send":
            self.voice_send()
        elif name == "reply_off":
            self.reply = None
        elif name == "latest":
            self.scroll = 0.0
        else:
            return self._message_action(ctx, name, rest, x)
        return True

    def _message_action(self, ctx, name: str, rest: str, x: float = 0.0) -> bool:
        message_id, _, index = rest.partition(":")
        message = self._message(message_id)
        if message is None:
            return False
        if name == "say":
            self.speak(message["text"])
        elif name == "copy":
            if message["text"] and media.clipboard_write(message["text"]):
                self.flash_text, self.flash_until = self.t["copied"], time.time() + 2
        elif name == "answer":
            quoted = str(message["text"] or "")
            if quoted.startswith(MARK):
                quoted = quoted[len(MARK):].lstrip()
            self.reply = {"id": message_id, "text": quoted or self.t["attachment"]}
            ctx.notch.begin_typing(ui.FIELD)
        elif name == "like":
            self.jobs.put(("react", self.generation, message_id, "❤️"))
        elif name in ("play", "seek") and index.isdigit():
            fraction = None
            key = f"{message_id}:{index}"
            if name == "seek" and key in self.bars:
                left, width = self.bars[key]
                fraction = max(0.0, min(1.0, (x - left) / width))
                self.drag, self.ended_press = None, getattr(ctx.notch, "press", None)
            self.play(message_id, int(index), fraction)
        elif name == "file" and index.isdigit():
            file = self._file(message_id, int(index))
            if file and file.get("url"):
                self.jobs.put(("open", self.generation, message_id, int(index)))
        elif name == "link_open":
            self._browse(message["link"])
        elif name == "option" and index.isdigit() and int(index) < len(message["options"]):
            self.queue_message(message["options"][int(index)], [],
                               {"id": message_id, "text": message["text"]})
            message["options"] = []
        elif name == "retry":
            message["state"] = "sending"
            self.jobs.put(("send", self.generation, message_id))
        elif name == "discard":
            with self.lock:
                self.outbox = [m for m in self.outbox if m["id"] != message_id]
        elif name != "pick":
            return False
        return True

    def _browse(self, url: str) -> None:
        if url.startswith(("https://", "http://")):
            try:
                webbrowser.open(url)
            except Exception:                # noqa: BLE001 - no default browser
                self.fail("browser")
