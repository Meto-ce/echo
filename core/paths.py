"""
paths.py - where echo keeps the person's own things.

    data/     settings snapshots, chat, ui state, notifications, keys, shots
    memory/   what echo learned: pairs, log, lexicon, dictionary

They live next to echo.exe when that folder accepts writes, which keeps a source run and a
portable copy exactly as they were. When it does not (a Program Files install, a read-only
USB stick, another user's folder) they move to the person's own folder:

    Windows   %LOCALAPPDATA%\\echo
    Linux     $XDG_DATA_HOME/echo, else ~/.local/share/echo
    override  ECHO_USER_DIR, for tests and for anyone who wants them somewhere specific

`user(name)` is the only function callers need: it returns a folder that exists and can be
written to, it migrates what is in the old place on first use, and it never raises. If
nothing is writable it falls back to a temp folder and says so in `notes()`, because an app
that cannot remember things should still start.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

APP_NAME = "echo"
DIRS = ("data", "memory")

_lock = threading.Lock()
_cache: dict[str, Path] = {}
_notes: list[str] = []


# -- where the app is --------------------------------------------------------
def app_root() -> Path:
    """The folder echo runs from: the install folder when frozen, the project when from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def user_root() -> Path:
    """The per-person folder, used only when the app's own folder refuses writes."""
    override = os.environ.get("ECHO_USER_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / APP_NAME
    else:
        base = os.environ.get("XDG_DATA_HOME")
        if base:
            return Path(base) / APP_NAME
        home = os.environ.get("HOME")
        if home:
            return Path(home) / ".local" / "share" / APP_NAME
    return Path(tempfile.gettempdir()) / APP_NAME


EDITABLE = ("themes", "config", "skills")   # the app reads them, and the workshop may edit them
DOWNLOADS = ("models",)                     # written by the model downloader, never seeded


def content(name: str, root: Path | str | None = None, seed: bool = True) -> Path:
    """A folder echo owns and may write to: next to the app when it accepts writes, else a copy in the user's folder.

    Used for the things echo reads and edits: themes, config, skills. On a read-only install the
    shipped folder is copied to the user's folder once, so the app still has something to edit.
    """
    key = f"content:{name}:{root or ''}"
    with _lock:
        if key in _cache:
            return _cache[key]
        base = Path(root) if root is not None else app_root()
        local = base / name
        if _writable(local, create=True):
            _cache[key] = local
            return local
        folder = user_root() / name
        if _writable(folder, create=True):
            if seed:
                _seed(local, folder)
            _note(f"echo keeps {name} in {folder} because {base} does not accept writes")
        else:
            folder = local                      # nothing better: reads still work, writes are guarded
        _cache[key] = folder
        return folder


def under(root: Path | str | None, relative: str | Path) -> Path:
    """A path written relative to the app root ("models/vosk"), sent to where that folder really is."""
    rel = Path(str(relative))
    if rel.is_absolute():
        return rel
    head = rel.parts[0] if rel.parts else ""
    rest = Path(*rel.parts[1:]) if len(rel.parts) > 1 else Path()
    if head in DIRS:
        return user(head, root) / rest
    if head in EDITABLE:
        return content(head, root) / rest
    if head in DOWNLOADS:
        return content(head, root, seed=False) / rest
    return (Path(root) if root is not None else app_root()) / rel


def _seed(old: Path, new: Path) -> None:
    """Copy a shipped folder into the user's folder the first time, so there is something to edit."""
    try:
        if not old.is_dir():
            return
        if any(item.name != ".echo-write-test" for item in new.iterdir()):
            return
        shutil.copytree(old, new, dirs_exist_ok=True)
        _note(f"echo copied {old} to {new} so it can be edited")
    except OSError as error:
        _note(f"echo could not copy {old} ({error.__class__.__name__}), so it uses what is already in {new}")


# -- the one question --------------------------------------------------------
def user(name: str, root: Path | str | None = None) -> Path:
    """The folder for `name` ("data" or "memory"): writable, created if needed, never raises."""
    key = f"{name}:{root or ''}"
    with _lock:
        if key in _cache:
            return _cache[key]
        folder = _resolve(name, Path(root) if root is not None else app_root())
        _cache[key] = folder
        return folder


def _resolve(name: str, base: Path) -> Path:
    local = base / name
    if _writable(local, create=True):
        return local
    fallback = user_root() / name
    if _writable(fallback, create=True):
        _note_migration(local, fallback)
        _note(f"echo keeps {name} in {fallback} because {base} does not accept writes")
        return fallback
    if _writable(local, create=False):
        return local
    spare = Path(tempfile.gettempdir()) / APP_NAME / name
    if _writable(spare, create=True):
        _note(f"echo could not write to {base} or {user_root()}, so {name} is in {spare} and will not be kept")
        return spare
    _note(f"echo has nowhere to keep {name}: it is running without saving anything")
    return spare


def _writable(folder: Path, create: bool) -> bool:
    """True when a file can actually be written in there. Tries, rather than trusting os.access."""
    try:
        if not folder.exists():
            if not create:
                return False
            folder.mkdir(parents=True, exist_ok=True)
        if not folder.is_dir():
            return False
        probe = folder / ".echo-write-test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


# -- bringing the old place along --------------------------------------------
def _note_migration(old: Path, new: Path) -> None:
    """Copy what the old folder holds into the new one, once, and never delete the old."""
    try:
        if not old.is_dir():
            return
        if any(new.iterdir()):
            return                                  # already moved, or the person used it since
        copied = 0
        for item in old.iterdir():
            if item.name == ".echo-write-test":
                continue
            target = new / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
            copied += 1
        if copied:
            _note(f"echo moved {copied} old file(s) from {old} to {new}; the old folder is still there")
    except OSError as error:
        _note(f"echo could not read {old} ({error.__class__.__name__}: {error}), so it started fresh in {new}")


# -- what happened, in one line each -----------------------------------------
def _note(line: str) -> None:
    if line not in _notes:
        _notes.append(line)


def notes() -> list[str]:
    """One line per thing the person should know about where their files went."""
    with _lock:
        return list(_notes)


def forget() -> None:
    """Drop the cache and the notes. For tests, and for a restart in the same process."""
    with _lock:
        _cache.clear()
        _notes.clear()
