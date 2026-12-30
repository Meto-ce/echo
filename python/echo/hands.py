"""Instinct's hands on this machine: what a reply may run, and what it may not.

He asked for this after a night of zips. Every fix ended the same way - echo
sent a build, he installed it, it failed, he reported back - because the agent
doing the work could not see his PC. This module closes that loop: a reply from
Instinct in the notch tab may carry executable blocks

    ```echo
    {"steps": [{"op": "control", "cap": "logs.env"},
               {"op": "control", "cap": "songs.find", "name": "love me"}]}
    ```

echo runs them here, on its own thread, and puts each result back into the same
thread, so the next reply can act on what actually happened on his machine
instead of on a guess.

What a step may do is no longer written here. The capabilities live in the
``control`` skill, one file each, with ``capabilities.json`` as the contract;
this module is the dispatcher. It keeps the five rules, resolves a step to one
capability, asks the catalogue what tier that call needs, hands the skill a
guard, and writes the step down:

1. A block only runs in a reply to a message he typed. ``note_typed()`` is fed
   by the notch's own keyboard (and by a command result he asked for), a turn
   opens on that message and on nothing else, and it closes when he types
   again, when the step budget is spent, when he stops it, or after
   ``agent_hands_seconds``. Text from anyone else, a notification, a file name,
   another skill's output or a reply to a reply never opens a turn.
2. Anything that reaches past echo's own project and data folders - deleting,
   writing outside them, an arbitrary shell command, any Python - is held until
   he types «تأكيد», through the same hold the typed commands already use. The
   catalogue says which capabilities those are; the guard enforces the paths.
3. A turn has a step budget and every process has a timeout, so a mistake
   cannot run forever or wedge the notch.
4. Nothing runs on the drawing thread: ``poll()`` only looks for new messages.
5. Every step is one line in ``data/hands.log``, one line in ``data/control.log``
   and one line in the thread.

The op names from before the control skill existed (``env``, ``run``, ``py``,
``read``...) still work: each one maps to the capability that replaced it, so a
block he or Instinct already wrote keeps doing what it did.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from . import autonomy, guard as guard_module
from .commands import Command, fold
from .guard import Guard

decode = guard_module.decode          # re-exported: what a step's bytes decode with

# -- the shape of a turn ----------------------------------------------------
MAX_STEPS = 20                # steps one message may run, before it must ask again
MAX_BLOCKS = 8                # blocks read out of one message
MAX_BODY = 24 * 1024          # bytes of block body kept
TURN_SECONDS = 600.0          # how long a turn stays open
TYPED_SECONDS = 300.0         # how long a typed line waits to appear in the thread
OUT_LIMIT = 6000              # characters of one step's output that reach the thread
PROGRESS_AFTER = 1.2          # seconds before a slow step says it is still running
LOG_BYTES = 200 * 1024
LOG_NAME = "hands.log"
STATE_NAME = "hands.json"

# The op that names a capability outright, then the ones that predate it.
CONTROL = "control"
LEGACY = {
    "env": "logs.env",
    "run": "shell.run",
    "py": "python.run",
    "pip": "python.pip",
    "read": "files.read",
    "write": "files.write",
    "list": "files.list",
    "log": "logs.read",
    "shot": "screen.shot",
    "song": "songs.find",
    "skill": "bridge.command",
    "delete": "files.delete",
}
OPS = (CONTROL,) + tuple(LEGACY)

# What the thread says when a block is not allowed to run. Short on purpose: he
# reads these, and each one names the way forward.
UNARMED = "🔒 البلوك ده مش جاي ردًّا على رسالة كتبتها من النوتش — مفيش حاجة اتنفذت"
REPLY_TO_REPLY = "🔒 البلوك ده رد على رسالة تانية مش رسالتك — مفيش حاجة اتنفذت"
BUDGET = "⛔ خلصت خطوات الرسالة دي — اكتب «كمل» لو عايزني أكمل"
EXPIRED = "⌛ الرسالة دي بقالها وقت طويل — اكتب طلبك تاني"
STOPPED = "⛔ وقفت التنفيذ"
SHOWN_LIMIT = 3000            # past this he cannot read what one «تأكيد» would run
TOO_LONG_TO_CONFIRM = "⚠ الخطوات أطول من إني أعرضها كلها للتأكيد — ابعتها على دفعات أصغر"
BUSY_HOLD = "⚠ فيه حاجة مستنية تأكيدك الأول — اكتب «تأكيد» أو «إلغاء»"
NO_CONTROL = "مهارة control مش متاحة في النسخة دي — مفيش خطوة اتنفذت"

# A fenced block: ```echo ... ``` or ```echo:run ... ```. The fence may be more
# than three characters, and both ``` and ~~~ are accepted.
FENCE = re.compile(
    r"^[ \t]*(?P<fence>`{3,}|~{3,})[ \t]*echo(?:[ \t]*:[ \t]*(?P<op>[A-Za-z_]+))?[ \t]*\r?\n"
    r"(?P<body>.*?)^[ \t]*(?P=fence)[ \t]*$",
    re.DOTALL | re.MULTILINE)
# The same block without backticks, for a client that eats code fences.
MARKED = re.compile(r"\[\[echo(?::([A-Za-z_]+))?\]\](.*?)\[\[/echo\]\]",
                    re.DOTALL | re.IGNORECASE)

# A shell line that only reads: no metacharacters at all, a known verb, and no
# absolute path outside echo's own folders. Anything else is the confirm tier.
SHELL_META = re.compile(r"[&|<>;$`()%\r\n\t]")
READ_ONLY = frozenset({"dir", "ls", "cat", "type", "more", "where", "which", "findstr", "grep",
                       "rg", "head", "tail", "pwd", "wc", "stat", "tasklist", "systeminfo",
                       "ver", "whoami", "git", "pip"})
GIT_READ = frozenset({"status", "diff", "log", "show", "rev-parse", "branch", "remote", "tag"})
PIP_READ = frozenset({"show", "list", "freeze", "check", "--version", "-v"})
TEXT_SUFFIX = (".log", ".txt", ".json", ".jsonl", ".md", ".py", ".iss", ".bat", ".cmd", ".ini")


# -- reading the protocol ---------------------------------------------------
def _payload(body: str) -> list:
    """The steps inside one ```echo block."""
    raw = body.strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return [{"op": "?", "error": f"البلوك مش JSON صحيح: {exc}"}]
    if isinstance(data, dict):
        items = data.get("steps") if "steps" in data else [data]
    elif isinstance(data, list):
        items = data
    else:
        return [{"op": "?", "error": "البلوك لازم يكون خطوة أو قايمة خطوات"}]
    steps = []
    for item in (items if isinstance(items, list) else [])[:MAX_BLOCKS]:
        if isinstance(item, dict) and str(item.get("op") or "").strip():
            steps.append(dict(item))
        else:
            steps.append({"op": "?", "error": "خطوة من غير op"})
    if not steps:
        return [{"op": "?", "error": "البلوك فاضي"}]
    return steps


def blocks(text: str) -> list:
    """Every executable block in a message, in the order it was written."""
    text = str(text or "")
    spots = []
    for match in FENCE.finditer(text):
        spots.append((match.start(), match.group("op") or "", match.group("body")))
    for match in MARKED.finditer(text):
        spots.append((match.start(), match.group(1) or "", match.group(2)))
    found = []
    for _, op, body in sorted(spots)[:MAX_BLOCKS]:
        body = body[:MAX_BODY]
        op = op.strip().lower()
        if op:
            # ```echo:run  ->  the body is the command itself, no JSON needed
            found.append({"op": op, "arg": body.strip()})
        else:
            found.extend(_payload(body))
    return found[:MAX_BLOCKS]


def clip(text: str, limit: int = OUT_LIMIT) -> tuple:
    """(what the thread sees, whether anything was cut).

    The head and the tail both matter - a traceback starts at the top and its
    last line names the error - so both are kept and the middle goes.
    """
    text = str(text or "")
    if len(text) <= limit:
        return text, False
    head = limit * 2 // 3
    tail = max(0, limit - head - 40)
    cut = len(text) - head - tail
    return f"{text[:head]}\n… [{cut} characters cut] …\n{text[-tail:]}", True


def _looks_like_path(token: str) -> bool:
    """A real path, not a switch: ``/b`` is dir's switch, ``/etc/x`` is a file."""
    token = str(token or "")
    if re.match(r"^[A-Za-z]:[\\/]", token) or token.startswith("~"):
        return True
    return token.startswith("/") and not re.match(r"^/[A-Za-z]{1,3}$", token)


def describe(block: dict) -> str:
    """One short phrase for a step that predates the control skill."""
    op = str(block.get("op") or "")
    if op == "run":
        return str(block.get("cmd") or block.get("arg") or "")[:140]
    if op in ("read", "write", "list", "delete"):
        return str(block.get("path") or "")[:140]
    if op == "log":
        return str(block.get("name") or block.get("arg") or "")[:140]
    if op == "pip":
        return str(block.get("package") or block.get("arg") or "")[:140]
    if op == "song":
        return str(block.get("name") or block.get("arg") or "")[:140]
    if op == "skill":
        return str(block.get("command") or block.get("arg") or "")[:140]
    if op == "py":
        return "كود بايثون"
    if op == "shot":
        return "سكرين شوت"
    if op == "env":
        return "بيئة echo"
    return str(block.get("error") or "")[:140]


def _kept(block: dict, key: str, *sources: str):
    """The first value a block carries under one of these names, when it has one."""
    for name in sources:
        value = block.get(name)
        if value not in (None, ""):
            return {key: value}
    return {}


def _params(op: str, block: dict) -> dict:
    """A block from before the control skill, in the catalogue's own names."""
    if op == "env":
        return {}
    if op == "run":
        params = {"command": block.get("cmd") or block.get("arg") or ""}
        params.update(_kept(block, "cwd", "cwd"))
        params.update(_kept(block, "timeout", "timeout"))
        return params
    if op == "py":
        params = {"code": block.get("code") or block.get("arg") or ""}
        params.update(_kept(block, "timeout", "timeout"))
        return params
    if op == "pip":
        params = {"package": block.get("package") or block.get("arg") or ""}
        params.update(_kept(block, "timeout", "timeout"))
        return params
    if op == "read":
        params = {"path": block.get("path") or block.get("arg") or ""}
        params.update(_kept(block, "lines", "lines"))
        params.update(_kept(block, "offset", "offset"))
        return params
    if op == "write":
        text = block.get("text")
        params = {"path": block.get("path") or "",
                  "text": (block.get("arg") or "") if text is None else text}
        params.update(_kept(block, "append", "append"))
        return params
    if op == "list":
        params = {"path": block.get("path") or block.get("arg") or "."}
        params.update(_kept(block, "limit", "limit"))
        return params
    if op == "log":
        params = {}
        params.update(_kept(block, "name", "name", "arg"))
        params.update(_kept(block, "lines", "lines"))
        return params
    if op == "shot":
        return {}
    if op == "song":
        return {"name": block.get("name") or block.get("arg") or ""}
    if op == "skill":
        return {"ident": block.get("command") or block.get("ident") or block.get("arg") or ""}
    if op == "delete":
        return {"path": block.get("path") or block.get("arg") or ""}
    return {}


def _control_params(block: dict) -> dict:
    """A control step: its own keys are the capability's parameters."""
    params = {key: value for key, value in block.items()
              if key not in ("op", "cap", "args", "_confirmed")}
    if isinstance(block.get("args"), dict):
        params.update(block["args"])
    return params


class Hands:
    """The gate, the dispatcher and the log for blocks Instinct sends."""

    def __init__(self, notch) -> None:
        self.notch = notch
        self.last_id = ""            # newest message considered, so nothing runs twice
        self.turn = None             # {"anchor": id, "steps": int, "at": float}
        self.typed = []              # lines he typed (or asked for), not yet seen as a message
        self.abandoned = []          # lines whose turn echo gave up on: they arm nothing
        self.posted = []             # lines echo itself put in the thread
        self.seen = {"assistant": [], "user": []}
        self._busy = False
        self._pending_source = ""
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._load()

    # -- settings ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.notch.settings.get("agent_hands", True))

    @property
    def budget(self) -> int:
        try:
            wanted = int(self.notch.settings.get("agent_hands_steps", MAX_STEPS))
        except (TypeError, ValueError):
            wanted = MAX_STEPS
        return max(1, min(50, max(wanted, autonomy.BUDGET[self.mode])))

    @property
    def window(self) -> float:
        try:
            wanted = float(self.notch.settings.get("agent_hands_seconds", TURN_SECONDS))
        except (TypeError, ValueError):
            wanted = TURN_SECONDS
        return max(60.0, wanted, float(autonomy.WINDOW[self.mode]))

    @property
    def mode(self) -> str:
        return autonomy.mode_of(self.notch.settings)

    @property
    def busy(self) -> bool:
        return self._busy

    # -- what arms a turn -------------------------------------------------
    def note_typed(self, ident: str, text: str) -> bool:
        """A line he typed in the chat box, or a result he asked for.

        This is the only thing that arms a turn. Nothing else in the app calls
        it: not the server, not a notification, not another skill.
        """
        if not self.notch.commands.is_chat_field(ident):
            return False
        line = str(text or "").strip()
        if not line:
            return False
        with self._lock:
            self.typed = (self.typed + [{"text": fold(line), "at": time.time()}])[-10:]
        return True

    def note_posted(self, text: str) -> None:
        """A line echo itself put in the thread, so it is not taken for his."""
        line = fold(text)
        if not line:
            return
        with self._lock:
            self.posted = (self.posted + [line])[-20:]

    def abandon(self, text: str = "") -> None:
        """Close the turn without stopping anything: a late reply may not run.

        The line he typed is remembered, so when the thread echoes it back it
        does not quietly arm a new turn for the reply that already lost.
        """
        self.turn = None
        line = fold(text)
        with self._lock:
            self.typed = []
            if line:
                self.abandoned = (self.abandoned + [{"text": line, "at": time.time()}])[-10:]

    def status(self) -> dict:
        turn = self.turn or {}
        return {"busy": bool(self._busy), "enabled": self.enabled,
                "anchor": str(turn.get("anchor") or ""),
                "source": str(turn.get("source") or ""),
                "steps": int(turn.get("steps") or 0), "budget": self.budget,
                "last": self.last_id}

    # -- the one way in ---------------------------------------------------
    def poll(self) -> bool:
        """Look for a reply that carries work. Called from the drawing thread.

        It only compares ids and starts a thread, so a slow command can never
        hold a frame.
        """
        if not self.enabled or self._busy:
            return False
        instance = self._chat()
        if instance is None or not getattr(instance, "signed_in", False):
            return False
        try:
            messages = list(getattr(instance, "messages", []) or [])
        except Exception:                                     # noqa: BLE001 - never break a frame
            return False
        fresh = [m for m in messages if str(m.get("id") or "") > self.last_id]
        if not fresh:
            return False
        self._busy = True
        threading.Thread(target=self._work, args=(messages, fresh), name="echo-hands",
                         daemon=True).start()
        return True

    def stop(self) -> bool:
        """Stop the loop now: the running process is killed and the turn closes."""
        self._stop.set()
        self.turn = None
        router = self.notch.commands
        pending = getattr(router, "pending", None)
        command = pending.get("command") if isinstance(pending, dict) else None
        if getattr(command, "ident", "") == "hands.confirm":
            router.pending = None
        return True

    def recent(self, count: int = 5) -> list:
        path = Path(self.notch.data_dir) / LOG_NAME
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

    # -- the worker -------------------------------------------------------
    def _chat(self):
        skill = getattr(self.notch, "by_id", {}).get("instinct")
        if skill is None or not getattr(skill, "enabled", False):
            return None
        return getattr(skill, "instance", None)

    def _work(self, messages, fresh) -> None:
        """Consider the new messages in order, on this thread only."""
        try:
            seen = {"assistant": [], "user": []}
            for message in messages[-80:]:
                key = "assistant" if message.get("role") == "assistant" else "user"
                seen[key].append(fold(message.get("text"))[:80])
            self.seen = seen
            # A newer message of his closes every turn written before it: a
            # block that was on its way for the old one is dropped rather than
            # run under the new one. The typed lines are consumed once, here, so
            # the second pass knows which of them armed a turn.
            typed = set()
            for message in fresh:
                if str(message.get("role")) == "user" and self._typed_now(
                        str(message.get("text") or "")):
                    typed.add(str(message.get("id") or ""))
            cut = max(typed) if typed else ""
            for message in fresh:
                try:
                    self._consider(message, typed=str(message.get("id") or "") in typed,
                                   cut=cut)
                except Exception as exc:                      # noqa: BLE001 - one message only
                    self._log_raw(f"consider: {type(exc).__name__}: {exc}")
                self.last_id = str(message.get("id") or self.last_id)
        finally:
            self._busy = False
            self._save()

    def _consider(self, message: dict, typed: bool = False, cut: str = "") -> None:
        """One message: arm, continue, refuse or run. Nothing else happens here."""
        ident = str(message.get("id") or "")
        role = str(message.get("role") or "")
        text = str(message.get("text") or "")
        if role == "user":
            ours = self._ours(text)        # consumed either way: it is echo's line
            if typed:
                self.turn = {"anchor": ident, "steps": 0, "at": time.time(),
                             "source": "notch"}
                self._stop.clear()
                return
            if ours:
                return                     # echo's own line coming back: the turn stays open
            if self.notch.commands.is_stop(text) and self.notch.working:
                self.notch.stop_all()      # stopping is safe from anywhere
                return
            if self.notch.commands.confirm_remote(text, ident):
                return                     # his word from another device
            if self._abandoned_now(text):
                return                     # the echo of a line whose reply already lost
            # He wrote it from the app (or another device of his): that arms a
            # turn too, and the turn remembers it was not the notch keyboard, so
            # the tab and the log can say where the work came from.
            self.turn = {"anchor": ident, "steps": 0, "at": time.time(), "source": "app"}
            self._stop.clear()
            return
        if role != "assistant":
            return
        if cut and ident < cut:
            return                         # written before his newer message: that turn is closed
        found = blocks(text)
        if not found:
            return
        turn = self.turn
        if turn is None:
            self._reply(UNARMED)
            return
        if ident <= str(turn.get("anchor") or ""):
            return                         # written before his message: not a reply to it
        if self._quotes_echo(message):
            self._reply(REPLY_TO_REPLY)
            return
        if time.time() - float(turn.get("at") or 0.0) > self.window:
            self.turn = None
            self._reply(EXPIRED)
            return
        self._plan(found, ident)

    def _abandoned_now(self, text: str) -> bool:
        """True when this is the thread echoing a line echo already gave up on."""
        wanted = fold(text)
        if not wanted:
            return False
        now = time.time()
        with self._lock:
            for index, entry in enumerate(self.abandoned):
                if now - entry["at"] > TYPED_SECONDS:
                    continue
                if entry["text"] == wanted:
                    del self.abandoned[index]
                    return True
        return False

    def _typed_now(self, text: str) -> bool:
        wanted = fold(text)
        if not wanted:
            return False
        now = time.time()
        with self._lock:
            for index, entry in enumerate(self.typed):
                if now - entry["at"] > TYPED_SECONDS:
                    continue
                if entry["text"] == wanted:
                    del self.typed[index]
                    return True
        return False

    def _ours(self, text: str) -> bool:
        wanted = fold(text)
        with self._lock:
            for index, entry in enumerate(self.posted):
                if entry == wanted:
                    del self.posted[index]
                    return True
        return False

    def _quotes_echo(self, message: dict) -> bool:
        """True when the reply quotes something echo said: a reply to a reply."""
        quoted = fold(message.get("reply"))[:60]
        if not quoted:
            return False
        if any(seen.startswith(quoted) for seen in self.seen["user"] if seen):
            return False
        return any(seen.startswith(quoted) for seen in self.seen["assistant"] if seen)

    # -- the plan ---------------------------------------------------------
    def _plan(self, found: list, message_id: str, confirmed: bool = False) -> None:
        """Run what may run now; hold the rest the moment one step needs him.

        The steps' lines are collected and posted once, as one message, when the
        plan stops: a post is a network round trip and a message in his thread,
        and a six-step plan used to cost twelve of them. A step that takes longer
        than ``PROGRESS_AFTER`` still says so on its own, so a slow install is
        not silent.
        """
        done = []
        try:
            for index, block in enumerate(found):
                if self._stop.is_set():
                    self._flush(done)
                    self._reply(STOPPED)
                    self.turn = None
                    return
                if not self._room():
                    self._flush(done)
                    self._reply(BUDGET)
                    self.turn = None
                    return
                if str(block.get("op") or "") not in OPS:
                    self._flush(done)
                    self._reply(f"⚠ خطوة مش معروفة: {str(block.get('op') or '؟')[:40]} — "
                                f"المتاح: {' · '.join(OPS)}")
                    if self.mode != "ask":
                        continue             # one bad step does not end the job
                    self.turn = None
                    return
                if self.control() is None:
                    self._flush(done)
                    self._reply(NO_CONTROL)
                    self.turn = None
                    return
                if not self.capability(block)[0]:
                    self._flush(done)
                    self._reply('⚠ الخطوة دي مش بتسمّي إمكانية — اكتب '
                                '{"op": "control", "cap": "files.list"}')
                    self.turn = None
                    return
                allowed = confirmed
                if not allowed and self.tier(block) == "confirm":
                    cap, params = self.capability(block)
                    if not autonomy.allows(self.mode, cap, params, self.guard(block, confirmed=False)):
                        self._flush(done)
                        self._hold(found[index:], message_id)
                        return
                    allowed = True           # his level covers it; logged as confirmed
                line = self._step(block, message_id, allowed)
                if line:
                    done.append(line)
        finally:
            self._flush(done)

    def _flush(self, lines: list) -> None:
        """Post the steps that ran as one message, and empty the list."""
        if not lines:
            return
        text = "\n".join(lines)
        lines.clear()
        self._reply(text)

    def _progress(self, line: str) -> None:
        """A step that is taking its time says so, without waiting for the end."""
        self._reply(f"⏳ {line} — لسه شغالة")

    def _room(self) -> bool:
        turn = self.turn
        return turn is not None and int(turn.get("steps") or 0) < self.budget

    def _hold(self, found: list, message_id: str) -> None:
        """The rest of the plan waits for «تأكيد», through the router's own hold."""
        router = self.notch.commands
        if getattr(router, "pending", None) is not None:
            self._reply(BUSY_HOLD)
            return
        shown = []
        control = self.control()
        for number, block in enumerate(found, 1):
            cap, params = self.capability(block)
            if cap and control is not None:
                if control.pin(cap, params) != params:
                    block["ident"] = control.pin(cap, params)["ident"]
                    cap, params = self.capability(block)
                shown.append(f"{number}) " + control.full(cap, params, self.guard(block, confirmed=False)))
            else:
                shown.append(f"{number}) {block.get('op')} {self._describe(block)}")
        what = "\n".join(shown)
        if len(what) > SHOWN_LIMIT:
            self._reply(TOO_LONG_TO_CONFIRM)
            self.turn = None
            return
        command = Command("hands.confirm", "*", "confirm", what or "خطوات على الجهاز",
                          run=lambda r, ctx, call: self._confirmed(found, message_id),
                          threaded=True)
        self._pending_source = str((self.turn or {}).get("source") or "")
        router.hold(command, what or "خطوات على الجهاز")
        self._record({"op": "hold", "tier": "confirm", "target": what, "ok": True,
                      "message": message_id, "out": ""})

    def _confirmed(self, found: list, message_id: str) -> tuple:
        """Runs on the router's thread once he typed the confirm word."""
        if self.turn is None:              # the wait outlived the turn: his word reopens it
            self.turn = {"anchor": message_id, "steps": 0, "at": time.time(),
                         "source": getattr(self, "_pending_source", "")}
        self._plan(found, message_id, confirmed=True)
        return True, f"نفذت {len(found)} خطوة بعد تأكيدك"

    def _step(self, block: dict, message_id: str, confirmed: bool) -> str:
        turn = self.turn
        if turn is None:                     # stopped between two steps
            return ""
        turn["steps"] = int(turn.get("steps") or 0) + 1
        number = f"{turn['steps']}/{self.budget}"
        op = str(block.get("op") or "")
        cap, _ = self.capability(block)
        label = cap if op == CONTROL and cap else op
        # A timer says "still running" only when the step is slow: a fast step
        # costs no post at all, and its line goes out with the plan's summary.
        timer = threading.Timer(
            PROGRESS_AFTER, self._progress,
            args=(f"[{number}] {label} — {self._describe(block)}".rstrip(" —"),))
        timer.daemon = True
        timer.start()
        started = time.monotonic()
        block["_confirmed"] = bool(confirmed)
        try:
            result = self._run_op(block)
        except Exception as exc:                              # noqa: BLE001 - one step only
            result = {"ok": False, "out": f"{type(exc).__name__}: {exc}"}
        finally:
            timer.cancel()
        spent = time.monotonic() - started
        out, cut = clip(str(result.get("out") or ""))
        head = f"{'✓' if result.get('ok') else '⚠'} [{number}] {label}"
        if result.get("exit") is not None:
            head += f" exit={result['exit']}"
        head += f" {spent:.1f}s"
        if result.get("hint"):
            out = f"{out}\n← {result['hint']}"
        self._record({"op": op, "cap": cap, "tier": self.tier(block),
                      "target": self._describe(block),
                      "ok": bool(result.get("ok")), "exit": result.get("exit"),
                      "ms": int(spent * 1000), "out": str(result.get("out") or "")[:400],
                      "truncated": cut, "message": message_id, "confirmed": bool(confirmed)})
        return f"{head}\n{out}" if out else head

    # -- the dispatcher ---------------------------------------------------
    def control(self):
        """The control skill, which owns every capability now."""
        skill = getattr(self.notch, "by_id", {}).get("control")
        if skill is None or getattr(skill, "error", "") or not getattr(skill, "enabled", True):
            return None
        return getattr(skill, "instance", None)

    def capability(self, block: dict) -> tuple:
        """(the capability a block names, its parameters)."""
        op = str(block.get("op") or "")
        if op == CONTROL:
            return str(block.get("cap") or "").strip(), _control_params(block)
        cap = LEGACY.get(op)
        if cap is None:
            return "", {}
        return cap, _params(op, block)

    def guard(self, block: dict | None = None, confirmed: bool | None = None) -> Guard:
        """What this step may touch, and whether he has said yes to it."""
        block = block or {}
        if confirmed is None:
            confirmed = bool(block.get("_confirmed"))
        return Guard(self.notch.root, self.notch.data_dir, confirmed=confirmed,
                     stop=self._stop, read_only=self._benign, label="hands",
                     reach=self.mode != "ask")

    def tier(self, block: dict) -> str:
        """``control`` runs at once; ``confirm`` waits for him to type the word.

        The catalogue owns the answer; this only asks it, and falls back to the
        strict side when the skill or the capability is missing.
        """
        if str(block.get("op") or "") not in OPS:
            return "confirm"
        control = self.control()
        if control is None:
            return "confirm"
        cap, params = self.capability(block)
        try:
            return control.tier(cap, params, guard=self.guard(block, confirmed=True))
        except Exception:                                     # noqa: BLE001 - never guess lower
            return "confirm"

    def _describe(self, block: dict) -> str:
        """What the thread says this step is about to touch."""
        if str(block.get("op") or "") == CONTROL:
            control = self.control()
            cap, params = self.capability(block)
            if control is None:
                return cap
            return control.describe(cap, params)
        return describe(block)

    def _run_op(self, block: dict) -> dict:
        """One step, through the skill that owns the capability."""
        cap, params = self.capability(block)
        control = self.control()
        if control is None:
            return {"ok": False, "out": NO_CONTROL}
        return control.call(cap, params, guard=self.guard(block), via="hands")

    # -- what a shell line may be -----------------------------------------
    def _benign(self, line: str) -> bool:
        """A shell line that only reads: no metacharacters, a known verb, no outside path."""
        line = str(line or "").strip()
        if not line or SHELL_META.search(line):
            return False
        words = line.split()
        verb = words[0].lower()
        if verb.endswith(".exe"):
            verb = verb[:-4]
        if verb not in READ_ONLY:
            return False
        if verb == "git" and (len(words) < 2 or words[1].lower() not in GIT_READ):
            return False
        if verb == "git":
            rest = words[2:]
            if any(w.startswith(("--output", "--ext-diff")) for w in rest):
                return False
            if words[1].lower() in ("branch", "remote", "tag") and any(
                    w not in ("-v", "-vv", "-a", "-r", "--list", "--all") for w in rest):
                return False                  # "git branch -D x" is not reading
        if verb == "pip" and (len(words) < 2 or words[1].lower() not in PIP_READ):
            return False
        if verb in ("head", "tail") and any(w.startswith("-") and "f" in w for w in words[1:]):
            return False
        for word in words[1:]:
            token = word.strip('"').strip("'")
            if _looks_like_path(token) and not self.inside(token):
                return False
        return True

    def inside(self, path) -> bool:
        """Whether a path is inside echo's own project or its data folder."""
        return self.guard().inside(path)

    # -- talking back -----------------------------------------------------
    def _reply(self, line: str) -> None:
        """One line into the thread, so Instinct reads what actually happened."""
        text = str(line or "").strip()
        if not text:
            return
        try:
            self.notch.commands.say(text, arm=False)
        except Exception as exc:                              # noqa: BLE001 - never raise
            self._log_raw(f"reply: {type(exc).__name__}: {exc}")

    # -- the log ----------------------------------------------------------
    def _record(self, entry: dict) -> None:
        row = {"at": datetime.datetime.now().isoformat(timespec="seconds")}
        row.update({key: value for key, value in entry.items() if value is not None})
        source = str((self.turn or {}).get("source") or "")
        if source:
            row.setdefault("source", source)
        self._append(row)
        # The commands log is what he already reads with «الأوامر», so the step
        # is there too: one place for "what ran on this machine".
        try:
            self.notch.commands._record(                    # noqa: SLF001 - same package
                Command(f"hands.{entry.get('op', 'step')}", "*", "control", "خطوة على الجهاز",
                        lambda *a, **k: (True, "")),
                str(entry.get("target") or ""),
                "ok" if entry.get("ok") else "failed",
                f"{entry.get('op', '')} {str(entry.get('target') or '')[:80]}"
                + (f" · exit {entry.get('exit')}" if entry.get("exit") is not None else ""),
                str(entry.get("tier") or ""))
        except Exception:                                     # noqa: BLE001 - the log must not break a step
            pass

    def _append(self, row: dict) -> None:
        try:
            path = Path(self.notch.data_dir) / LOG_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size > LOG_BYTES:
                shutil.copyfile(path, path.with_suffix(".log.1"))
                path.unlink()
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _log_raw(self, message: str) -> None:
        self._append({"at": datetime.datetime.now().isoformat(timespec="seconds"),
                      "op": "note", "ok": False, "out": str(message)[:400]})

    # -- what survives a restart ------------------------------------------
    @property
    def _state_path(self) -> Path:
        return Path(self.notch.data_dir) / STATE_NAME

    def _load(self) -> None:
        try:
            stored = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            self.last_id = str(stored.get("last_id") or "")
        # A turn never survives a restart: the process that owned it is gone.

    def _save(self) -> None:
        """Write the state whole: a restart must never read a half-written file."""
        path = self._state_path
        temporary = path.with_name(path.name + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with temporary.open("w", encoding="utf-8") as handle:
                handle.write(json.dumps({"last_id": self.last_id}, ensure_ascii=False))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
