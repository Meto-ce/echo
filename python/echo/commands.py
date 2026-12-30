"""Commands typed into the notch chat.

He types an ordinary line in the Instinct tab - "شغّل الموسيقى", "مؤقت 5 دقايق",
"سكرين شوت" - presses Enter, and echo does it: the notch takes it before it is
sent, runs it against the skill that owns the action, and puts the *result*
back into the thread instead, so the conversation shows what happened and
Instinct's next reply can build on it.

The fast path is deliberately strict, because it used to eat sentences. «play
it i want you mor smart» was taken as a song called "it i want you mor smart"
and opened a Melanie Martinez track. So a line runs here only when it is an
exact, unambiguous command:

* a whole phrase from the catalogue («سكرين شوت», «المهارات», «الأوامر»...), or
* a number for the timer, or
* the song command in one of its two safe forms - an explicitly quoted name, or
  a name of a few words that resolves with confidence, or
* a name from a closed set the router can check (an installed skill, after
  «افتح»), or
* the confirm word for something already held.

Everything else is not a command. ``offer()`` returns False, the field's own
submit runs, and the sentence reaches Instinct untouched, exactly as if this
module did not exist. It is never answered with a warning and never opens
anything. When the router takes a line it cannot finish with confidence - a
short name that turns out not to be the song he meant - it hands the same line
back to the chat, so nothing is swallowed.

What may run, and where from, is the rest of the point of this module:

* Only text typed into the notch's own chat field is a command. A reply, a
  notification, a dropped file, a note or another skill's output can never run
  one: ``offer()`` refuses every source except ``"typed"``, and only a field
  that belongs to a chat skill is considered at all.
* Commands that change something on the machine are ``confirm`` tier: they wait
  for him to type the confirm word in the same field, and nothing runs until he
  does. Everything else is ``read``, ``ui`` or ``control`` and runs at once.
* Every command - run, held, cancelled or refused - is one line in
  ``data/commands.log``, and ``/log`` shows the last few in the chat.

The router lives in the core and reaches the skills the way a button click
does: ``Skill.action(ctx, ident, 0, 0)``. A skill's code is never imported here.
"""
from __future__ import annotations

import datetime
import json
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from . import music, screen

# Least to most dangerous. "confirm" is the only tier that holds the command.
TIERS = ("read", "ui", "control", "confirm")
# A route, not a result: the line was given back to the chat untouched, so the
# thread already holds it and a result line would be echo answering his sentence.
STOP_PHRASES = frozenset({"وقف", "اوقف", "stop", "/stop", "وقف التنفيذ", "اقفل التنفيذ"})
HANDED = "handed"
SONG_WORDS = 4               # a name of a few words; anything longer is a sentence
CONFIRM_SECONDS = 45
LOG_BYTES = 200 * 1024
LINE_LIMIT = 400
CHAT_SKILLS = ("instinct",)          # skills whose message box may carry a command

# Both sides of a confirmation, written the way normalise() leaves them.
CONFIRM_WORDS = frozenset({"تاكيد", "اكد", "اكيد", "موكد", "نفذ", "تمام", "confirm", "yes", "y",
                           "ok", "okay", "go"})
CANCEL_WORDS = frozenset({"الغاء", "الغي", "لا", "كلا", "بلاش", "استني", "cancel", "no", "n",
                          "stop"})

_DIACRITICS = dict.fromkeys(
    map(ord, "\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652\u0653\u0654\u0655\u0670\u0640"), None)
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي",
                          "ؤ": "و", "ة": "ه", "ۀ": "ه"})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_EDGES = " \t\r\n؟?!.،,؛;:…"

# What echo puts in front of a line it writes into the Instinct thread itself.
# Instinct has no way to say "this is not the user", so without this a step
# result reads as something he typed, on his phone as well as here. The
# Instinct skill draws any line with this mark as echo's, not his.
MARK = "echo: "


def fold(text) -> str:
    """Arabic spelling folded to one form: diacritics, tatweel, alef/yeh/hamza/ta-marbuta."""
    folded = str(text or "").translate(_DIACRITICS).translate(_LETTERS).translate(_DIGITS)
    return re.sub(r"\s+", " ", folded).strip()


def normalise(text) -> str:
    """The form both the phrases and his typing are compared in.

    Diacritics, tatweel and the spelling variants of alef, yeh, hamza and
    ta-marbuta are folded, Arabic-Indic digits become plain ones, Latin is
    lowercased, and the ends lose their punctuation. So «شغّلْ الموسيقى؟» and
    «شغل الموسيقي» are the same command.
    """
    return fold(text).strip(_EDGES).strip().lower()


def rx(source: str):
    """A pattern written in ordinary Arabic, matched against normalised text.

    The source is folded but not lowercased: folding must not touch ``(?P<name>``
    and friends, so case is handled by the compile flag instead.
    """
    return re.compile(fold(source), re.IGNORECASE)


def raw_rx(source: str):
    """A pattern for arguments that must arrive exactly as typed (paths, shells)."""
    return re.compile(source, re.IGNORECASE)


def ok(line: str):
    return True, line


def no(line: str):
    return False, line


class Call:
    """What a handler gets: the command, what matched, and its fixed argument."""

    __slots__ = ("command", "match", "argument", "text")

    def __init__(self, command: "Command", match, text: str) -> None:
        self.command = command
        self.match = match
        self.argument = command.argument
        self.text = text

    def group(self, name: str) -> str:
        return str(self.match.group(name) or "") if self.match is not None else ""


class Command:
    """One thing he can ask for: how it is said, what it costs, what runs."""

    __slots__ = ("ident", "skill", "tier", "phrases", "pattern", "summary", "usage", "run",
                 "raw", "argument", "threaded", "gate")

    def __init__(self, ident: str, skill: str, tier: str, summary: str, run, phrases=(),
                 pattern=None, usage: str = "", raw: bool = False, argument: str = "",
                 threaded: bool = False, gate=None) -> None:
        if tier not in TIERS:
            raise ValueError(f"{ident}: unknown tier {tier!r}")
        self.ident = ident
        self.skill = skill                 # "*" for commands that belong to no one skill
        self.tier = tier
        self.summary = summary             # one line, what he reads back
        self.run = run                     # run(router, ctx, call) -> (ok, line)
        self.usage = usage or (phrases[0] if phrases else ident)
        folded = []
        for phrase in phrases:                 # two spellings may fold to one
            key = normalise(phrase)
            if key and key not in folded:
                folded.append(key)
        self.phrases = tuple(folded)
        self.pattern = pattern
        self.raw = raw
        self.argument = argument           # a fixed verb for a shared handler
        self.threaded = threaded           # may block: runs off the drawing thread
        self.gate = gate                   # gate(router, match, line): is this really a command


# -- what a skill is called in Arabic -------------------------------------
ALIASES = {
    "الميديا": "media", "ميديا": "media", "الميوزك": "media", "الموسيقي": "media",
    "الاغاني": "media", "media": "media",
    "النظام": "system", "الجهاز": "system", "السيستم": "system", "system": "system",
    "المؤقت": "timer", "موقت": "timer", "التايمر": "timer", "timer": "timer",
    "النوتس": "note", "الملاحظات": "note", "النوته": "note", "note": "note", "notes": "note",
    "الديسك": "disk", "المساحه": "disk", "التخزين": "disk", "disk": "disk",
    "الاشعارات": "notifications", "التنبيهات": "notifications",
    "notifications": "notifications",
    "التحديد": "selection", "الكليبورد": "selection", "selection": "selection",
    "الرف": "shelf", "الشلف": "shelf", "shelf": "shelf",
    "الشات": "chat", "المحادثه": "chat", "chat": "chat",
    "انستنكت": "instinct", "instinct": "instinct",
    "الهود": "hud", "hud": "hud",
    "المايك": "voice", "الفويس": "voice", "voice": "voice",
}


# What a skill is called when echo talks about it, so the catalogue reads in his
# own language instead of echoing the manifest's English names.
LABELS = {
    "instinct": "انستنكت", "chat": "الشات", "media": "الميديا", "system": "النظام",
    "timer": "المؤقت", "note": "النوتس", "disk": "الديسك", "selection": "التحديد",
    "notifications": "الإشعارات", "shelf": "الرف", "hud": "الهود", "voice": "المايك",
}


def label_of(skill_id: str, fallback: str = "") -> str:
    return LABELS.get(skill_id) or fallback or skill_id


def find_skill(notch, wanted: str):
    """The installed skill a name points at, or None."""
    key = normalise(wanted)
    if not key:
        return None
    target = ALIASES.get(key, key)
    for skill in getattr(notch, "skills", []) or []:
        if skill.id == target or normalise(skill.name) == key:
            return skill if skill.enabled else None
    return None


def _live(notch, skill_id: str):
    """An enabled skill whose code loaded, or None."""
    skill = getattr(notch, "by_id", {}).get(skill_id)
    if skill is None or not skill.enabled or skill.error or skill.instance is None:
        return None
    return skill


def _act(notch, ctx, skill_id: str, ident: str) -> bool:
    """Press a button on another skill, the way its own view would."""
    skill = _live(notch, skill_id)
    if skill is None:
        return False
    try:
        return bool(skill.action(ctx, ident, 0.0, 0.0))
    except Exception:                                     # noqa: BLE001 - never break a command
        return False


def _track(ctx) -> str:
    """The playing track, for a result line that says what changed."""
    try:
        now = ctx.media.snapshot()
    except Exception:                                     # noqa: BLE001 - never break a command
        return ""
    if not now.get("has_session"):
        return ""
    title = str(now.get("title") or "").strip()
    artist = str(now.get("artist") or "").strip()
    return f"{title} · {artist}" if title and artist else title


def _clock(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


# -- the commands ----------------------------------------------------------
def _open(router, ctx, call):
    wanted = call.group("name")
    skill = find_skill(router.notch, wanted)
    if skill is None:
        # Not a tab: a program or a site, answered here instead of a round trip.
        target = _app_target(wanted)
        if target:
            return _open_app(router, ctx, call)
        return no(f"مفيش مهارة اسمها «{wanted}» — اكتب «المهارات» تشوف المتاح")
    if skill.id not in getattr(router.notch, "tabs", []):
        return no(f"{skill.name} مش ليها تاب")
    ctx.open_skill(skill.id)
    return ok(f"فتحت {skill.name}")


def _close(router, ctx, call):
    ctx.close()
    return ok("قفلت النوتش")


def _media(router, ctx, call):
    """Play, pause, next, previous, lyrics: the media skill's own buttons."""
    action = call.argument
    if action in ("play", "pause"):
        now = ctx.media.snapshot()
        if not now.get("has_session"):
            return no("مفيش حاجة شغالة دلوقتي")
        playing = bool(now.get("playing"))
        if action == "play" and playing:
            return ok(f"شغالة أصلاً — {_track(ctx)}")
        if action == "pause" and not playing:
            return ok(f"واقفة أصلاً — {_track(ctx)}")
        action = "playpause"
    if _act(router.notch, ctx, "media", action):
        track = _track(ctx)
        word = {"playpause": "الميديا", "next": "اللي بعدها", "prev": "اللي قبلها",
                "lyrics": "الكلمات"}.get(action, action)
        return ok(f"{word} — {track}" if track else word)
    return no("الميديا مش متاحة دلوقتي")


# Why the search library could not be installed, in his words. No traceback ever
# reaches the thread: the reason and the way out are the whole message.
INSTALL_REASONS = {
    "frozen": "مكتبة البحث مش جوه النسخة المبنية دي ومفيش Python على الجهاز أسطّبها بيه — عايزة build تاني",
    "busy": "مكتبة البحث بتتسطب دلوقتي",
    "recent": "تسطيب مكتبة البحث فشل قبل شوية",
    "timeout": "تسطيب مكتبة البحث خد وقت طويل",
    "pip": "مقدرتش أسطّب مكتبة البحث (النت أو pip)",
}


QUOTED = re.compile(r"^[«\"'“](?P<name>.+?)[»\"'”]$", re.DOTALL)


def song_name(raw: str) -> tuple:
    """(name, quoted) from what he typed after the play verb.

    «شغل «love me»» and play "love me" say "this is the name, take it as it is";
    «شغل love me» is a short name the resolver still has to agree with.
    """
    text = str(raw or "").strip()
    quoted = False
    match = QUOTED.match(text)
    if match is not None:
        text, quoted = match.group("name"), True
    text = re.sub(r"^(?:لي\s+)?(?:أغنية|اغنية|song|track)\s+", "", text, flags=re.IGNORECASE)
    return " ".join(text.split()).strip(" «»\"'").strip(), quoted


def _song_gate(router, match, line) -> bool:
    """Is this a song he named, or a sentence that happens to start with «شغل»?

    Two safe forms only: an explicitly quoted name, or a few words that could be
    a title. A pronoun on its own («play it», «شغل دي») names nothing, and
    anything longer than a few words is his message, not a command.
    """
    name, quoted = song_name(match.group("name"))
    if not name or not music.meaningful(name):
        return False
    if quoted:
        return True
    if len(name.split()) > SONG_WORDS:
        return False
    # «it عايزك أذكى» is a sentence that starts with a pronoun; «love me» is not.
    return not music.starts_like_a_sentence(name)


def _skill_gate(router, match, line) -> bool:
    """«افتح الميديا» is a command; «افتح الكلام ده» is a sentence."""
    name = match.group("name") if match is not None else ""
    return find_skill(router.notch, name) is not None or bool(_app_target(name))


# Programs and sites he opens by name. Opening one is the commonest thing he
# asks for, and it used to cost a whole round trip to Instinct: the words below
# are answered on this machine. Anything not in these tables is still a
# sentence, and still goes to Instinct.
SITES = {
    "يوتيوب": "https://www.youtube.com", "youtube": "https://www.youtube.com",
    "يوتيوب ميوزيك": "https://music.youtube.com", "youtube music": "https://music.youtube.com",
    "جوجل": "https://www.google.com", "google": "https://www.google.com",
    "جيميل": "https://mail.google.com", "gmail": "https://mail.google.com",
    "واتساب ويب": "https://web.whatsapp.com", "whatsapp": "https://web.whatsapp.com",
    "جيت هاب": "https://github.com", "github": "https://github.com",
    "فيسبوك": "https://www.facebook.com", "facebook": "https://www.facebook.com",
    "ريديت": "https://www.reddit.com", "reddit": "https://www.reddit.com",
}
APPS = {
    "كروم": "chrome", "chrome": "chrome", "جوجل كروم": "chrome",
    "ايدج": "msedge", "edge": "msedge", "فايرفوكس": "firefox", "firefox": "firefox",
    "نوتباد": "notepad", "notepad": "notepad", "المفكره": "notepad",
    "الحاسبه": "calc", "calculator": "calc", "calc": "calc",
    "الملفات": "explorer", "explorer": "explorer", "file explorer": "explorer",
    "الاعدادات": "ms-settings:", "settings": "ms-settings:",
    "مدير المهام": "taskmgr", "task manager": "taskmgr", "taskmgr": "taskmgr",
    "الطرفيه": "wt", "terminal": "wt", "powershell": "powershell", "cmd": "cmd",
    "كود": "code", "vscode": "code", "vs code": "code", "code": "code",
}


def _app_target(name: str) -> str:
    """What to open for a name, or "" when the name is not one we know."""
    key = normalise(name)
    return SITES.get(key) or APPS.get(key) or ""


def _app_gate(router, match, line) -> bool:
    """Only a name we can open here; everything else stays his sentence."""
    return bool(_app_target(match.group("name") if match is not None else ""))


def _open_app(router, ctx, call):
    """A program or a site by name: no model, no round trip."""
    name = call.group("name")
    target = _app_target(name)
    if not target:
        return no(f"مش عارف أفتح «{name}» من غير إنستنكت")
    control = getattr(router.notch.by_id.get("control"), "instance", None)
    if control is None:
        return no("مهارة control مش متاحة")
    guard = router.notch.hands.guard({}, confirmed=False)
    result = control.call("apps.launch", {"target": target}, guard=guard, via="command")
    if result.get("ok"):
        return ok(f"فتحت {name}")
    return no(str(result.get("out") or f"مقدرتش أفتح {name}"))


def _close_app(router, ctx, call):
    name = call.group("name")
    target = _app_target(name)
    if not target:
        return no(f"مش عارف أقفل «{name}»")
    control = getattr(router.notch.by_id.get("control"), "instance", None)
    if control is None:
        return no("مهارة control مش متاحة")
    guard = router.notch.hands.guard({}, confirmed=True)
    result = control.call("apps.close", {"target": target}, guard=guard, via="command")
    if result.get("ok"):
        return ok(f"قفلت {name}")
    return no(str(result.get("out") or f"مقدرتش أقفل {name}"))


def _hand_over(router, line: str) -> bool:
    """Send his own line on to Instinct, untouched, as if it had just been typed."""
    instance = router._chat_instance()
    if instance is None or not getattr(instance, "signed_in", False):
        return False
    try:
        hands = getattr(router.notch, "hands", None)
        if hands is not None:
            hands.note_typed("input:instinct.say", line)
        instance.queue_message(str(line), [], None)
        return True
    except Exception:                                        # noqa: BLE001 - never break a command
        return False


def _play_song(router, ctx, call):
    """A song by name: resolved on YouTube Music, then opened in the browser.

    Answers with the route it took as well as the line, so the log says what
    happened: resolved, installed then resolved, install failed, search page, or
    handed back to the chat because the name did not resolve with confidence.
    """
    name, quoted = song_name(call.group("name"))
    if not normalise(name) or not music.meaningful(name):
        # The gate refuses these; if one arrives anyway the line goes back to
        # the chat rather than being answered.
        if _hand_over(router, call.text):
            return True, "", HANDED
        return False, music.ASK, "ask"
    route = "resolved"
    if not music.available():
        router.say("بجهّز يوتيوب ميوزيك أول مرة…")
        worked, why = music.install(getattr(router.notch, "data_dir", None))
        if not worked:
            reason = INSTALL_REASONS.get(why, "مقدرتش أجهّز يوتيوب ميوزيك")
            if music.open_url(music.search_url(name)):
                return False, f"{reason} — فتحتلك البحث في يوتيوب ميوزيك", "install-failed"
            return False, f"{reason} ومقدرتش أفتح المتصفح", "install-failed"
        route = "installed"
    router.say(f"بدور على «{name}» في يوتيوب ميوزيك…")
    track = music.resolve(name)
    sure = track is not None and (quoted or bool(track.get("confident", True)))
    if not sure:
        # A short name that did not resolve to the song he probably meant: his
        # message goes to Instinct as typed, and it can run the song op with the
        # name it understood. Nothing is opened on a guess.
        if _hand_over(router, call.text):
            return True, "", HANDED
        if track is None and music.open_url(music.search_url(name)):
            return False, f"ملقيتش «{name}» — فتحتلك البحث في يوتيوب ميوزيك", "search"
        return False, "ملقيتش الأغنية ومقدرتش أفتح المتصفح", "search"
    if not music.open_url(track["url"]):
        return False, f"لقيت «{track['title']}» بس مقدرتش أفتح المتصفح", "open-failed"
    artist = f" — {track['artist']}" if track.get("artist") else ""
    return True, f"بشغل «{track['title']}»{artist}", route


def _sound(router, ctx, call):
    action = call.argument
    words = {"volume_up": "عليت الصوت", "volume_down": "وطيت الصوت",
             "volume_mute": "ظبطت الكتم", "brightness_up": "نورت الشاشة",
             "brightness_down": "وطيت السطوع"}
    if _act(router.notch, ctx, "system", action):
        return ok(words.get(action, "تم"))
    # The system skill is off: the same calls the core owns still work.
    probe = ctx.system
    if action == "volume_up":
        probe.volume_step(1)
    elif action == "volume_down":
        probe.volume_step(-1)
    elif action == "volume_mute":
        probe.toggle_mute()
    elif action == "brightness_up":
        probe.brightness_step(1)
    elif action == "brightness_down":
        probe.brightness_step(-1)
    else:
        return no("مهارة النظام مش متاحة")
    return ok(words.get(action, "تم"))


def _switch(router, ctx, call):
    """The system tab's switches: wifi, bluetooth, DND, notifications, windows tools."""
    action = call.argument
    words = {"wifi": "ظبطت الواي فاي", "bluetooth": "فتحت إعدادات البلوتوث",
             "dnd": "بدّلت وضع عدم الإزعاج", "notifications_clear": "فضّيت الإشعارات",
             "taskmgr": "فتحت مدير المهام", "settings": "فتحت إعدادات ويندوز"}
    if _act(router.notch, ctx, "system", action):
        return ok(words.get(action, "تم"))
    if action == "notifications_clear":
        ctx.notifications.clear()
        return ok(words[action])
    if action == "dnd":
        ctx.notifications.set_dnd(not ctx.notifications.data["dnd"])
        return ok(words[action])
    return no("مهارة النظام مش متاحة")


def _screenshot(router, ctx, call):
    path = screen.save(Path(router.notch.data_dir) / "screenshots")
    if path is None:
        return no("مقدرتش آخد سكرين شوت على النظام ده")
    return ok(f"سكرين شوت — {path}")


def _timer_start(router, ctx, call):
    skill = _live(router.notch, "timer")
    if skill is None:
        return no("المؤقت مش متاح")
    try:
        count = int(call.group("count"))
    except ValueError:
        return no("مش فاهم المدة")
    unit = call.group("unit")
    factor = 60                                   # bare number means minutes
    if unit in ("دقيقه", "دقايق", "د", "m", "min", "mins", "minute", "minutes"):
        factor = 60
    elif unit in ("ساعه", "ساعات", "س", "h", "hr", "hrs", "hour", "hours"):
        factor = 3600
    elif unit in ("ثانيه", "ثواني", "ث", "s", "sec", "secs", "second", "seconds"):
        factor = 1
    elif unit:
        return no(f"مش فاهم «{unit}» — استخدم ثواني أو دقايق أو ساعات")
    seconds = count * factor
    if seconds <= 0:
        return no("المدة لازم تكون أكبر من صفر")
    if seconds % 60 == 0:
        skill.action(ctx, f"preset:{seconds // 60}", 0.0, 0.0)
    else:
        # The skill's preset only takes whole minutes: a shorter timer is set on
        # the same fields its own preset branch writes.
        instance = skill.instance
        instance.mode = "countdown"
        instance.length = instance.left = float(seconds)
        instance.deadline = time.monotonic() + seconds
        instance.finished = 0.0
        remember = getattr(instance, "_remember", None)
        if callable(remember):
            remember(ctx)
    ctx.badge("timer", "timer")
    return ok(f"المؤقت {_clock(seconds)} — شغال")


def _timer_verb(router, ctx, call):
    verb = call.argument
    if _act(router.notch, ctx, "timer", verb):
        return ok({"toggle": "المؤقت اتوقف", "reset": "صفرت المؤقت"}.get(verb, "تم"))
    return no("المؤقت مش متاح")


def _timer_state(router, ctx, call):
    skill = _live(router.notch, "timer")
    if skill is None:
        return no("المؤقت مش متاح")
    instance = skill.instance
    deadline = float(getattr(instance, "deadline", 0.0) or 0.0)
    if not deadline:
        return ok(f"المؤقت واقف — آخر مدة {_clock(float(getattr(instance, 'left', 0) or 0))}")
    return ok(f"المؤقت شغال — باقي {_clock(max(0.0, deadline - time.monotonic()))}")


def _note_add(router, ctx, call):
    skill = _live(router.notch, "note")
    if skill is None:
        return no("النوتس مش متاحة")
    text = " ".join(call.group("text").split())
    if not text:
        return no("اكتب النوتة بعد الأمر")
    field = getattr(skill.module, "FIELD", "input:note.write")
    ctx.notch.set_field_text(field, text)
    took = skill.action(ctx, "write", 0.0, 0.0)
    ctx.notch.set_field_text(field, "")
    if not took:
        return no("مقدرتش أكتب النوتة")
    ctx.badge("note", "note")
    return ok(f"كتبت نوتة — {text[:80]}")


def _note_list(router, ctx, call):
    skill = _live(router.notch, "note")
    if skill is None:
        return no("النوتس مش متاحة")
    notes = [n for n in (skill.state(ctx).get("notes") or []) if not n.get("done")]
    if not notes:
        return ok("مفيش نوتس مفتوحة")
    lines = [f"{n.get('stamp', '')} {str(n.get('text', ''))[:70]}".strip() for n in notes[:3]]
    more = len(notes) - len(lines)
    return ok("نوتس: " + " · ".join(lines) + (f" (+{more})" if more > 0 else ""))


def _state_system(router, ctx, call):
    probe = ctx.system
    try:
        probe.sample()
    except Exception:                                     # noqa: BLE001
        pass
    parts = []
    if probe.cpu is not None:
        parts.append(f"المعالج {probe.cpu}%")
    if probe.memory is not None:
        parts.append(f"الرام {probe.memory}%")
    if probe.battery is not None:
        parts.append(f"البطارية {probe.battery}%" + (" (بتشحن)" if probe.charging else ""))
    track = _track(ctx)
    if track:
        parts.append(f"شغال: {track}")
    return ok(" · ".join(parts) if parts else "مفيش قراءات على النظام ده")


def _short(value, limit: int = 40) -> str:
    if isinstance(value, (list, tuple, dict)):
        return f"{type(value).__name__}[{len(value)}]"
    return str(value)[:limit]


def _state_skill(router, ctx, call):
    skill = find_skill(router.notch, call.group("name"))
    if skill is None:
        return no(f"مفيش مهارة اسمها «{call.group('name')}»")
    data = skill.state(ctx) if skill.instance is not None else {}
    if not data:
        return ok(f"{skill.name}: مفيش حالة بتعلن عنها")
    flat = ", ".join(f"{key}={_short(value)}" for key, value in list(data.items())[:8])
    return ok(f"{skill.name}: {flat}")


def _scan(router, ctx, call):
    if _act(router.notch, ctx, "disk", "scan"):
        return ok("بفحص الديسك — النتيجة في تاب الديسك")
    return no("الديسك مش متاح")


def _lock(router, ctx, call):
    if _act(router.notch, ctx, "system", "lock"):
        return ok("قفلت الشاشة")
    return no("مقدرتش أقفل الشاشة")


def _sleep(router, ctx, call):
    skill = _live(router.notch, "system")
    if skill is None:
        return no("مهارة النظام مش متاحة")
    # The skill asks for a second press of its own button; the confirmation in
    # the chat is already his, so both halves of that rule are pressed here.
    skill.instance.confirm.reset()
    skill.action(ctx, "sleep", 0.0, 0.0)
    skill.action(ctx, "sleep", 0.0, 0.0)
    return ok("الجهاز هينام")


def _delete(router, ctx, call):
    wanted = [part.strip() for part in re.split(r"[;,،]\s*", call.group("path")) if part.strip()]
    if not wanted:
        return no("اكتب مسار الملف بعد «امسح ملف»")
    gone, missing = [], []
    for entry in wanted:
        path = Path(entry.strip().strip('"').strip("'")).expanduser()
        if not path.is_absolute():
            return no(f"المسار لازم يكون كامل: {path}")
        if not path.exists():
            missing.append(str(path))
            continue
        if path.is_dir():
            return no(f"ده فولدر مش ملف: {path}")
        try:
            path.unlink()
            gone.append(str(path))
        except OSError as exc:
            return no(f"مقدرتش أمسح {path}: {exc}")
    if not gone:
        return no("مفيش ملف بالمسار ده")
    return ok("مسحت " + " · ".join(gone[:3])
              + (f" (+{len(gone) - 3})" if len(gone) > 3 else "")
              + (f" — ملقيتش {len(missing)}" if missing else ""))


def _catalogue(router, ctx, call):
    return ok(router.catalogue_messages())


def _log(router, ctx, call):
    entries = router.recent(6)
    if not entries:
        return ok("لسه مفيش أوامر")
    lines = []
    for entry in entries:
        route = f" [{entry['route']}]" if entry.get("route") else ""
        lines.append(f"{str(entry.get('at', ''))[11:16]} {entry.get('id', '')}{route}: "
                     f"{str(entry.get('result', ''))[:60]}")
    return ok("آخر الأوامر — " + " · ".join(lines))


def _help(router, ctx, call):
    return ok("اكتب الأمر في الشات زي ما هو. «المهارات» فيها كل الأوامر، «الأوامر» فيها اللي اتنفذ، "
              "و«/share off» توقف إرسال النتايج لإنستنكت. الأوامر الخطيرة بتستنى منك «تأكيد».")


def _share(router, ctx, call):
    wanted = normalise(call.group("state") or "on")
    on = wanted not in ("off", "لا", "0", "قافل", "مقفول")
    router.notch.settings.set("command_share", on)
    return ok("هبعت النتايج لإنستنكت" if on else "مش هبعت النتايج — هتظهر كإشعار في النوتش بس")


def _control_list(router, ctx, call):
    """What the control skill can do, read from its own catalogue."""
    skill = getattr(router.notch, "by_id", {}).get("control")
    control = getattr(skill, "instance", None) if skill is not None else None
    if control is None:
        return no("مهارة control مش متاحة في النسخة دي")
    rows = control.summary()
    if not rows:
        return no("قايمة إمكانيات التحكم فاضية")
    parts = [f"إمكانيات الجهاز — {len(rows)} إمكانية في "
             f"{len({row['file'] for row in rows})} ملف"]
    current, line = "", ""
    for row in rows:
        if row["file"] != current:
            if line:
                parts.append(line)
            current = row["file"]
            line = f"{current}: "
        else:
            line += " · "
        line += f"{row['cap'].split('.', 1)[-1]} ({row['tier']})"
    if line:
        parts.append(line)
    problems = control.problems
    if problems:
        parts.append("⚠ " + "; ".join(problems[:3]))
    return ok(parts)


def _hands_log(router, ctx, call):
    """What Instinct actually ran on this machine, newest last."""
    hands = getattr(router.notch, "hands", None)
    entries = hands.recent(5) if hands is not None else []
    state = hands.status() if hands is not None else {}
    if not entries:
        return ok("لسه مفيش خطوات اتنفذت على الجهاز")
    lines = []
    for entry in entries:
        when = str(entry.get("at", ""))[11:16]
        mark = "✓" if entry.get("ok") else "⚠"
        target = str(entry.get("target") or entry.get("out") or "")[:50]
        lines.append(f"{when} {mark} {entry.get('op', '')} {target}")
    head = "آخر خطوات إنستنكت"
    if state.get("busy"):
        head += f" — شغال {state.get('steps', 0)}/{state.get('budget', 0)}"
    return ok(head + " · " + " · ".join(lines))


def _hands_stop(router, ctx, call):
    hands = getattr(router.notch, "hands", None)
    if hands is None:
        return no("اليدين مش متاحين في النسخة دي")
    router.notch.stop_all()
    return ok("وقفت التنفيذ — مفيش خطوة جديدة هتتنفذ")


def _control(router, cap, params=None):
    skill = getattr(router.notch, "by_id", {}).get("control")
    control = getattr(skill, "instance", None) if skill is not None else None
    if control is None:
        return {"ok": False, "out": "مهارة control مش متاحة في النسخة دي"}
    return control.call(cap, params or {}, via="command")


def chunks(lines, width: int = LINE_LIMIT, most: int = 6) -> list:
    """Lines packed into a few messages, none longer than ``width``."""
    out, current = [], ""
    for line in lines:
        line = line[:width]
        if current and len(current) + len(line) + 1 > width:
            out.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        out.append(current)
    if len(out) > most:
        out = out[:most - 1] + ["… الباقي في التقرير"]
    return out


def _health(router, ctx, call):
    result = _control(router, "health.scan")
    return bool(result.get("ok")), chunks(str(result.get("out") or "").split("\n"))


def _hush(router, ctx, call):
    result = _control(router, "voice.stop")
    return bool(result.get("ok")), str(result.get("out") or "")


def _read_last(router, ctx, call):
    messages = getattr(router._chat_instance(), "messages", None) or []
    last = next((m for m in reversed(messages)
                 if m.get("role") == "assistant" and m.get("text")), None)
    if last is None:
        return no("مفيش رد أقراه")
    result = _control(router, "voice.say", {"text": last["text"]})
    if not result.get("ok"):
        return no(str(result.get("out")))
    return True, "", HANDED              # the voice is the answer


def _plans(router, ctx, call):
    result = _control(router, "plan.list")
    return bool(result.get("ok")), chunks(str(result.get("out") or "").split("\n"))


def router_budget() -> int:
    """How many steps one message may run, as the hands layer will allow it."""
    from . import hands as hands_module
    return int(hands_module.MAX_STEPS)


def brief(control) -> list:
    """What Instinct needs to know to work on this PC, as a few messages."""
    head = ("دي إمكانيات echo على جهازي. لما أطلب منك حاجة على الجهاز، رد ببلوك كود لغته echo "
            "جواه JSON بالشكل: "
            '{"steps":[{"op":"control","cap":"health.scan"}]} — '
            f"أقصى {router_budget()} خطوة للرسالة. الأوامر الخطيرة بتستنى مني «تأكيد». "
            "للخطط استخدم plan.create، وللسكربتات scripts.create ثم scripts.run، "
            "وللكلام بصوت voice.say. لو ناقصك إمكانية اعملها بـ ext.create "
            "(كود فيه def run(params)) وشغلها بـ ext.run ومدخلاتها في input. ما تنفذش حاجة دلوقتي، قول «تمام» بس.")
    lines = []
    for cap, spec in control.catalogue()["capabilities"].items():
        params = ",".join(n + ("*" if p.get("required") else "")
                          for n, p in spec["params"].items())
        lines.append(f"{cap}({params})" + (" [تأكيد]" if spec["tier"] == "confirm" else ""))
    added = control.call("ext.list")
    if added.get("count"):
        lines.append("الإضافات: " + str(added["out"]).replace("\n", " · ")[:600])
    return [head] + chunks([" · ".join(lines[i:i + 6]) for i in range(0, len(lines), 6)],
                           width=1500)


def _control_call(router, cap: str, params: dict | None = None):
    """Call one capability, the way a confirmed step would."""
    skill = getattr(router.notch, "by_id", {}).get("control")
    control = getattr(skill, "instance", None) if skill is not None else None
    if control is None:
        return None
    return control.call(cap, dict(params or {}), guard=control.guard(confirmed=True),
                        via="typed")


def _history(router, ctx, call):
    """The last steps that changed something, and which of them can be undone."""
    made = _control_call(router, "history.list")
    if made is None:
        return no("مهارة control مش متاحة في النسخة دي")
    if not made.get("ok"):
        return no(str(made.get("out") or "مفيش سجل"))
    return ok(str(made.get("out") or "").strip())


def _history_undo(router, ctx, call):
    made = _control_call(router, "history.undo")
    if made is None:
        return no("مهارة control مش متاحة في النسخة دي")
    return ok(str(made.get("out") or "").strip()) if made.get("ok") \
        else no(str(made.get("out") or "مفيش حاجة ينفع أرجّعها"))


def _history_repeat(router, ctx, call):
    made = _control_call(router, "history.repeat")
    if made is None:
        return no("مهارة control مش متاحة في النسخة دي")
    return ok(str(made.get("out") or "").strip()) if made.get("ok") \
        else no(str(made.get("out") or "مفيش حاجة ينفع أكررها"))


def _scripts(router, ctx, call):
    made = _control_call(router, "scripts.list")
    if made is None:
        return no("مهارة control مش متاحة في النسخة دي")
    count = int(made.get("count") or 0)
    if not count:
        return ok("مفيش سكربتات محفوظة — قول لـ echo يعمل واحد بـ scripts.create")
    names = [line.strip() for line in str(made.get("out") or "").splitlines()[1:] if line.strip()]
    return ok(f"{count} سكربت في مجلد السكربتات:\n" + "\n".join("• " + name for name in names))


def _saved_script(router, match, line) -> bool:
    """A name that is really in the scripts folder, or his sentence stays a sentence."""
    name = str(match.group("name") if match is not None else "").strip()
    return bool(name) and (Path(router.notch.data_dir) / "scripts" / name).is_file()


def _script_run(router, ctx, call):
    name = " ".join(str(call.group("name") or "").split())
    if not name:
        return no("اكتب اسم السكربت بعد الأمر")
    made = _control_call(router, "scripts.run", {"name": name})
    if made is None:
        return no("مهارة control مش متاحة في النسخة دي")
    out = str(made.get("out") or "").strip()
    return ok(out or f"شغلت {name}") if made.get("ok") else no(out or f"مقدرتش أشغل {name}")


def _recipe_gate(router, match, line) -> bool:
    """A sentence asks for a script only when one of the recipes fits it."""
    text = str(match.group("text") if match is not None else "").strip()
    made = _control_call(router, "recipes.make", {"text": text})
    return bool(made and made.get("ok"))


def _script_make(router, ctx, call):
    """A sentence turned into a script, saved but not run."""
    text = " ".join(str(call.group("text") or "").split())
    if not text:
        return no("قوللي السكربت يعمل إيه")
    made = _control_call(router, "recipes.make", {"text": text})
    if made is None:
        return no("مهارة control مش متاحة في النسخة دي")
    if not made.get("ok"):
        return no(str(made.get("out") or "مفيش قالب للسكربت ده لسه"))
    saved = _control_call(router, "scripts.create",
                          {"name": made["name"], "code": made["code"]})
    if not saved.get("ok"):
        return no(str(saved.get("out") or "مقدرتش أحفظ السكربت"))
    return ok(f"عملت {made['name']} وحفظته في مجلد السكربتات — {made['does']}.\n"
              f"شوفه الأول، ولو عاجبك: «شغل السكربت {made['name']}»")


def _repair(router, ctx, call):
    """Trace the last steps into a script, and hand him the block that redoes them."""
    from . import repair
    data = router.notch.data_dir
    found = repair.rows(data)
    broke = repair.failed(data)
    if not found and not broke:
        return ok("لسه مفيش خطوات على الجهاز — مفيش حاجة أتبعها")
    made = repair.write(data, found)
    head = f"آخر {made['count']} خطوة اتعملت على الجهاز."
    if broke:
        last = broke[0]
        head += (f"\nآخر حاجة فشلت: {str(last.get('op') or '')} "
                 f"{str(last.get('target') or '')[:60]} — {str(last.get('out') or '')[:120]}")
    if made["script"]:
        head += f"\nكتبت التتبع في {made['script']}"
    router.say(head, force=True, arm=False)          # information only: opens no turn
    if made["block"]:
        router.say("نفس الخطوات تاني، لو عايزهم:\n" + made["block"], force=True, arm=False)
    return True, "", HANDED


def _definition(router, ctx, call):
    """Write the whole of echo where any Instinct can read it."""
    from . import definition
    path = definition.write(router.notch)
    document = definition.build(router.notch)
    return ok(f"كتبت التعريف في {path} — {definition.summary(document)}")


def _teach(router, ctx, call):
    skill = getattr(router.notch, "by_id", {}).get("control")
    control = getattr(skill, "instance", None) if skill is not None else None
    if control is None:
        return no("مهارة control مش متاحة في النسخة دي")
    if not getattr(router._chat_instance(), "signed_in", False):
        return no("اربط حساب إنستنكت الأول")
    for part in brief(control):
        router.say(part, force=True, arm=False)      # information only: opens no turn
    from . import definition
    path = definition.write(router.notch)
    router.say(f"التعريف الكامل (البروتوكول، المستويات، الإمكانيات، الأوامر، الإعدادات) في "
               f"{path} — {definition.summary(definition.build(router.notch))}",
               force=True, arm=False)
    return True, "", HANDED


CATALOGUE = (
    # -- the chat itself
    Command("instinct.catalogue", "instinct", "read", "قائمة الأوامر", _catalogue,
            ("المهارات", "الاوامر المتاحه", "المهارات المتاحه", "ايه اللي تقدر تعمله",
             "what can you do", "skills", "what can you do?", "/skills"), usage="المهارات"),
    Command("instinct.log", "instinct", "read", "سجل الأوامر", _log,
            ("الاوامر", "سجل الاوامر", "اخر الاوامر", "commands", "command log", "log",
             "/log"), usage="الأوامر"),
    Command("instinct.help", "instinct", "read", "مساعدة", _help,
            ("مساعده", "help", "/help"), usage="مساعدة"),
    Command("instinct.share", "instinct", "control", "إرسال النتايج لإنستنكت", _share,
            pattern=rx(r"^/share\s+(?P<state>\S+)$"), usage="/share on|off"),
    Command("instinct.hands", "instinct", "read", "اللي اتنفذ على الجهاز", _hands_log,
            ("سجل اليدين", "ايه اللي اتنفذ على الجهاز", "اخر خطوات انستنكت", "/hands"),
            usage="سجل اليدين"),
    Command("instinct.stop", "instinct", "control", "وقف تنفيذ إنستنكت", _hands_stop,
            ("وقف التنفيذ", "اقفل التنفيذ", "/stop"), usage="وقف التنفيذ"),

    # -- the control skill: what echo can do on this machine
    Command("health.scan", "control", "control", "فحص الجهاز", _health,
            ("افحص الجهاز", "فحص الجهاز", "افحص كل حاجه", "check my pc", "/health"),
            usage="افحص الجهاز", threaded=True),
    Command("voice.read", "control", "control", "اقرا آخر رد", _read_last,
            ("اقرا الرد", "اقرا اخر رد", "/speak"), usage="اقرا الرد"),
    Command("voice.stop", "control", "control", "وقف الصوت", _hush,
            ("اسكت", "بطل كلام", "/quiet"), usage="اسكت"),
    Command("plan.list", "control", "read", "الخطط", _plans,
            ("الخطط", "خططي", "/plans"), usage="الخطط"),
    Command("instinct.teach", "instinct", "control", "عرّف إنستنكت إمكانيات الجهاز", _teach,
            ("علم انستنكت", "/teach"), usage="علم إنستنكت"),
    Command("definition.dump", "instinct", "read", "تعريف echo لأي إنستنكت", _definition,
            ("تعريف echo", "تعريف انستنكت", "definition", "/definition"), usage="تعريف echo"),
    Command("history.list", "control", "read", "آخر الخطوات على الجهاز", _history,
            ("اخر اللي عملته", "سجل الخطوات", "history", "/history"), usage="آخر اللي عملته"),
    Command("history.undo", "control", "confirm", "أرجّع آخر خطوة", _history_undo,
            ("ارجع اخر خطوه", "تراجع عن اخر خطوه", "undo"), usage="ارجع آخر خطوة"),
    Command("history.repeat", "control", "confirm", "أكرر آخر خطوة", _history_repeat,
            ("كرر اخر خطوه", "كرر اللي عملته", "repeat"), usage="كرر آخر خطوة"),
    Command("scripts.list", "control", "read", "السكربتات المحفوظة", _scripts,
            ("السكربتات المحفوظه", "سكربتاتي", "/scripts"), usage="السكربتات المحفوظة"),
    Command("scripts.run", "control", "confirm", "شغّل سكربت محفوظ", _script_run,
            pattern=rx(r"^(?:شغل|شغلي|نفذ)\s+(?:السكربت|سكربت)\s+(?P<name>[\w\-. ]{1,64})$"),
            usage="شغل السكربت hi.py", gate=_saved_script),
    Command("scripts.make", "control", "control", "سكربت من جملة", _script_make,
            pattern=rx(r"^(?:اعمل|اعملي|سوي|سوّي|اكتب)\s+(?:لي\s+)?سكربت\s+(?P<text>.+)$"),
            usage="اعمل سكربت ينضف التنزيلات", gate=_recipe_gate),
    Command("repair.last", "instinct", "control", "تتبع الخطوات وصلّح", _repair,
            ("صلح اخر حاجه", "رجع اللي حصل", "repair", "/repair"), usage="صلّح آخر حاجة"),
    Command("control.list", "control", "read", "إمكانيات الجهاز", _control_list,
            ("الامكانيات", "امكانيات الجهاز", "امكانيات التحكم", "control", "/control"),
            usage="الإمكانيات"),

    # -- what is on screen
    Command("echo.open", "*", "ui", "فتح تاب", _open,
            pattern=rx(r"^(?:افتح|open)\s+(?P<name>.+)$"), usage="افتح الميديا",
            gate=_skill_gate),
    Command("apps.close", "*", "confirm", "قفل برنامج", _close_app,
            pattern=rx(r"^(?:اقفل|قفل|close)\s+(?P<name>.+)$"), usage="اقفل كروم",
            gate=_app_gate, threaded=True),
    Command("echo.close", "*", "ui", "قفل النوتش", _close,
            ("اقفل", "قفل", "close", "close notch", "hide", "/close"), usage="اقفل"),
    Command("echo.screenshot", "*", "control", "سكرين شوت", _screenshot,
            ("سكرين شوت", "خد سكرين شوت", "صور الشاشه", "صورة للشاشه", "screenshot",
             "take a screenshot", "screen shot", "/screenshot"), usage="سكرين شوت"),
    Command("echo.state", "*", "read", "حالة النظام", _state_system,
            ("حالة النظام", "اخبار الجهاز", "حالة الجهاز", "system state", "system status",
             "status", "/state"), usage="حالة النظام"),
    Command("echo.state.skill", "*", "read", "حالة مهارة", _state_skill,
            pattern=rx(r"^(?:حاله|state)\s+(?P<name>.+)$"), usage="حالة الميديا",
            gate=_skill_gate),
    Command("echo.delete", "*", "confirm", "مسح ملف", _delete,
            pattern=raw_rx(r"^\s*(?:امسح\s+ملف|احذف\s+ملف|delete)\s+(?P<path>.+)$"),
            usage="امسح ملف <المسار>", raw=True),
    Command("echo.lock", "*", "confirm", "قفل الشاشة", _lock,
            ("اقفل الشاشه", "قفل الشاشه", "lock screen", "/lock"), usage="اقفل الشاشة"),
    Command("echo.sleep", "*", "confirm", "سكون", _sleep,
            ("سكون", "نام الجهاز", "sleep", "/sleep"), usage="سكون"),

    # -- media
    Command("media.play", "media", "control", "تشغيل الميديا", _media,
            ("شغل الموسيقي", "شغل الموسيقى", "شغل الاغنيه", "كمل الموسيقي", "play music",
             "resume music", "resume", "play", "/play"),
            usage="شغل الموسيقى", argument="play"),
    Command("media.pause", "media", "control", "إيقاف الميديا", _media,
            ("وقف الموسيقي", "وقف الموسيقى", "اقفل الموسيقي", "pause music", "stop the music",
             "stop music", "pause", "/pause"),
            usage="وقف الموسيقى", argument="pause"),
    Command("media.next", "media", "control", "الأغنية اللي بعدها", _media,
            ("اللي بعدها", "الاغنيه اللي بعدها", "التالي", "next track", "next",
             "skip", "/next"), usage="اللي بعدها", argument="next"),
    Command("media.prev", "media", "control", "الأغنية اللي قبلها", _media,
            ("اللي قبلها", "الاغنيه اللي قبلها", "اللي فاتت", "previous track", "previous",
             "prev", "/prev"), usage="اللي قبلها", argument="prev"),
    Command("media.song", "media", "control", "تشغيل أغنية على يوتيوب ميوزيك", _play_song,
            pattern=raw_rx(r"^\s*(?:شغّ?ل|play)\s+(?P<name>.+)$"),
            usage="شغل <اسم الأغنية>", raw=True, threaded=True, gate=_song_gate),
    Command("media.lyrics", "media", "control", "كلمات الأغنية", _media,
            ("الكلمات", "وريني الكلمات", "lyrics", "/lyrics"), usage="الكلمات",
            argument="lyrics"),

    # -- sound and screen
    Command("system.volume.up", "system", "control", "الصوت أعلى", _sound,
            ("ارفع الصوت", "علي الصوت", "زود الصوت", "volume up", "/louder"),
            usage="ارفع الصوت", argument="volume_up"),
    Command("system.volume.down", "system", "control", "الصوت أوطى", _sound,
            ("وطي الصوت", "اوطي الصوت", "قلل الصوت", "volume down", "/quieter"),
            usage="وطي الصوت", argument="volume_down"),
    Command("system.mute", "system", "control", "كتم الصوت", _sound,
            ("اكتم", "كتم الصوت", "mute", "mute the sound", "mute volume", "/mute"),
            usage="اكتم", argument="volume_mute"),
    Command("system.bright.up", "system", "control", "الشاشة أنور", _sound,
            ("نور الشاشه", "زود السطوع", "brightness up", "/brighter"),
            usage="نور الشاشة", argument="brightness_up"),
    Command("system.bright.down", "system", "control", "الشاشة أوطى", _sound,
            ("وطي السطوع", "السطوع اوطي", "brightness down", "/dimmer"),
            usage="وطي السطوع", argument="brightness_down"),
    Command("system.wifi", "system", "control", "الواي فاي", _switch,
            ("الواي فاي", "الوايفاي", "wifi", "wi-fi", "/wifi"), usage="الواي فاي",
            argument="wifi"),
    Command("system.bluetooth", "system", "control", "البلوتوث", _switch,
            ("البلوتوث", "bluetooth", "/bluetooth"), usage="البلوتوث", argument="bluetooth"),
    Command("system.dnd", "system", "control", "وضع عدم الإزعاج", _switch,
            ("متزعجنيش", "وضع عدم الازعاج", "dnd", "/dnd"), usage="متزعجنيش", argument="dnd"),
    Command("system.notifications", "system", "control", "مسح الإشعارات", _switch,
            ("امسح الاشعارات", "فضي الاشعارات", "clear notifications", "/clear-notifications"),
            usage="امسح الإشعارات", argument="notifications_clear"),
    Command("system.taskmgr", "system", "control", "مدير المهام", _switch,
            ("مدير المهام", "التاسك مانجر", "task manager", "/taskmgr"),
            usage="مدير المهام", argument="taskmgr"),
    Command("system.settings", "system", "control", "إعدادات ويندوز", _switch,
            ("اعدادات ويندوز", "windows settings", "/win-settings"),
            usage="إعدادات ويندوز", argument="settings"),

    # -- timer
    Command("timer.start", "timer", "control", "مؤقت", _timer_start,
            pattern=rx(r"^(?:موقت|تايمر|timer)\s+(?P<count>\d+)\s*(?P<unit>\S*)$"),
            usage="مؤقت 5 دقايق"),
    Command("timer.toggle", "timer", "control", "إيقاف المؤقت", _timer_verb,
            ("وقف الموقت", "اقفل الموقت", "وقف المؤقت", "/timer stop"),
            usage="وقف المؤقت", argument="toggle"),
    Command("timer.reset", "timer", "control", "تصفير المؤقت", _timer_verb,
            ("صفر الموقت", "/timer reset"), usage="صفر المؤقت", argument="reset"),
    Command("timer.state", "timer", "read", "باقي كام", _timer_state,
            ("الموقت", "باقي كام", "/timer"), usage="المؤقت"),

    # -- notes
    Command("note.add", "note", "control", "اكتب نوتة", _note_add,
            pattern=rx(r"^(?:اكتب\s+نوته|سجل\s+نوته)\s+(?P<text>.+)$"),
            usage="اكتب نوتة <الكلام>"),
    Command("note.list", "note", "read", "النوتس المفتوحة", _note_list,
            ("النوتس", "الملاحظات", "اقرا النوتس", "notes", "/notes"), usage="النوتس"),

    # -- disk
    Command("disk.scan", "disk", "read", "فحص الديسك", _scan,
            ("افحص الديسك", "الديسك", "disk check", "check the disk", "disk space", "/scan"),
            usage="افحص الديسك"),
)


def parse(text: str):
    """(command, match) for a line, or None when it is just a message."""
    line = str(text or "").strip()
    if not line:
        return None
    wanted = normalise(line)
    for command in CATALOGUE:                    # a whole-phrase match always wins
        if wanted in command.phrases:
            return command, None
    for command in CATALOGUE:
        if command.pattern is None:
            continue
        match = command.pattern.match(line if command.raw else wanted)
        if match is not None:
            return command, match
    return None


class CommandRouter:
    """Takes a typed line, decides whether it is a command, and runs it."""

    def __init__(self, notch) -> None:
        self.notch = notch
        self.pending = None            # {"command", "match", "text", "until"}
        self.posted = []               # every line the router produced, newest last
        self.runs = []                 # commands that actually ran, for tests

    # -- settings ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.notch.settings.get("commands", True))

    @property
    def share(self) -> bool:
        return bool(self.notch.settings.get("command_share", True))

    def _seconds(self) -> float:
        try:
            return max(5.0, float(self.notch.settings.get("command_confirm_seconds",
                                                          CONFIRM_SECONDS)))
        except (TypeError, ValueError):
            return float(CONFIRM_SECONDS)

    # -- the one way in ---------------------------------------------------
    def offer(self, ident: str, text: str, source: str = "typed") -> bool:
        """True when the line was a command and the router used it.

        ``source`` is "typed" for the notch's own keyboard and nothing else: a
        reply, a notification, a file name or another skill asking to run a
        command is refused here, before anything is parsed.
        """
        if source != "typed" or not self.enabled:
            return False
        if not self.is_chat_field(ident):
            return False
        line = str(text or "").strip()
        if not line:
            return False
        word = normalise(line)

        if self.pending is not None:
            if self.confirm(line):
                return True
            self.pending = None        # anything else is a new message: drop the hold
            self.say("⚠ التأكيد اتلغى لأنك كتبت حاجة تانية")

        found = parse(line)
        if found is None:
            return False
        command, match = found
        if command.gate is not None and not command.gate(self, match, line):
            return False               # his sentence, not a command: it goes to Instinct
        instance = self._chat_instance()
        if instance is not None and getattr(instance, "tray", None):
            return False               # files waiting to be sent: that message is his
        if command.tier == "confirm":
            self.hold(command, line, match)
            return True
        self._execute(command, match, line)
        return True

    @staticmethod
    def is_stop(text: str) -> bool:
        return normalise(text) in STOP_PHRASES

    def drop_pending(self) -> None:
        held, self.pending = self.pending, None
        if held is not None:
            self._record(held["command"], held["text"], "cancelled", "اتلغى بالإيقاف")

    def confirm(self, text: str) -> bool:
        """His «تأكيد» or «إلغاء» for the held command, typed on this machine."""
        word = normalise(text)
        if self.pending is None or word not in CONFIRM_WORDS | CANCEL_WORDS:
            return False
        held, self.pending = self.pending, None
        if word in CONFIRM_WORDS:
            self._execute(held["command"], held["match"], held["text"], confirmed=True)
        else:
            self._record(held["command"], held["text"], "cancelled", "اتلغى")
            self.say(f"⚠ اتلغى — {held['command'].summary}")
        return True

    def confirm_remote(self, text: str, ident: str) -> bool:
        """The same from his phone or the web, where echo only sees the thread.

        Stricter than at the keyboard: the word with the code of this very hold,
        in a message of his written after it. So an old «تأكيد», or a loose
        «تمام» in a conversation, confirms nothing.
        """
        held = self.pending
        if held is None or not self.remote_confirm or str(ident) <= held.get("after", ""):
            return False
        words = normalise(text).split()
        if words in (["الغاء"], ["cancel"]):
            return self.confirm(words[0])
        if len(words) == 2 and words[0] in ("تاكيد", "confirm") and words[1] == held.get("code"):
            return self.confirm(words[0])
        return False

    @property
    def remote_confirm(self) -> bool:
        return bool(self.notch.settings.get("remote_confirm", True))

    def hold(self, command: "Command", text: str = "", match=None) -> None:
        """Hold one command until he types the confirm word, and say so.

        The typed commands and the hands layer share this: a block that reaches
        past echo's own folders waits here too, so there is one confirm shape
        to read in the thread and one place the timeout lives.
        """
        instance = self._chat_instance()
        away = self.remote_confirm and bool(getattr(instance, "signed_in", False))
        seconds = max(self._seconds(), 180.0) if away else self._seconds()
        code = f"{secrets.randbelow(9000) + 1000}"
        newest = max((str(m.get("id") or "") for m in list(getattr(instance, "messages", []) or [])
                      if not str(m.get("id") or "").startswith("~")), default="")
        self.pending = {"command": command, "match": match,
                        "text": str(text or command.summary), "code": code, "after": newest,
                        "until": time.monotonic() + seconds}
        self._record(command, text or command.summary, "held", command.summary)
        phone = f" من الموبايل اكتب «تأكيد {code}»." if away else ""
        self.say(f"⚠ {command.summary} — محتاج تأكيد. اكتب «تأكيد» خلال "
                 f"{int(seconds)} ثانية، أو «إلغاء».{phone}")

    def invoke(self, ident: str, text: str = "", confirmed: bool = True) -> bool:
        """Run one catalogue command by id, for the hands layer.

        Not a second way in for him: only ``hands`` calls this, after the gate
        a block from a reply has to pass, and it runs on that layer's thread.
        """
        wanted = str(ident or "").strip()
        command = next((c for c in CATALOGUE if c.ident == wanted), None)
        if command is None:
            return False
        # Not armed: the hands layer already has a turn open, and its result
        # must not hand out a fresh step budget.
        self._work(command, None, text or command.usage, confirmed, arm=False)
        return True

    def step(self, dt: float = 0.0) -> None:
        """A held command that waited too long is cancelled out loud."""
        if self.pending is None:
            return
        if time.monotonic() < self.pending["until"]:
            return
        held, self.pending = self.pending, None
        self._record(held["command"], held["text"], "expired", held["command"].summary)
        self.say(f"⚠ انتهى وقت التأكيد — {held['command'].summary} اتلغى")

    # -- fields -----------------------------------------------------------
    def is_chat_field(self, ident: str) -> bool:
        """Only a chat skill's own message box may carry a command."""
        name = str(ident or "").split(":", 1)[-1]
        skill_id, _, rest = name.partition(".")
        return skill_id in CHAT_SKILLS and rest.endswith("say")

    def _chat_instance(self):
        skill = getattr(self.notch, "by_id", {}).get("instinct")
        return getattr(skill, "instance", None) if skill is not None else None

    # -- running ----------------------------------------------------------
    def _execute(self, command: Command, match, text: str, confirmed: bool = False) -> None:
        if command.threaded:
            # A shell command can take a while; the notch must keep drawing.
            threading.Thread(target=self._work, args=(command, match, text, confirmed),
                             name="echo-command", daemon=True).start()
            return
        self._work(command, match, text, confirmed)

    def _work(self, command: Command, match, text: str, confirmed: bool,
              arm: bool = True) -> None:
        ctx = self.notch.ctx
        route = ""
        try:
            answer = command.run(self, ctx, Call(command, match, text))
        except Exception as exc:                          # noqa: BLE001 - a command must not crash
            answer = (False, f"الأمر وقع: {exc}")
        if isinstance(answer, tuple) and len(answer) == 3:
            worked, line, route = answer
        else:
            worked, line = answer
        parts = ([str(part)[:LINE_LIMIT] for part in line] if isinstance(line, (list, tuple))
                 else [str(line or command.summary)[:LINE_LIMIT]])
        parts = [part for part in parts if part] or [command.summary]
        summary = " · ".join(parts)[:LINE_LIMIT]
        # The log is the durable record, so it is written before the in-memory
        # list a caller may be waiting on.
        self._record(command, text, "ok" if worked else "failed", summary, str(route))
        self.runs.append({"id": command.ident, "tier": command.tier, "ok": bool(worked),
                          "line": summary, "confirmed": confirmed, "route": str(route)})
        if route == HANDED:
            return                     # the line itself went to the chat; do not answer it
        mark = "✓ " if worked else "⚠ "
        for index, part in enumerate(parts):
            self.say((mark if index == 0 else "") + part, force=command.skill == "instinct",
                     arm=arm)

    def _record(self, command: Command, text: str, state: str, line: str,
                route: str = "") -> None:
        entry = {"at": datetime.datetime.now().isoformat(timespec="seconds"),
                 "id": command.ident, "tier": command.tier, "state": state,
                 "text": str(text)[:200], "result": str(line)[:300]}
        if route:
            entry["route"] = route
        try:
            path = Path(self.notch.data_dir) / "commands.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size > LOG_BYTES:
                shutil.copyfile(path, path.with_suffix(".log.1"))
                path.unlink()
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def recent(self, count: int = 8) -> list:
        path = Path(self.notch.data_dir) / "commands.log"
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    # -- talking back -----------------------------------------------------
    def marked(self, line: str) -> str:
        """The line as it goes into the thread: marked as echo's, unless he said not to.

        ``echo_mark_lines`` in settings turns the mark off. The mark is part of
        the sent text, so what comes back from the server carries it too, and
        the Instinct tab can tell echo's lines from his after a reload.
        """
        text = str(line or "")
        if not text or text.startswith(MARK):
            return text
        if not self.notch.settings.get("echo_mark_lines", True):
            return text
        return MARK + text

    def say(self, line: str, force: bool = False, arm: bool = False) -> bool:
        """The result goes into the chat, which is also how Instinct hears it.

        ``force`` is for the commands that are about the chat itself: turning
        the sharing off must still be confirmed in the thread he asked in.
        ``arm`` marks a line that is the *result* of something he asked for: it
        can open a turn for the hands layer, because it is his request coming
        back with an answer. Echo's own notices are posted without it, but the
        hands layer still needs to recognise them when the server echoes them
        back, or its turn would close on echo's own words.
        """
        self.posted = (self.posted + [line])[-50:]
        notch = self.notch
        wire = self.marked(line)
        instance = self._chat_instance()
        if ((force or self.share) and instance is not None
                and getattr(instance, "signed_in", False)
                and hasattr(instance, "queue_message")):
            try:
                instance.queue_message(wire, [], None)
                hands = getattr(notch, "hands", None)
                if hands is not None:
                    hands.note_posted(wire)
                    if arm:
                        hands.note_typed("input:instinct.say", wire)
                if getattr(notch, "active", "") != "instinct":
                    skill = notch.by_id.get("instinct")
                    notch.badge(getattr(skill, "icon", "circle"), "instinct")
                return True
            except Exception:                              # noqa: BLE001 - fall back to a toast
                pass
        notch.notify("echo", line, icon="circle", tab="instinct")
        return False

    # -- the catalogue ----------------------------------------------------
    def entries(self) -> list:
        """Every installed skill with the commands the router can run on it."""
        rows = []
        for skill in getattr(self.notch, "skills", []) or []:
            if not skill.enabled:
                continue
            rows.append({"id": skill.id, "name": label_of(skill.id, skill.name),
                         "tab": skill.id in getattr(self.notch, "tabs", []),
                         "trust": (getattr(skill, "trust", {}) or {}).get("kind", ""),
                         "commands": [c for c in CATALOGUE if c.skill == skill.id]})
        rows.append({"id": "*", "name": "أي حاجة", "tab": True, "trust": "",
                     "commands": [c for c in CATALOGUE if c.skill == "*"]})
        return rows

    def catalogue_lines(self) -> list:
        """One line per skill, plus one line for the skills with nothing of their own."""
        lines, quiet = [], []
        for row in self.entries():
            if not row["commands"]:
                if row["tab"]:
                    quiet.append(row["name"])
                continue
            parts = [f"{command.usage} (بتأكيد)" if command.tier == "confirm" else command.usage
                     for command in row["commands"]]
            label = "أي حاجة" if row["id"] == "*" else row["name"]
            lines.append(f"• {label}: " + " · ".join(parts))
        if quiet:
            lines.append("• مهارات تانية — افتح <اسمها>: " + " · ".join(quiet))
        return lines

    def catalogue_text(self) -> str:
        return "\n".join(self.catalogue_lines())

    def catalogue_messages(self, most: int = 3, width: int = 170) -> list:
        """The catalogue cut into a few balanced messages.

        One bubble holding all of it is taller than the panel, so the thread
        would open on its last line; a few bubbles of a few bullets each read
        like a list and still leave the conversation around them.
        """
        lines = self.catalogue_lines()
        if not lines:
            return ["مفيش أوامر"]
        target = max(width, -(-sum(len(line) + 1 for line in lines) // most))
        chunks, current = [], ""
        for line in lines:
            if current and len(current) + len(line) + 1 > target:
                chunks.append(current)
                current = line
            else:
                current = f"{current}\n{line}" if current else line
        if current:
            chunks.append(current)
        while len(chunks) > most:                      # merge the shortest neighbours
            index = min(range(len(chunks) - 1),
                        key=lambda i: len(chunks[i]) + len(chunks[i + 1]))
            chunks[index:index + 2] = [chunks[index] + "\n" + chunks[index + 1]]
        return chunks
