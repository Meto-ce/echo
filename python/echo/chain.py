"""Who answers: Instinct, then echo's own model, then mock - out loud.

Every hop says whether it answered and, when it did not, why and after how long.
The last line of defence always answers, even if only to list what went wrong.
``data/chain.log`` keeps each question's hops; ``provider.status`` shows them.

A sentence echo can do by itself (a command, a plan it knows) never gets here:
mock takes it first, with no model call.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import hands as hands_module

ORDER = ("instinct", "echo", "mock")
NAMES = {"instinct": "إنستنكت", "echo": "echo", "mock": "mock", "none": "محدش"}
TIMEOUTS = {"instinct": 90.0, "echo": 45.0, "mock": 20.0}
COOLDOWN = 30.0           # after two failures in a row
RATE_COOLDOWN = 90.0      # after "too many requests"
FIELD = "input:instinct.say"


class Unavailable(RuntimeError):
    """This hop cannot be tried: not connected, not set up, switched off."""


@dataclass
class Outcome:
    reply: str = ""
    provider: str = "none"
    attempts: list = field(default_factory=list)

    def footer(self) -> str:
        """Said only when the first choice did not answer: never a silent switch."""
        missed = [a for a in self.attempts if not a["ok"]]
        if not missed:
            return ""
        why = " · ".join(f"{NAMES[a['provider']]}: {a['why']} ({a['ms'] / 1000:.1f}ث)" for a in missed)
        return f"(رد {NAMES[self.provider]} — {why})"


class Chain:
    def __init__(self, notch, providers: dict | None = None) -> None:
        self.notch = notch
        self.providers = providers or {"instinct": self._instinct, "echo": self._echo,
                                       "mock": self._mock}
        self.failures = {}
        self.down_until = {}
        self.history = []
        self.watching = None
        self._asks = set()              # one stop flag per question in flight
        self._hop = threading.local()   # and one per hop, set when it is given up on
        self._threads = []

    # -- settings -------------------------------------------------------------
    @property
    def order(self) -> list:
        chosen = self.notch.settings.get("provider_chain", list(ORDER))
        found = [n for n in chosen if n in self.providers] if isinstance(chosen, list) else []
        found = list(dict.fromkeys(found))
        return found + ([] if "mock" in found else ["mock"])     # never a dead end

    def timeout(self, name: str) -> float:
        try:
            value = float(self.notch.settings.get(f"{name}_timeout", TIMEOUTS.get(name, 45.0)))
        except (TypeError, ValueError):
            value = TIMEOUTS.get(name, 45.0)
        return max(0.05, min(600.0, value))

    # -- asking ---------------------------------------------------------------
    def ask(self, text: str, say=None, skip=(), source: str = "typed") -> Outcome:
        """Blocking; call it from a worker. ``say`` gets the lines of any plan."""
        say = say or (lambda line: None)
        outcome = Outcome()
        stopped = threading.Event()
        self._asks.add(stopped)
        for name in self.order:
            if name in skip:
                continue
            if stopped.is_set():
                outcome.reply = "⛔ وقفت"
                break
            began = time.monotonic()
            why, reply = "", ""
            if self.down_until.get(name, 0) > time.monotonic():
                why = f"مستريح بعد فشل ({int(self.down_until[name] - time.monotonic())}ث)"
            else:
                try:
                    reply = self._bounded(name, text, say, stopped)
                    if not str(reply or "").strip():
                        why = "رد فاضي"
                except Unavailable as exc:
                    why = str(exc)
                except TimeoutError:
                    why = f"بطيء (أكتر من {self.timeout(name):.0f}ث)"
                    self._failed(name, why)
                except Exception as exc:                   # noqa: BLE001 - next hop
                    why = str(exc)[:120] or type(exc).__name__
                    self._failed(name, why)
            ms = int((time.monotonic() - began) * 1000)
            outcome.attempts.append({"provider": name, "ok": not why, "why": why, "ms": ms})
            if not why:
                self.failures[name] = 0
                outcome.reply, outcome.provider = reply, name
                break
        self._asks.discard(stopped)
        if not outcome.reply:
            tried = "\n".join(f"• {NAMES[a['provider']]}: {a['why']}" for a in outcome.attempts)
            outcome.reply = ("محدش قدر يرد دلوقتي:\n" + (tried or "• مفيش مزود متاح")
                             + "\nمن غير نت أقدر: «افتح المفكرة واكتب أهلا»، «ارفع الصوت»، «سكرين شوت»")
        self._log(text, outcome, source)
        return outcome

    def submit(self, text: str, done, say=None, skip=(), source: str = "typed") -> None:
        def work():
            done(self.ask(text, say=say, skip=skip, source=source))

        thread = threading.Thread(target=work, name="echo-chain", daemon=True)
        self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()

    def wait(self, seconds: float = 10.0) -> None:
        for thread in list(self._threads):
            thread.join(seconds)

    @property
    def active(self) -> bool:
        return bool(self._asks) or self.watching is not None

    def cancel(self) -> None:
        for stopped in list(self._asks):
            stopped.set()
        self.watching = None

    def _given_up(self) -> bool:
        token = getattr(self._hop, "token", None)
        return token is not None and token.is_set()

    def status(self) -> str:
        lines = ["الترتيب: " + " ← ".join(NAMES[n] for n in self.order)]
        for entry in self.history[-5:]:
            hops = " · ".join(f"{NAMES[a['provider']]} {'✓' if a['ok'] else '✗ ' + a['why']} "
                              f"{a['ms']}ms" for a in entry["attempts"])
            lines.append(f"{entry['text'][:40]} → {hops}")
        return "\n".join(lines)

    def _bounded(self, name: str, text: str, say, stopped) -> str:
        box = {}
        given_up = threading.Event()

        def work():
            self._hop.token = given_up
            try:
                box["reply"] = self.providers[name](text, say)
            except BaseException as exc:                   # noqa: BLE001 - re-raised below
                box["error"] = exc

        thread = threading.Thread(target=work, name=f"echo-hop-{name}", daemon=True)
        thread.start()
        end = time.monotonic() + self.timeout(name)
        while thread.is_alive() and time.monotonic() < end and not stopped.is_set():
            thread.join(0.05)
        if thread.is_alive() or stopped.is_set():
            given_up.set()                      # whatever it brings back does nothing
            if name == "instinct":
                self._abandon(text)
            if stopped.is_set():
                raise Unavailable("اتوقف")
            raise TimeoutError
        if "error" in box:
            raise box["error"]
        return str(box.get("reply") or "")

    def _failed(self, name: str, why: str) -> None:
        if name == "mock":
            return
        if "429" in why or "rate" in why.lower():
            self.down_until[name] = time.monotonic() + RATE_COOLDOWN
            return
        self.failures[name] = self.failures.get(name, 0) + 1
        if self.failures[name] >= 2:
            self.down_until[name] = time.monotonic() + COOLDOWN
            self.failures[name] = 0

    # -- the three hops -------------------------------------------------------
    def _chat(self, skill_id: str):
        skill = getattr(self.notch, "by_id", {}).get(skill_id)
        return getattr(skill, "instance", None) if skill is not None else None

    def _newest(self, instance) -> str:
        ids = [str(m.get("id") or "") for m in list(getattr(instance, "messages", []) or [])]
        return max((i for i in ids if not i.startswith("~")), default="")

    def _abandon(self, text: str = "") -> None:
        """Whatever Instinct sends late may not run: something else took over."""
        hands = getattr(self.notch, "hands", None)
        if hands is not None:
            hands.abandon(text)

    def _instinct(self, text: str, say) -> str:
        instance = self._chat("instinct")
        if instance is None or not getattr(instance, "signed_in", False):
            raise Unavailable("مش متصل")
        if getattr(instance, "state_word", "") in ("offline", "blocked"):
            raise Unavailable("مفيش اتصال بالسيرفر")
        mark = self._newest(instance)
        self.notch.hands.note_typed(FIELD, text)          # his words: a reply may carry work
        instance.queue_message(text, [], None)
        end = time.monotonic() + self.timeout("instinct")
        while time.monotonic() < end and not self._given_up():
            for message in list(instance.messages):
                if str(message.get("id") or "") > mark and message.get("role") == "assistant" \
                        and message.get("text"):
                    shown = hands_module.FENCE.sub("", hands_module.MARKED.sub("", message["text"]))
                    return shown.strip() or "إنستنكت بعت خطوات وبتتنفذ"
            if any(m.get("state") == "failed" and m.get("text") == text
                   for m in list(getattr(instance, "outbox", []))):
                self._abandon(text)
                raise RuntimeError("الرسالة ما اتبعتتش")
            time.sleep(0.05)
        self._abandon(text)
        raise TimeoutError

    def _echo(self, text: str, say) -> str:
        instance = self._chat("chat")
        if instance is None:
            raise Unavailable("سكيل الشات مقفول")
        if instance.provider(self.notch.ctx) == "mock":
            raise Unavailable("متظبط على المحلي بس")
        prompt = text
        hands = getattr(self.notch, "hands", None)
        control = hands.control() if hands is not None and hands.enabled else None
        if control is not None:
            names = " · ".join(f"{cap}({','.join(spec['params'])})"
                               for cap, spec in control.catalogue()["capabilities"].items())
            prompt = (f"{text}\n\n[لو الطلب محتاج تنفيذ على الجهاز، رد ببلوك ```echo فيه JSON "
                      '{"steps":[{"op":"control","cap":"...","args":{}}]} بحد أقصى 6 خطوات. '
                      f"غير كده رد كلام عادي. الإمكانيات: {names}]")
        reply = instance._request_reply(self.notch.ctx, prompt_text=prompt)   # noqa: SLF001
        found = hands_module.blocks(reply)
        if not found or control is None:
            return reply
        steps = []
        for block in found:
            cap, params = hands.capability(block)
            if not cap:
                raise RuntimeError("المزود بعت خطوة مش مفهومة")
            steps.append({"cap": cap, "params": params, "expect": {}})
        planner = self.notch.planner
        if self._given_up():
            return ""                           # too late: someone else answered, or «وقف»
        if not planner.start({"goal": text, "source": "echo", "steps": steps}, say, "echo"):
            return "فيه خطة شغالة دلوقتي"
        shown = hands_module.FENCE.sub("", hands_module.MARKED.sub("", reply)).strip()
        return shown or "تمام، بنفذ"

    def _mock(self, text: str, say) -> str:
        """The offline engine answers: what it understood runs, the rest is asked."""
        service = getattr(self.notch, "mock", None)
        if service is None:
            raise Unavailable("محرك الفهم المحلي مش متاح")
        thought = service.think(text, say=say)
        if self._given_up():
            raise Unavailable("اتوقف")
        if thought.handled and thought.text:
            return thought.text
        raise Unavailable("مش عارف الطلب ده من غير موديل")

    # -- a line typed to Instinct that gets no answer ------------------------
    def watch(self, text: str) -> None:
        instance = self._chat("instinct")
        if instance is None or not getattr(instance, "signed_in", False):
            return
        self.watching = {"text": text, "mark": self._newest(instance), "at": time.monotonic()}

    def step(self) -> None:
        """Called every frame; only compares, the fallback runs on a worker."""
        watch = self.watching
        if watch is None:
            return
        instance = self._chat("instinct")
        if instance is None:
            self.watching = None
            return
        if any(m.get("role") == "assistant" and str(m.get("id") or "") > watch["mark"]
               for m in list(instance.messages)):
            self.watching = None
            return
        why = ""
        if any(m.get("state") == "failed" and m.get("text") == watch["text"]
               for m in list(getattr(instance, "outbox", []))):
            why = "الرسالة ما اتبعتتش"
        elif not getattr(instance, "signed_in", False):
            why = "الجلسة خلصت"
        elif time.monotonic() - watch["at"] > self.timeout("instinct"):
            why = f"مردش خلال {self.timeout('instinct'):.0f}ث"
        if not why:
            return
        self.watching = None
        self._abandon(watch["text"])
        spent = int((time.monotonic() - watch["at"]) * 1000)

        def done(outcome):
            outcome.attempts.insert(0, {"provider": "instinct", "ok": False, "why": why, "ms": spent})
            self.deliver(watch["text"], outcome)

        self.submit(watch["text"], done, say=self.announce, skip=("instinct",))

    # -- showing an answer that did not come through a chat view ---------------
    def announce(self, line: str) -> None:
        chat = self._chat("chat")
        if chat is not None:
            chat._remember(self.notch.ctx, str(line), "system")   # noqa: SLF001
        self.notch.notify("echo", " ".join(str(line).split())[:160], icon="chat", tab="chat")

    def deliver(self, asked: str, outcome: Outcome) -> None:
        chat = self._chat("chat")
        if chat is not None:
            with chat._lock:                                       # noqa: SLF001
                chat.messages.append({"role": "user", "text": asked})
        self.announce("\n".join(filter(None, (outcome.reply, outcome.footer()))))

    def _log(self, text: str, outcome: Outcome, source: str) -> None:
        entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "text": str(text)[:200], "source": source,
                 "provider": outcome.provider, "attempts": outcome.attempts}
        self.history = (self.history + [entry])[-20:]
        try:
            path = Path(self.notch.data_dir) / "chain.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size > 200 * 1024:
                path.replace(path.with_suffix(".log.1"))
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
