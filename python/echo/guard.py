"""What a capability may touch, and the two things every capability needs.

The capabilities themselves live in the ``control`` skill, one file each. Two
things are not the skill's to decide, so they stay here in the core and are
handed to it:

* the policy - which folders a capability may write to, whether he typed
  «تأكيد» for this step, and which shell lines only read;
* the primitives - starting a process with a timeout he can stop, and finding
  the Python that can run a snippet or install a package.

A capability gets one of these and asks it. Nothing here knows what a
capability does, and the skill never gets to decide that a path is fine.
"""
from __future__ import annotations

import locale
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_TIMEOUT = 60.0
CODE_SUFFIXES = frozenset({".py", ".pyw", ".pyc", ".pyd", ".exe", ".dll", ".com", ".scr", ".bat",
                           ".cmd", ".ps1", ".psm1", ".vbs", ".js", ".jse", ".wsf", ".hta", ".lnk",
                           ".url", ".reg", ".msi", ".pth"})
ROOT_GUARDED = frozenset({"skills", "python", "tools", "themes", "src", "res", "data", ".git",
                          ".github", "version"})
DATA_GUARDED = frozenset({"skills", "pylibs", "instinct", "backups", "scripts", "capabilities",
                          "trash", "traces", "mock"})
DATA_STATE = ("settings", "skill-settings", "hands.", "control.", "commands.", "undo.", "chain.")


def decode(data) -> str:
    """Bytes from a process, as text.

    UTF-8 first, because echo's own Python is told to write UTF-8 whatever the
    console code page is; then the system's own encoding, then Arabic and the
    OEM page, so a Windows tool's output does not come back as question marks.
    """
    if not data:
        return ""
    if isinstance(data, str):
        return data
    for codec in ("utf-8", locale.getpreferredencoding(False) or "utf-8", "cp1256", "cp437"):
        try:
            return data.decode(codec)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def child_env() -> dict:
    """The environment a child gets: UTF-8 out, so Arabic never raises."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def interpreter() -> list:
    """The Python to run a snippet or pip with.

    A built echo cannot pip into itself - ``sys.executable`` is echo.exe - so it
    asks the Python on PATH, the way the media package does.
    """
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    for candidate in (["py", "-3"], ["python"], ["python3"]):
        found = shutil.which(candidate[0])
        if found:
            return [found] + candidate[1:]
    return []


def run(cmd=None, argv=None, cwd=None, timeout: float = DEFAULT_TIMEOUT,
        env: dict | None = None, stop=None) -> dict:
    """Run one process, off the drawing thread, with a timeout he can stop."""
    kwargs = {"cwd": str(cwd) if cwd else None,
              "env": env if env is not None else child_env(),
              "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
              "stderr": subprocess.PIPE}
    if IS_WINDOWS:
        kwargs["creationflags"] = NO_WINDOW
    try:
        if argv:
            proc = subprocess.Popen(list(argv), **kwargs)
        else:
            proc = subprocess.Popen(str(cmd), shell=True, **kwargs)
    except (OSError, ValueError) as exc:
        return {"ok": False, "out": f"{type(exc).__name__}: {exc}", "exit": None}
    deadline = time.monotonic() + max(1.0, float(timeout or DEFAULT_TIMEOUT))
    out = err = b""
    timed_out = stopped = False
    while True:
        try:
            out, err = proc.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if stop is not None and stop.is_set():
                stopped = True
            elif time.monotonic() > deadline:
                timed_out = True
            if not (stopped or timed_out):
                continue
            try:
                proc.kill()
            except OSError:
                pass
            try:
                out, err = proc.communicate(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass
            break
    text = decode(out)
    problems = decode(err)
    if problems:
        text = f"{text}\n[stderr]\n{problems}" if text else problems
    if timed_out:
        text += f"\n⏱ اتقطع بعد {float(timeout):.0f} ثانية"
    elif stopped:
        text += "\n⛔ وقفت"
    return {"ok": proc.returncode == 0 and not (timed_out or stopped),
            "exit": proc.returncode, "out": text}


class Guard:
    """The one object a capability is given: what it may touch, and with what.

    ``confirmed`` is his «تأكيد» for this step, nothing else. ``inside`` is the
    only way a capability may ask whether a path is allowed, so the answer is
    the same for a reply block, for mock and for a test.
    """

    def __init__(self, root=None, data=None, confirmed: bool = False, stop=None,
                 read_only=None, spawn=None, python=None, label: str = "echo",
                 reach: bool = False) -> None:
        self.root = Path(root).expanduser() if root else Path.cwd()
        self.data = Path(data).expanduser() if data else self.root / "data"
        self.confirmed = bool(confirmed)
        self.reach = bool(reach)            # may look outside echo's folders
        self.label = str(label)
        self._stop = stop
        self._read_only = read_only
        self._spawn = spawn
        self._python = python

    # -- where ------------------------------------------------------------
    def roots(self) -> list:
        out = []
        for path in (self.root, self.data):
            try:
                out.append(Path(path).resolve())
            except OSError:
                continue
        return out

    def inside(self, path) -> bool:
        """Whether a path is inside echo's own project or its data folder.

        A relative path means what ``resolve()`` says it means - relative to the
        project root - so the tier and the capability can never disagree about
        which file a step is talking about.
        """
        try:
            target = Path(self.resolve(path)).resolve()
        except (OSError, ValueError, RuntimeError):
            return False
        for root in self.roots():
            try:
                target.relative_to(root)
                return True
            except ValueError:
                continue
        return False

    def sensitive(self, path) -> bool:
        """Inside echo's folders, yet changing it would change what runs or is trusted.

        Code, the program's own folders, and the files that hold settings,
        trusted keys and the session: writing there needs his «تأكيد» too.
        """
        try:
            target = Path(self.resolve(path)).resolve()
        except (OSError, ValueError, RuntimeError):
            return True
        # Windows drops trailing dots and spaces and has "name:stream" forms.
        name = target.name.lower().rstrip(". ")
        if ":" in name or Path(name).suffix in CODE_SUFFIXES or "~" in name:
            return True
        for base, guarded in ((self.data, DATA_GUARDED), (self.root, ROOT_GUARDED)):
            try:
                parts = target.relative_to(Path(base).resolve()).parts
            except (ValueError, OSError):
                continue
            if not parts:
                return True                      # the folder itself
            first = parts[0].lower().rstrip(". ")
            return first in guarded or (base == self.data and len(parts) == 1
                                        and name.startswith(DATA_STATE))
        return False

    def resolve(self, path) -> Path:
        """A path from a capability; relative ones come from the project root."""
        text = str(path or "").strip().strip('"').strip("'")
        found = Path(text).expanduser() if text else Path(self.root)
        return found if found.is_absolute() else Path(self.root) / found

    # -- with what --------------------------------------------------------
    def spawn(self, cmd=None, argv=None, cwd=None, timeout: float = DEFAULT_TIMEOUT,
              env: dict | None = None) -> dict:
        if self._spawn is not None:
            return self._spawn(cmd=cmd, argv=argv, cwd=cwd, timeout=timeout, env=env)
        return run(cmd=cmd, argv=argv, cwd=cwd, timeout=timeout, env=env, stop=self._stop)

    def python(self) -> list:
        return list(self._python()) if self._python is not None else interpreter()

    def read_only(self, line: str) -> bool:
        """A shell line that only reads. Without a policy, nothing is read-only."""
        return bool(self._read_only(line)) if self._read_only is not None else False

    def stopped(self) -> bool:
        return bool(self._stop is not None and self._stop.is_set())
