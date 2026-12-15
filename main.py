"""
echo - a small agent that lives in a notch at the top of the screen.

    py main.py              run it
    py main.py --check      config, skills, providers, memory, no window
    py main.py --ui-check   render every part of the notch to data/shots/, no screen needed
    py main.py --demo       show echo learning a sentence instead of asking mock
    py main.py --think "…"  what echo reads out of one sentence
    py main.py --fetch-models   download the face model for the mimic eyes (once, you run it)
    py main.py --workshop   what echo is allowed to edit, the snapshots, the log
    py main.py --rollback   put skills/, themes/ and config/ back to the baseline
    py main.py --identity   what Windows grants this process: package identity, listener access, what it can see
    py main.py --update     ask GitHub for a newer echo, and install it if you say yes
    py main.py --update --check   only say what is installed and what is out there
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = (Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import config as config_module
from core import paths
from core.bus import ANSWER
from core.chatlog import ChatLog
from core.runtime import Runtime


def build() -> Runtime:
    return Runtime(ROOT, config_module.load())


def tell_where_data_went(rt) -> list[str]:
    """Put the one line paths.py recorded about the person's files in front of them.

    It goes into the notifications list as well as the console, because the windowed build
    has no console, and a silent move of someone's history is not acceptable.
    """
    lines = paths.notes()
    for line in lines:
        print(f"[echo] {line}")
        try:
            rt.notifications.post("echo", "مكان بيانات echo", line)
        except Exception:                       # a note about paths must never stop a start
            pass
    return lines


def check() -> int:
    rt = build()
    tell_where_data_went(rt)
    settings, bus, providers, skills, brain, memory = rt.settings, rt.bus, rt.providers, rt.skills, rt.brain, rt.memory
    lexicon, dictionary = rt.lexicon, rt.dictionary
    from senses.media import MediaController, MediaSensor
    from senses.system import SystemSense
    from ui.theme import Themes

    themes = Themes(ROOT)
    themes.load()
    log = ChatLog(ROOT)
    sense = SystemSense()
    media = MediaSensor(bus, 2000)
    controller = MediaController()

    print("echo")
    print("  providers :", providers.names(), "-> selected:", settings["ai"]["provider"])
    print("  skills    :", skills.names())
    print("  rules     :", len(brain.rules))
    print("  memory    :", memory.stats())
    print("  lexicon   :", lexicon.stats())
    print("  dictionary:", dictionary.stats())
    print("  speaker   :", memory.speaker())
    print("  themes    :", [f"{themes.label(i)} ({i})" for i in themes.ids()],
          "-> selected:", settings["ui"].get("theme"))
    print("  shape     :", settings["ui"].get("shape"))
    print("  chat log  :", len(log.messages), "messages at", log.path)
    print("  media     :", "سنسور شغال" if media.available else "محتاج winrt-Windows.Media.Control",
          "| تحكم:", "متاح" if controller.available else "مش متاح")
    caps = sense.capabilities()
    print("  system    :", ", ".join(f"{k}={'ok' if v else 'x'}" for k, v in caps.items()))
    for probe in ("open notepad", "note buy milk", "what time is it", "اقفل wifi", "شغل بلوتوث"):
        print(f"  '{probe}' ->", brain.match(probe))
    ok, text, error = providers.ask_sync("ping")
    print("  provider  :", ok, (text or error)[:60])
    return 0


def demo() -> int:
    rt = build()
    brain, memory, learner = rt.brain, rt.memory, rt.learner
    sentence = "اشرحلي الفرق بين list و tuple"

    print("1) first time, nobody knows it:")
    reply = brain.handle(sentence)
    if not reply:                       # went to the provider through the bus
        for _ in range(1200):
            remembered = learner.lookup(sentence)
            if remembered:
                reply = remembered[0]
                break
            time.sleep(0.05)
    print("   source:", brain.last_source, "| reply:", reply[:70])

    print("2) same sentence again:")
    print("   source:", (brain.handle(sentence) or "pending")[:0] or brain.last_source,
          "| reply:", (learner.lookup(sentence) or ("", 0))[0][:70])

    print("3) a near-identical sentence:")
    near = "اشرحلي الفرق بين list و tuple؟"
    remembered = learner.lookup(near)
    print("   matched:", bool(remembered), "| score:",
          f"{remembered[1]:.2f}" if remembered else "-")

    print("4) memory now:", memory.stats())
    print("   pairs file:", memory.pairs_path)
    return 0


def think(text: str) -> int:
    rt = build()
    inference = rt.inference
    reading = inference.read(text)
    print("sentence :", text)
    print("coverage :", f"{reading['coverage']:.2f}")
    print("state    :", reading["readable"] or "-")
    print("need     :", reading["need"] or "-", "| negative:", reading["negative"])
    made = inference.best_generated(text)
    print("generated:", f"{made[0]}  ({made[1]:.2f})" if made else "-")
    return 0


def grow(count: int = 4) -> int:
    rt = build()
    rt.settings.setdefault("learning", {})["batch"] = count
    report = rt.grow_once()
    print("report :", report)
    print("lexicon:", rt.lexicon.stats())
    return 0


def generate_all() -> int:
    rt = build()
    generator, dictionary = rt.generator, rt.dictionary
    print("built:", generator.generate_all())
    print("dictionary:", dictionary.stats())
    for need in ("comfort", "celebrate", "rest"):
        for line, score in generator.generate(need, 2):
            print(f"  {need:9s} {score:.2f}  {line}")
    return 0


def _make_app():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from senses.media import MediaController, MediaSensor
    from senses.system import SystemSense, SystemSensor
    from ui.island import Island
    from ui.theme import Themes

    from core import i18n
    from ui import localize

    rt = build()
    settings = rt.settings
    i18n.set_folder(ROOT / "lang")
    i18n.set_language(str((settings.get("ui") or {}).get("language", "ar")))
    localize.install()                                  # before any window exists
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("echo")
    app.setQuitOnLastWindowClosed(False)
    app.setLayoutDirection(Qt.LeftToRight)

    themes = Themes(ROOT)
    themes.load()
    log = ChatLog(ROOT)
    ui_cfg = settings.get("ui", {}) or {}
    media_sensor = MediaSensor(rt.bus, int((ui_cfg.get("media") or {}).get("poll_ms", 2000)))
    system_sensor = SystemSensor(rt.bus, int((ui_cfg.get("system") or {}).get("poll_ms", 2500)))
    island = Island(rt, themes, log, SystemSense(), MediaController(), media_sensor, system_sensor, ROOT)
    return app, island, rt, media_sensor, system_sensor, log


def ui_check() -> int:
    """Render every state of the notch to data/shots so it can be looked at."""
    import json
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app, island, rt, media_sensor, system_sensor, log = _make_app()
    island.close_on_blur = False
    settings = rt.settings

    shots = paths.user("data", ROOT) / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    for old in shots.glob("*.png"):
        old.unlink()

    def pump(ms: int = 500) -> None:
        end = time.time() + ms / 1000.0
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    def shot(widget, name: str) -> None:
        widget.grab().save(str(shots / name))

    if not log.messages:
        log.add("user", "عايز النوتش يبقى فيه ميديا و تحكم في النظام")
        log.add("echo", "تمام، عملتلك ٣ أقسام و زرار إعدادات بيفتح فقاعة كاملة.", source="skill")
        log.add("user", "والثيمات؟")
        log.add("echo", "أي ملف JSON في themes بيظهر في لستة الإعدادات على طول.", source="generated")

    sample_media = {
        "sessions": [
            {"id": "spotify.exe", "app": "Spotify", "title": "Red Right Hand",
             "artist": "Nick Cave", "playing": True, "position": 62.0, "duration": 224.0},
            {"id": "chrome.exe", "app": "Chrome", "title": "RDR2 ambience",
             "artist": "YouTube", "playing": False, "position": 0.0, "duration": 0.0},
        ],
        "current": "spotify.exe", "title": "Red Right Hand", "artist": "Nick Cave", "playing": True,
    }
    sample_system = {
        "wifi": {"available": True, "on": True, "detail": "WE_Home_5G"},
        "bluetooth": {"available": True, "on": False, "detail": "مقفول"},
        "brightness": 64, "volume": 0.55, "muted": False, "message": "",
    }

    island.show()
    pump(500)
    shot(island, "01_closed.png")
    island.eyes.set_mood("joy", 1.0, 5.0)
    pump(300)
    shot(island, "01b_closed_happy.png")
    island.peek("عايز أقولك حاجة حلوة", 4000)
    pump(500)
    shot(island, "01c_closed_peek.png")
    island.bridge.media.emit(sample_media)
    pump(900)
    island.peek_text = ""
    pump(500)
    shot(island, "02_closed_media.png")

    island.bridge.media.emit({**sample_media, "playing": False})
    pump(300)
    for view in ("clock", "stats", "date"):
        settings["ui"]["closed_view"] = view
        island.apply_settings()
        pump(700)
        shot(island, f"01d_closed_{view}.png")
    settings["ui"]["closed_view"] = "eyes"
    island.apply_settings()
    rt.notifications.post("WhatsApp", "أحمد", "إنت فين؟ الاجتماع بدأ من ربع ساعة")
    pump(900)
    shot(island, "01e_closed_notification.png")
    island.note = None
    island.note_queue.clear()
    island.bridge.media.emit({**sample_media, "playing": True})
    pump(1400)
    island.meter._publish([0.2, 0.5, 0.9, 0.6, 0.8, 0.4, 0.7, 0.3, 0.5, 0.6, 0.4, 0.8, 0.5, 0.3, 0.6, 0.9])
    pump(300)
    shot(island, "02b_closed_media_bars.png")

    island.set_section("chat")
    island.open_island()
    pump(900)
    shot(island, "03_chat.png")
    island.set_section("media")
    island.bridge.media.emit(sample_media)
    pump(800)
    shot(island, "04_media.png")
    island.set_section("system")
    island.bridge.system.emit(sample_system)
    pump(800)
    shot(island, "05_system.png")

    island.open_settings()
    pump(700)
    win = island.settings_window
    for index, name in ((0, "06_settings_look"), (1, "06b_settings_notch"), (3, "06c_settings_learn")):
        win.show_page(index)
        if index == 3:
            win.play_input.setText("انا مضغوط من الشغل ومش قادر انام")
        pump(400)
        shot(win, f"{name}.png")
    win.close_bubble()

    island.open_chat_bubble()
    pump(700)
    shot(island.chat_bubble, "07_chat_bubble.png")
    island.chat_bubble.close_bubble()

    island.show_search("بايثون", [
        {"title": "Welcome to Python.org", "url": "https://www.python.org/", "host": "python.org",
         "snippet": "The official home of the Python Programming Language."},
        {"title": "Python Tutorial", "url": "https://docs.python.org/3/tutorial/", "host": "docs.python.org",
         "snippet": "Python is an easy to learn, powerful programming language."},
    ])
    pump(900)
    shot(island.search_view, "07b_search.png")
    island.search_view.close_bubble()
    pump(500)
    island.open_island()
    island.set_section("notify")
    pump(700)
    shot(island, "05b_notifications.png")
    island.close_island()
    pump(300)
    island.open_settings()
    pump(800)
    island.settings_window.show_page(6)
    pump(500)
    shot(island.settings_window, "06d_settings_sensors.png")
    island.settings_window.close_bubble()
    pump(500)
    island.close_island()
    pump(500)
    working = json.loads(json.dumps(settings))
    settings["ui"]["shape"] = "floating"
    island.apply_settings()
    pump(600)
    shot(island, "08_floating_closed.png")
    island.open_island()
    pump(900)
    shot(island, "09_floating_open.png")
    island.close_island()
    pump(500)

    island.night_only = False
    island.sleep_after = 0.1
    island._last_touch = time.time() - 60
    pump(900)
    shot(island, "12_eyes_sleeping.png")
    island._last_touch = time.time()
    island.sleep_after = 9999

    for theme_id in ("ember", "sand", "terminal"):
        settings["ui"]["theme"] = theme_id
        island.apply_settings()
        island.open_island()
        pump(900)
        shot(island, f"13_theme_{theme_id}.png")
        island.close_island()
        pump(400)

    # the face: mimic a smile with a wink, then the welcome wave, then the confetti
    settings["ui"]["theme"] = working["ui"].get("theme", settings["ui"].get("theme"))
    island.apply_settings()
    island.eyes.sleep_after_leave = 0
    island.bridge.media.emit({**sample_media, "playing": False})
    pump(700)
    for _ in range(25):
        island.eyes.set_mimic({"blink_l": 1.0, "blink_r": 0.0, "smile": 0.9, "roll": 0.18, "yaw": 0.2})
        pump(40)
    shot(island, "14_eyes_mimic_wink_smile.png")
    island.eyes.set_mimic(None)
    pump(600)
    island.eyes.welcome()
    pump(700)
    shot(island, "15_eyes_welcome_wave.png")
    pump(1500)
    island.celebrate()
    pump(450)
    shot(island, "16_confetti.png")
    pump(2500)

    # the interface in English
    from core import i18n
    from ui import localize
    i18n.set_language("en")
    localize.apply(island)
    island.tabs.items = [(k, i, i18n.tr(l)) for k, i, l in island.tabs.items]
    island.open_island()
    pump(900)
    shot(island, "17_english_open.png")
    island.open_settings()
    pump(1000)
    shot(island.settings_window, "18_english_settings.png")
    island.settings_window.close_bubble()
    pump(500)
    island.close_island()
    i18n.set_language("ar")

    for path in sorted(shots.glob("*.png")):
        print(" ", path.name, path.stat().st_size, "bytes")
    print("shots in", shots)
    return 0



def workshop_status() -> int:
    from core.workshop import Workshop

    shop = Workshop(ROOT)
    shop.ensure_baseline()
    print("الورشة")
    print("  بيعدّل في : skills/, themes/, config/")
    print("  مقفول     : core/, ui/, senses/, providers/, mock/, models/, tests/, main.py")
    snaps = shop.list_snapshots()
    print(f"  snapshots : {len(snaps)}")
    for name in snaps[-6:]:
        print(f"    - {name}")
    history = shop.history(12)
    print(f"  آخر تعديلات: {len(history)}")
    for entry in history:
        print(f"    {entry['at']}  {entry['action']:<9} {entry.get('path') or entry.get('name', '')}"
              f"{'' if entry.get('ok', True) else '  (رجع لوحده)'}")
    return 0


def workshop_rollback() -> int:
    from core.workshop import Workshop

    shop = Workshop(ROOT)
    shop.ensure_baseline()
    result = shop.restore()
    print("رجعت للـ baseline" if result.get("ok") else result.get("error", "فشل"))
    return 0 if result.get("ok") else 1


def fetch_models() -> int:
    """Download the face-landmark model into models/ (HTTPS, certificate verified). Run by the user."""
    from senses import face

    ok, message = face.download_model(ROOT)
    print(("اتحمّل: " if ok else "فشل التحميل: ") + message)
    return 0 if ok else 1


def _size(count: int | None) -> str:
    return f"{int(count) / 1048576:.1f} MB" if count else "unknown size"


def _progress(written: int, total: int | None) -> None:
    if total:
        print(f"\r  download : {written * 100 // max(int(total), 1)}%", end="", flush=True)


def update(check_only: bool = False) -> int:
    """`py main.py --update` - ask GitHub, say what changed, install on a yes.

    `--update --check` stops after the answer and downloads nothing.
    """
    from core import updater

    state = updater.check(ROOT, config_module.load(), force=True)
    current = state.get("current") or updater.UNKNOWN
    print("echo", current)
    print("  repo     :", state.get("repo"))
    if not state.get("ok"):
        reason, detail = str(state.get("reason")), str(state.get("message") or "")
        print("  state    :", reason, f"- {detail}" if detail and detail != reason else "")
        return 0 if reason in ("no_release", "disabled") else 1
    print("  latest   :", state.get("latest"), f"({state.get('tag')}, {state.get('published')})")
    print("  state    :", "update available" if state.get("newer") else "already up to date")
    asset = state.get("asset") or {}
    if asset:
        print("  asset    :", asset.get("name"), f"({_size(asset.get('size'))})")
    if state.get("notes"):
        print("  changes  :")
        for line in str(state["notes"]).strip().splitlines()[:20]:
            print("   ", line)
    if check_only or not state.get("newer"):
        return 0
    if not asset:
        print("  nothing to install: this release has no setup*.exe.")
        return 1
    try:
        answer = input("download and install now? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer not in ("y", "yes"):
        print("left alone.")
        return 0
    result = updater.apply(state, ROOT, on_progress=_progress)
    print()
    print("  install  :", "ok" if result.get("ok") else f"failed ({result.get('reason')})",
          result.get("message") or "")
    return 0 if result.get("ok") else 1


def _update_on_start(rt) -> None:
    """One quiet look at GitHub at launch, off the UI thread, and only a note if there is news."""
    from core import i18n, updater

    try:
        state = updater.check(rt.root, rt.settings)
    except Exception:
        return
    if state.get("ok") and state.get("newer"):
        rt.notifications.post("echo", i18n.tr_text("تحديث جديد"),
                              i18n.tr_text(f"فيه إصدار جديد ({state.get('latest')}). "
                                           "اكتب «حدّث نفسك» وأنا أعملها."))


def identity() -> int:
    """`py main.py --identity` - what Windows really grants this process, and what the listener can see.

    Without package identity Windows hands the notification listener nothing, so this is
    the one command that tells the two cases apart: a package that did not register, and
    a package that registered but is being launched in a way that gives it no identity.
    """
    from senses.notifications import identity_report
    for line in identity_report():
        print(line)
    return 0


def main() -> int:
    if "--identity" in sys.argv:
        return identity()
    if "--update" in sys.argv:
        return update(check_only="--check" in sys.argv)
    if "--fetch-models" in sys.argv:
        return fetch_models()
    if "--think" in sys.argv:
        index = sys.argv.index("--think")
        return think(sys.argv[index + 1] if len(sys.argv) > index + 1 else "")
    if "--grow" in sys.argv:
        index = sys.argv.index("--grow")
        count = int(sys.argv[index + 1]) if len(sys.argv) > index + 1 and sys.argv[index + 1].isdigit() else 4
        return grow(count)
    if "--generate" in sys.argv:
        return generate_all()
    if "--check" in sys.argv:
        return check()
    if "--demo" in sys.argv:
        return demo()
    if "--ui-check" in sys.argv:
        return ui_check()
    if "--workshop" in sys.argv:
        return workshop_status()
    if "--rollback" in sys.argv:
        return workshop_rollback()

    try:
        import PySide6  # noqa: F401
    except Exception:
        print("PySide6 is missing:  py -m pip install -r requirements.txt")
        return 1

    from ui import hotkey
    from ui.tray import Tray

    app, island, rt, media_sensor, system_sensor, log = _make_app()
    tell_where_data_went(rt)
    settings = rt.settings
    island.quit_callback = app.quit
    island.show()
    media_sensor.start()
    system_sensor.start()
    rt.start_grower()
    app.aboutToQuit.connect(media_sensor.stop)
    app.aboutToQuit.connect(system_sensor.stop)
    app.aboutToQuit.connect(rt.stop)
    app.aboutToQuit.connect(island.shutdown)

    tray = None
    if settings["ui"].get("tray", True):
        tray = Tray(island, app)
        tray.show()
    keep = hotkey.install(app, settings["ui"].get("hotkey", ""), island.toggle)   # noqa: F841

    if (settings.get("updates") or {}).get("check_on_start"):
        threading.Thread(target=_update_on_start, args=(rt,), daemon=True, name="echo-update").start()

    print(f"echo running | theme={settings['ui'].get('theme')} | shape={settings['ui'].get('shape')} "
          f"| provider={settings['ai']['provider']} | hotkey={settings['ui'].get('hotkey')}")
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
