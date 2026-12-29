"""Plans mock can make and run with no internet and no model.

A plan is data:

    {"goal": "افتح المفكرة واكتب أهلا", "source": "rules",
     "steps": [{"cap": "apps.launch", "params": {"target": "المفكره"},
                "expect": {"window": "notepad"}},
               {"cap": "keyboard.type", "params": {"text": "أهلا", "window": "notepad"},
                "expect": {}}]}

It comes from three places, tried in this order: a sentence that worked before
word for word, the grammar below, and a remembered plan with the same shape and
different values. A sentence that is only *similar* to a remembered one reuses
its plan too, but that one is shown to him and waits for «تأكيد». A clause the
grammar does not understand means no plan at all - never half of one.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from . import autonomy, desktop, vision
from .commands import CANCEL_WORDS, Command, normalise

MAX_STEPS = 6
SIMILAR = 0.75
NEVER_LEARN = ("files.delete", "files.write", "files.restore", "shell.run", "python.", "scripts.",
               "ext.", "system.power", "bridge.command", "history.", "provider.", "auto.",
               "mouse.click", "mouse.drag", "mouse.move", "mouse.nudge")
ALEF = "[اأإآ]"
WINDOW_NAMES = {"wt": "terminal", "ms-settings:": "settings", "msedge": "edge"}

SEPARATORS = re.compile(
    r"\s*(?:[،;\n]|(?<!\S)(?:ثم|و?بعدين|و?بعدها|و?بعد كده|and then|then)(?!\S))\s*", re.I)
VERBS = (r"(?:افتح|إفتح|اكتب|إكتب|دوس|اضغط|إضغط|اقفل|إقفل|ارفع|إرفع|علي|وطي|خد|استن[ىي]|انزل|"
         r"إنزل|اطلع|إطلع|ركز|اكتم|إكتم)")
JOINED = re.compile(rf"(?<=\S)\s+و\s*(?={VERBS}(?!\S))|(?<=\S)\s+and\s+(?=(?:open|type|press|click|close)\b)", re.I)
QUOTED = re.compile(r"«([^»]*)»|\"([^\"]*)\"|“([^”]*)”")

FIXED = (
    ((r"(?:ارفع|علي) الصوت", "volume up"), "system.volume", {"action": "up"}),
    ((r"وطي الصوت", "volume down"), "system.volume", {"action": "down"}),
    ((r"اكتم(?: الصوت)?", "mute"), "system.volume", {"action": "mute"}),
    ((r"نور الشاشه", "brightness up"), "system.brightness", {"action": "up"}),
    ((r"وطي السطوع", "brightness down"), "system.brightness", {"action": "down"}),
    ((r"(?:خد )?سكرين ?شوت", "(?:take a )?screenshot"), "screen.shot", {}),
    ((r"(?:اقفل|قفل) الشاشه", "lock (?:the )?screen"), "system.lock", {}),
    ((r"حاله (?:النظام|الجهاز)", "system status"), "system.status", {}),
    ((r"انزل(?: تحت)?", "scroll down"), "mouse.scroll", {"amount": -3}),
    ((r"اطلع(?: فوق)?", "scroll up"), "mouse.scroll", {"amount": 3}),
)
KEY_NAMES = {"انتر": "enter", "إنتر": "enter", "تاب": "tab", "اسكيب": "esc", "مسافه": "space"}

OPEN = re.compile(rf"^(?:{ALEF}فتح|open|launch)\s+(?:برنامج\s+)?(.+)$", re.I)
FOCUS = re.compile(r"^(?:ركز على|روح على|focus(?: on)?)\s+(.+)$", re.I)
CLOSE = re.compile(rf"^(?:{ALEF}قفل|{ALEF}غلق|close)\s+(?:برنامج\s+)?(.+)$", re.I)
TYPE = re.compile(rf"^(?:{ALEF}كتب|type)\s+(.+)$", re.I | re.S)
PRESS = re.compile(rf"^(?:دوس|{ALEF}ضغط|press)\s+(?:على\s+|علي\s+)?(?:زرار\s+|زر\s+|مفتاح\s+)?(.+)$", re.I)
CLICK = re.compile(rf"^(?:دوس|{ALEF}ضغط|click)\s+(?:على\s+|علي\s+|on\s+)?(?:زرار\s+|زر\s+|كلمة\s+)?(.+)$", re.I)
WAIT = re.compile(r"^(?:استن[ىي]|انتظر|wait for)\s+(?:لحد ما\s+)?(?:يظهر\s+)?(.+)$", re.I)


def step(cap: str, params: dict | None = None, expect: dict | None = None) -> dict:
    return {"cap": cap, "params": dict(params or {}), "expect": dict(expect or {})}


def clauses(goal: str) -> tuple:
    """(the clauses, the quoted texts taken out of them)."""
    quotes = []

    def keep(match):
        quotes.append(next(g for g in match.groups() if g is not None))
        return f"\x00{len(quotes) - 1}\x00"

    text = QUOTED.sub(keep, str(goal or "").strip())
    parts = []
    for piece in SEPARATORS.split(text):
        parts += JOINED.split(piece)
    return [p.strip(" .!؟?") for p in parts if p.strip(" .!؟?")], quotes


def _restore(value: str, quotes: list) -> str:
    return re.sub("\x00(\\d+)\x00", lambda m: quotes[int(m.group(1))], value).strip()


def parse(goal: str, known_apps: dict, known_keys) -> list | None:
    """Steps from the grammar, or None when any part of it is not understood."""
    parts, quotes = clauses(goal)
    if not parts or len(parts) > MAX_STEPS:
        return None
    steps, window = [], ""
    for part in parts:
        folded = normalise(part)
        fixed = next(((cap, params) for patterns, cap, params in FIXED
                      if any(re.fullmatch(p, folded) for p in patterns)), None)
        if fixed:
            steps.append(step(*fixed))
            continue
        made = None
        for pattern, kind in ((OPEN, "open"), (FOCUS, "focus"), (CLOSE, "close"), (TYPE, "type"),
                              (PRESS, "press"), (CLICK, "click"), (WAIT, "wait")):
            match = pattern.match(part)
            if not match:
                continue
            value = _restore(match.group(1), quotes)
            name = normalise(value)
            if kind in ("open", "focus", "close"):
                if name not in known_apps:
                    break
                exe = known_apps[name]
                seen = WINDOW_NAMES.get(exe, exe)
                if kind == "open":
                    made = step("apps.launch", {"target": name}, {"window": seen})
                    window = seen
                elif kind == "focus":
                    made = step("apps.focus", {"target": seen}, {"window": seen})
                    window = seen
                else:
                    made = step("apps.close", {"target": seen})
            elif kind == "type":
                made = step("keyboard.type", {"text": value, **({"window": window} if window else {})})
            elif kind == "press":
                keys = [KEY_NAMES.get(k.strip(), k.strip().lower()) for k in value.split("+")]
                if not all(k in known_keys for k in keys):
                    continue                           # not a key: it is something to click
                made = step("keyboard.press", {"keys": "+".join(keys),
                                               **({"window": window} if window else {})})
            elif kind == "click":
                made = step("screen.click_text", {"text": value, **({"window": window} if window else {})})
            else:
                made = step("screen.wait_text", {"text": value, **({"window": window} if window else {})})
            break
        if made is None:
            return None
        steps.append(made)
    return steps


class Memory:
    """Plans that worked, in data/mock/plans.json."""

    def __init__(self, folder) -> None:
        self.path = Path(folder) / "plans.json"

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            pass

    def learn(self, goal: str, steps: list) -> bool:
        key = normalise(goal)
        if not key or not steps or any(str(s["cap"]).startswith(NEVER_LEARN) for s in steps):
            return False
        data = self.load()
        data[key] = {"goal": goal, "steps": steps, "uses": data.get(key, {}).get("uses", 0) + 1,
                     "at": time.time()}
        if len(data) > 300:
            for old in sorted(data, key=lambda k: data[k].get("at", 0))[:len(data) - 300]:
                del data[old]
        self.save(data)
        return True

    def forget(self, goal: str) -> None:
        data = self.load()
        if data.pop(normalise(goal), None) is not None:
            self.save(data)

    def exact(self, goal: str) -> list | None:
        entry = self.load().get(normalise(goal))
        return json.loads(json.dumps(entry["steps"])) if entry else None

    def shaped(self, goal: str) -> list | None:
        """A remembered plan with the same sentence shape and other values."""
        wanted = normalise(goal)
        for key, entry in self.load().items():
            values = []
            for s in entry["steps"]:
                for name in ("text", "target"):
                    raw = s["params"].get(name)
                    if isinstance(raw, str) and normalise(raw) and normalise(raw) in key:
                        values.append(normalise(raw))
            if not values:
                continue
            pattern = re.escape(key)
            for index, value in enumerate(dict.fromkeys(values)):
                pattern = pattern.replace(re.escape(value), f"(?P<v{index}>.+?)", 1)
            match = re.fullmatch(pattern, wanted)
            if not match or any(SEPARATORS.search(v) for v in match.groupdict().values()):
                continue
            table = {value: match.group(f"v{i}") for i, value in enumerate(dict.fromkeys(values))}
            steps = json.loads(json.dumps(entry["steps"]))
            for s in steps:
                for name in ("text", "target"):
                    old = normalise(s["params"].get(name, ""))
                    if old in table:
                        s["params"][name] = table[old]
            return steps
        return None

    def similar(self, goal: str) -> tuple:
        words = set(normalise(goal).split())
        best, score = None, 0.0
        for key, entry in self.load().items():
            other = set(key.split())
            overlap = len(words & other) / len(words | other) if words | other else 0.0
            if overlap > score:
                best, score = entry, overlap
        if best is None or score < SIMILAR or len(words) < 4:
            return None, ""
        return json.loads(json.dumps(best["steps"])), best["goal"]


class Planner:
    """Making, showing, running and remembering plans for one notch."""

    def __init__(self, notch) -> None:
        self.notch = notch
        self.memory = Memory(Path(notch.data_dir) / "mock")
        self.stop_event = threading.Event()
        self.last = None                  # the last run's record
        self._thread = None
        self._lock = threading.Lock()

    def control(self):
        skill = getattr(self.notch, "by_id", {}).get("control")
        return getattr(skill, "instance", None) if skill is not None else None

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -- making -------------------------------------------------------------
    def plan(self, goal: str) -> dict | None:
        control = self.control()
        goal = " ".join(str(goal or "").split())[:400]
        if control is None or not goal or normalise(goal) in CANCEL_WORDS:
            return None
        found = self.memory.exact(goal)
        if found:
            return {"goal": goal, "source": "memory", "steps": found}
        modules = control.dispatcher.modules
        apps = {normalise(k): v for k, v in getattr(modules.get("apps"), "KNOWN", {}).items()}
        found = parse(goal, apps, getattr(modules.get("keyboard"), "VK", {}))
        if found:
            return {"goal": goal, "source": "rules", "steps": found}
        found = self.memory.shaped(goal)
        if found:
            return {"goal": goal, "source": "shape", "steps": found}
        found, like = self.memory.similar(goal)
        if found:
            return {"goal": goal, "source": "similar", "like": like, "steps": found,
                    "ask_first": True}
        return None

    def preview(self, plan: dict) -> str:
        """The dry run: every step in Arabic, nothing touched."""
        control = self.control()
        lines = [f"الخطة لـ «{plan['goal']}»:"]
        for number, item in enumerate(plan["steps"], 1):
            spec = control.dispatcher.spec(item["cap"])
            details = " · ".join(f"{v}" for v in item["params"].values())      # never cut
            ask = " (محتاج تأكيد)" if control.tier(item["cap"], item["params"]) == "confirm" else ""
            lines.append(f"{number}. {spec.get('does', item['cap'])}"
                         + (f": {details}" if details else "") + ask)
        if plan.get("like"):
            lines.insert(1, f"(دي خطة «{plan['like']}» — مش متأكد إنك تقصد نفس الحاجة)")
        return "\n".join(lines)

    # -- running --------------------------------------------------------------
    def start(self, plan: dict, say, driver: str = "mock", start: int = 0,
              confirmed: bool = False) -> bool:
        """Run on a thread of its own; False while another plan is running."""
        with self._lock:
            if self.busy:
                say("فيه خطة شغالة دلوقتي — استنى تخلص أو اكتب «وقف»")
                return False
            self._clear_stop()
            self._thread = threading.Thread(target=self.run,
                                            args=(plan, say, driver, start, confirmed),
                                            name="echo-plan", daemon=True)
            self._thread.start()
        return True

    def wait(self, seconds: float = 10.0) -> bool:
        if self._thread is not None:
            self._thread.join(seconds)
        return not self.busy

    def stop(self) -> None:
        self.stop_event.set()

    def _clear_stop(self) -> None:
        self.stop_event.clear()
        hands = getattr(self.notch, "hands", None)
        if hands is not None and not hands.busy:
            hands._stop.clear()                       # an old «وقف» is over

    def _stopped(self) -> bool:
        hands = getattr(self.notch, "hands", None)
        return self.stop_event.is_set() or bool(hands is not None and hands._stop.is_set())

    def run(self, plan: dict, say, driver: str = "mock", start: int = 0,
            confirmed: bool = False) -> dict:
        control = self.control()
        steps = plan["steps"][:MAX_STEPS]
        record = {"goal": plan["goal"], "source": plan.get("source"), "driver": driver,
                  "steps": [], "status": "done", "at": time.time()}
        self.last = record
        if control is None:
            record["status"] = "failed"
            say("مهارة control مش متاحة — مفيش خطوة اتنفذت")
            return record
        if plan.get("ask_first") and not confirmed and any(
                control.tier(s["cap"], s["params"]) != "read" for s in steps):
            return self._hold(plan, say, driver, 0, record)
        for index in range(start, len(steps)):
            item = steps[index]
            label = f"{index + 1}/{len(steps)} {control.dispatcher.spec(item['cap']).get('does', item['cap'])}"
            if self._stopped():
                record["status"] = "stopped"
                say(f"⛔ وقفت قبل الخطوة {label}")
                break
            params = self._aimed(item)
            tier = control.tier(item["cap"], params)
            allowed = tier == "confirm" and (confirmed or autonomy.allows(
                autonomy.mode_of(self.notch.settings), item["cap"], params, control.guard()))
            if tier == "confirm" and not allowed:
                return self._hold(plan, say, driver, index, record)
            began = time.monotonic()
            result, problem = self._attempt(control, item, params, allowed, driver)
            record["steps"].append({"cap": item["cap"], "params": params, "ok": not problem,
                                    "ms": int((time.monotonic() - began) * 1000),
                                    "out": str(result.get("out") or "")[:300], "why": problem})
            if problem:
                record["status"] = "stopped" if self._stopped() else "failed"
                hint = result.get("hint")
                say(f"⚠ {label} — {problem}" + (f"\n← {hint}" if hint else ""))
                if plan.get("source") != "rules":
                    self.memory.forget(plan["goal"])     # it stopped working: do not repeat it
                break
            say(f"✓ {label}" + (f" — {str(result.get('out'))[:200]}" if result.get("out") else ""))
        if record["status"] == "done":
            self.memory.learn(plan["goal"], steps)
        self._write(record)
        return record

    def _aimed(self, item: dict) -> dict:
        """Keys typed after a line in the notch go to the window behind it."""
        params = dict(item["params"])
        if item["cap"].startswith("keyboard.") and not params.get("window") \
                and desktop.current.available:
            front = desktop.current.foreground()
            if front is not None and front[1].lower() == desktop.HOST_EXE:
                target = vision.target_window()
                if target:
                    params["window"] = target[2]
        return params

    def _attempt(self, control, item, params, allowed, driver) -> tuple:
        """(result, "" or why it failed). Only what is safe to repeat is repeated."""
        repeatable = control.tier(item["cap"], params) == "read" or item["cap"] == "apps.focus"
        for attempt in range(2 if repeatable else 1):
            result = control.call(item["cap"], params, guard=control.guard(allowed), via=driver)
            problem = "" if result.get("ok") else str(result.get("out") or "فشلت")
            if not problem:
                problem = self._verify(item.get("expect") or {}, result)
            if not problem or self._stopped():
                break
        return result, problem

    def _verify(self, expect: dict, result: dict) -> str:
        wanted = expect.get("contains")
        if wanted and str(wanted) not in str(result.get("out") or ""):
            return f"النتيجة مفيهاش «{wanted}»"
        path = expect.get("exists")
        if path and not Path(str(path)).expanduser().exists():
            return f"{path} مش موجود"
        window = expect.get("window")
        if window and desktop.current.available:
            end = time.monotonic() + float(expect.get("timeout", 8))
            while not self._stopped():
                if desktop.matches_window(desktop.current.foreground(), window):
                    return ""
                if any(desktop.matches_window(w, window) for w in desktop.current.windows()):
                    desktop.current.focus(window)
                if time.monotonic() > end:
                    return f"نافذة {window} ما ظهرتش قدام"
                desktop.current.sleep(0.25)
        return ""

    def _hold(self, plan, say, driver, index, record) -> dict:
        record["status"] = "held"
        router = self.notch.commands
        if router.pending is not None:
            say("⚠ فيه حاجة مستنية تأكيدك الأول — اكتب «تأكيد» أو «إلغاء»")
            return record
        control = self.control()
        for item in plan["steps"][index:]:
            item["params"] = control.pin(item["cap"], item["params"])
        rest = dict(plan, steps=plan["steps"][index:MAX_STEPS])
        shown = self.preview(rest) + "".join(
            f"\n{control.full(s['cap'], s['params'])}" for s in rest["steps"]
            if s["cap"] in ("history.undo", "history.repeat", "files.delete"))
        if len(shown) > 3000:
            record["status"] = "failed"
            say("⚠ الخطة أطول من إني أعرضها كلها للتأكيد — قسمها")
            return record

        def approved(r, ctx, call):
            started = self.start(plan, say, driver, start=index, confirmed=True)
            return started, "بكمل الخطة" if started else "فيه خطة تانية شغالة"

        router.hold(Command("plan.confirm", "*", "confirm", shown, approved, threaded=True), shown)
        say(shown + "\nاكتب «تأكيد» عشان أكمل، أو «إلغاء»")
        self._write(record)
        return record

    def _write(self, record: dict) -> None:
        try:
            path = Path(self.notch.data_dir) / "mock" / "runs.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = path.read_text(encoding="utf-8").splitlines()[-199:] if path.is_file() else []
            path.write_text("\n".join(lines + [json.dumps(record, ensure_ascii=False, default=str)])
                            + "\n", encoding="utf-8")
        except OSError:
            pass
