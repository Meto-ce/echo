"""How far Instinct may go before it has to ask.

Only he changes the level, from the Tools screen. It lives in settings.json,
which no step may rewrite unasked, and no capability or typed command sets it.

    ask   every risky step waits for «تأكيد» (the default)
    auto  files anywhere, closing apps and locking run unasked; code asks
    full  code, commands, scripts, extensions, mouse and keyboard run unasked

Deleting, power, echo's own code and settings, and files that look like
secrets ask at every level. In ``full`` this is a guard against accidents, not
a wall: code that runs unasked can do whatever his account can.
"""
from __future__ import annotations

import re
from pathlib import Path

MODES = ("ask", "auto", "full")
BUDGET = {"ask": 0, "auto": 20, "full": 40}          # steps per message, at least
WINDOW = {"ask": 0, "auto": 1800, "full": 3600}      # seconds a turn stays open
AUTO = frozenset({"files.list", "files.read", "files.find", "files.stat", "files.write",
                  "files.copy", "files.move", "files.mkdir", "apps.close", "system.lock"})
FULL = AUTO | {"shell.run", "python.run", "python.pip", "scripts.run", "scripts.create",
               "ext.run", "keyboard.type", "keyboard.press", "mouse.click", "mouse.drag",
               "apps.launch", "apps.send", "screen.click_text", "screen.click_image"}
READS = frozenset({"files.list", "files.read", "files.find", "files.stat"})
PATHS = ("path", "source", "destination", "cwd")
SECRET = re.compile(
    r"(?i)([\\/]\.(ssh|aws|gnupg|azure|kube)([\\/]|$)|(^|[\\/])\.env(\.|$)|id_(rsa|ed25519)|"
    r"password|passwd|credential|secret|wallet|\.(pem|pfx|p12|key|kdbx|ppk)$|"
    r"[\\/](login data|cookies|web data|local state)$|[\\/](protect|vault)([\\/]|$)|"
    r"instinct[\\/]session)")
DESTRUCTIVE = re.compile(
    r"(?i)(\b(del|erase|rmdir|rd|rm|format|diskpart|shutdown|cipher|vssadmin|bcdedit)\b|"
    r"remove-item|clear-content|\breg(\.exe)?\s+delete|rmtree|os\.remove|\.unlink\(|os\.rmdir|"
    r"settings\.json|hands\.trust)")


def mode_of(settings) -> str:
    value = str(settings.get("agent_autonomy", "ask") or "ask")
    return value if value in MODES else "ask"


def secret(path) -> bool:
    return bool(SECRET.search(str(path or "")))


def allows(mode: str, cap: str, params: dict, guard) -> bool:
    """True when this level lets a confirm-tier step run without the word."""
    if cap not in {"auto": AUTO, "full": FULL}.get(mode, frozenset()):
        return False
    for key in PATHS:
        raw = params.get(key)
        if not raw:
            continue
        resolved = str(guard.resolve(raw))
        try:
            resolved = str(Path(resolved).resolve())
        except (OSError, ValueError, RuntimeError):
            return False
        if secret(raw) or secret(resolved):
            return False
        if cap not in READS and guard.inside(raw) and guard.sensitive(raw):
            return False                     # echo's own code and settings
    words = " ".join(str(params.get(k) or "") for k in ("command", "code", "text", "keys"))
    if cap in ("shell.run", "python.run", "keyboard.type", "apps.send") and DESTRUCTIVE.search(words):
        return False
    return True
