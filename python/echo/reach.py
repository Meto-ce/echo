"""echo reaching Instinct: one message at a time, on a leash.

He asked for echo to be able to talk to Instinct itself, not only the other way
round. The risk is obvious and it is the whole reason this is a separate
module: an agent that can start a conversation with another agent can flood it.
So a message from echo goes out only when all of these hold:

* the switch is on (``echo_reach``), and the chat with Instinct is signed in;
* fewer than ``echo_reach_per_hour`` messages in the last hour (six by default);
* at least ``echo_reach_gap`` seconds since the last one (ninety by default);
* the text is not empty and not longer than ``MAX_CHARS``.

Every attempt - sent or refused - is one line in ``data/reach.log`` with the
reason, so he can see exactly what echo tried to say and when it was stopped.
The message goes into the thread marked as echo's by the router itself
(``echo.commands.MARK``), the same mark every line echo writes carries, so he
can tell it apart from his own words at a glance - here and on his phone.

A message from echo never arms the hands layer: a reply to it is a reply to
something he did not type, and rule one of ``hands`` refuses that. echo can ask
Instinct for an answer; it cannot use Instinct to run something on the machine
behind his back.

Nothing calls ``ask()`` on its own unless he turns ``echo_reach_auto`` on: mock
then asks Instinct when it cannot answer and has no model to fall back on.
"""
from __future__ import annotations

import datetime
import json
import shutil
import time
from pathlib import Path

LIMIT = 6                 # messages in one hour
GAP = 90.0                # seconds between two of them
MAX_CHARS = 1200
WINDOW = 3600.0
LOG_NAME = "reach.log"
STATE_NAME = "reach.json"
LOG_BYTES = 200 * 1024


class Reach:
    """One message, with the switch, the rate limit and the log around it."""

    def __init__(self, notch) -> None:
        self.notch = notch
        self.sent = []
        self._load()

    # -- settings ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.notch.settings.get("echo_reach", True))

    @property
    def automatic(self) -> bool:
        return bool(self.notch.settings.get("echo_reach_auto", False))

    @property
    def limit(self) -> int:
        try:
            return max(1, min(60, int(self.notch.settings.get("echo_reach_per_hour", LIMIT))))
        except (TypeError, ValueError):
            return LIMIT

    @property
    def gap(self) -> float:
        try:
            return max(0.0, float(self.notch.settings.get("echo_reach_gap", GAP)))
        except (TypeError, ValueError):
            return GAP

    # -- the one way in ---------------------------------------------------
    def ask(self, text: str, reason: str = "") -> dict:
        """Post one message to Instinct, if the switch and the limits allow it."""
        line = " ".join(str(text or "").split())
        if not line:
            return self._refuse("فاضي", reason)
        if len(line) > MAX_CHARS:
            line = line[:MAX_CHARS]
        if not self.enabled:
            return self._refuse("المفتاح مقفول", reason)
        instance = self._chat()
        if instance is None or not getattr(instance, "signed_in", False):
            return self._refuse("إنستنكت مش متصل", reason)
        now = time.time()
        self.sent = [stamp for stamp in self.sent if now - float(stamp) < WINDOW]
        if len(self.sent) >= self.limit:
            return self._refuse(f"وصلت الحد ({self.limit} في الساعة)", reason)
        if self.sent and now - float(self.sent[-1]) < self.gap:
            wait = int(self.gap - (now - float(self.sent[-1])))
            return self._refuse(f"لسه بدري — استنى {wait} ثانية", reason)
        posted = self._post(line)
        if not posted:
            return self._refuse("الرسالة ما اتبعتتش", reason)
        self.sent.append(now)
        self._save()
        self._log({"ok": True, "reason": reason or "echo", "text": line,
                   "left": max(0, self.limit - len(self.sent))})
        return {"ok": True, "out": f"بعته لإنستنكت · فاضل {max(0, self.limit - len(self.sent))} "
                                   f"في الساعة", "left": max(0, self.limit - len(self.sent))}

    def status(self) -> dict:
        now = time.time()
        recent = [stamp for stamp in self.sent if now - float(stamp) < WINDOW]
        return {"enabled": self.enabled, "automatic": self.automatic, "limit": self.limit,
                "gap": self.gap, "sent_last_hour": len(recent),
                "left": max(0, self.limit - len(recent)),
                "next_in": max(0.0, self.gap - (now - float(self.sent[-1]))) if recent else 0.0}

    # -- internals --------------------------------------------------------
    def _chat(self):
        skill = getattr(self.notch, "by_id", {}).get("instinct")
        if skill is None or getattr(skill, "enabled", False) is False:
            return None
        return getattr(skill, "instance", None)

    def _post(self, line: str) -> bool:
        try:
            return bool(self.notch.commands.say(line, force=True))
        except Exception:                                     # noqa: BLE001 - never raise
            return False

    def _refuse(self, why: str, reason: str) -> dict:
        self._log({"ok": False, "reason": why, "asked": reason or "echo"})
        return {"ok": False, "out": f"مش هبعت لإنستنكت: {why}", "why": why}

    # -- what survives a restart ------------------------------------------
    @property
    def _state_path(self) -> Path:
        return Path(self.notch.data_dir) / STATE_NAME

    def _load(self) -> None:
        try:
            stored = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict) and isinstance(stored.get("sent"), list):
            self.sent = [float(stamp) for stamp in stored["sent"] if _number(stamp)]

    def _save(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(json.dumps({"sent": self.sent[-60:]}, ensure_ascii=False),
                                        encoding="utf-8")
        except OSError:
            pass

    def _log(self, entry: dict) -> None:
        row = {"at": datetime.datetime.now().isoformat(timespec="seconds")}
        row.update(entry)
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


def _number(value) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False
