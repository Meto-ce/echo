"""
paths.py - the one place that says where echo keeps its files.

echo is installed per user now (`%LOCALAPPDATA%\\Programs\\echo`), so the folder
next to echo.exe accepts writes and everything lives there, exactly as before.
But an older all-users install in Program Files, a folder someone made read only,
or a portable copy on a stick all have to keep working too, and a crash on the
first write is the worst way to find out they do not.

So every writable file goes through here:

    install_root()   where echo.exe and the files it shipped with are (read only in the worst case)
    app_root()       where echo writes: install_root when that folder accepts a write,
                     else %LOCALAPPDATA%\\echo
    path(*parts)     a file inside app_root (not created)
    ensure(*parts)   a folder inside app_root, created
    read(*parts)     an existing file: app_root first, then install_root
    prepare()        one-time: copy what an older install left next to the exe into
                     app_root, and seed the files that ship with echo

Nothing here raises: a folder that cannot be probed counts as not writable, and
the fallback itself falls back to the home folder and finally to the install
folder, so echo always has somewhere to write.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

APP_FOLDER = "echo"
LAYOUT_MARKER = ".layout"
MIGRATION_LOG = "migration.log"
MAX_COPY_BYTES = 8 * 1024 * 1024        # settings, memory and skills are small; models are not copied

_lock = threading.RLock()
_data_root: Path | None = None
_prepared = False


# -- the two roots -------------------------------------------------------------
def install_root() -> Path:
    """The folder echo runs from: the exe's folder when frozen, the project when from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _writable(folder: Path) -> bool:
    """Can a file really be created in `folder`? Creates the folder first when it is missing."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=".echo-write-", dir=str(folder))
        os.close(handle)
        Path(name).unlink()
        return True
    except (OSError, ValueError, PermissionError):
        return False


def _user_folder() -> Path | None:
    """%LOCALAPPDATA%\\echo, or the platform's equivalent. None when there is no home folder."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / APP_FOLDER
    try:
        home = Path.home()
    except (RuntimeError, OSError):
        return None
    if not str(home) or str(home) == ".":
        return None
    return (home / "AppData" / "Local" / APP_FOLDER) if sys.platform == "win32" else (home / ("." + APP_FOLDER))


def app_root() -> Path:
    """Where echo writes. Decided once per process, and never a folder that refuses a write."""
    global _data_root
    with _lock:
        if _data_root is not None:
            return _data_root
        forced = os.environ.get("ECHO_HOME", "").strip()
        candidates: list[Path] = []
        if forced:
            candidates.append(Path(forced))
        else:
            candidates.append(install_root())
            user = _user_folder()
            if user is not None:
                candidates.append(user)
        for folder in candidates:
            if _writable(folder):
                _data_root = folder
                return folder
        _data_root = install_root()          # nothing was writable: the least surprising answer
        return _data_root


def is_fallback() -> bool:
    """True when echo had to write outside its own folder (an older all-users install, a read only copy)."""
    try:
        return app_root().resolve() != install_root().resolve()
    except OSError:
        return app_root() != install_root()


def reset(root: Path | str | None = None) -> None:
    """Forget the decision (tests, and `ECHO_HOME` changing between runs)."""
    global _data_root, _prepared
    with _lock:
        _data_root = Path(root) if root else None
        _prepared = False


# -- files inside app_root ------------------------------------------------------
def path(*parts: str) -> Path:
    return app_root().joinpath(*parts)


def ensure(*parts: str) -> Path:
    """A folder inside app_root, created if it is missing. Returns it."""
    target = path(*parts)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return target


def read(*parts: str) -> Path | None:
    """An existing file: the writable copy first, then the one that shipped with echo."""
    for base in (app_root(), install_root()):
        candidate = Path(base).joinpath(*parts)
        if candidate.exists():
            return candidate
    return None


def asset(*parts: str) -> Path:
    """A folder or file echo reads: the writable copy when there is one, else the shipped one."""
    found = read(*parts)
    return found if found is not None else install_root().joinpath(*parts)


def model_path(*parts: str) -> Path:
    """A path under models/, always the writable one (models are downloaded, not shipped)."""
    return ensure("models").joinpath(*parts)


def skill_folders(root: Path | str | None = None) -> list[Path]:
    """Where a skill can live: the writable folder first, then the one that shipped with echo."""
    writable = Path(root or app_root()) / "skills"
    folders = [writable]
    shipped = install_root() / "skills"
    try:
        if shipped.resolve() != writable.resolve():
            folders.append(shipped)
    except OSError:
        if shipped != writable:
            folders.append(shipped)
    return folders


# -- first run ----------------------------------------------------------------
def _copy_tree(source: Path, target: Path, copied: list[str], skipped: list[str], depth: int = 0) -> None:
    """Copy files that are missing in `target`. Never overwrites, never follows a link."""
    if depth > 4:
        return
    try:
        entries = sorted(source.iterdir())
    except OSError:
        return
    for item in entries:
        if item.name.startswith(".") or item.is_symlink():
            continue
        destination = target / item.name
        if item.is_dir():
            if destination.exists() and not destination.is_dir():
                continue
            destination.mkdir(parents=True, exist_ok=True)
            _copy_tree(item, destination, copied, skipped, depth + 1)
            continue
        if destination.exists():
            continue
        try:
            if item.stat().st_size > MAX_COPY_BYTES:
                skipped.append(str(item.relative_to(source.parent)))
                continue
            shutil.copy2(item, destination)
            copied.append(str(destination))
        except OSError:
            skipped.append(str(item))


def _seed_shipped(root: Path, seeded: list[str]) -> None:
    """The files echo reads that have to exist in the writable folder: settings and themes."""
    shipped_settings = install_root() / "config" / "settings.json"
    target_settings = root / "config" / "settings.json"
    if shipped_settings.is_file() and not target_settings.exists():
        try:
            target_settings.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(shipped_settings, target_settings)
            seeded.append(str(target_settings))
        except OSError:
            pass
    shipped_themes = install_root() / "themes"
    if shipped_themes.is_dir():
        target_themes = root / "themes"
        try:
            target_themes.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        for theme in sorted(shipped_themes.glob("*.json")):
            target = target_themes / theme.name
            if target.exists():
                continue
            try:
                shutil.copy2(theme, target)
                seeded.append(str(target))
            except OSError:
                pass


def prepare(root: Path | str | None = None) -> dict:
    """One call at start up: make the folders, move an older install's files once, seed what ships.

    Returns a small report so `--selfcheck` and the log can say what happened. Safe to
    call any number of times: after the first pass it only makes sure the folders exist.
    """
    global _prepared
    target = Path(root) if root else app_root()
    report = {"root": str(target), "install": str(install_root()), "fallback": False,
              "copied": [], "seeded": [], "skipped": []}
    with _lock:
        try:
            report["fallback"] = target.resolve() != install_root().resolve()
        except OSError:
            report["fallback"] = target != install_root()
        if report["fallback"]:
            # a folder echo was handed has to be laid out; in its own folder the files
            # are already there, and making empty folders on every start is just noise
            for name in ("config", "data", "memory", "models", "skills", "themes"):
                try:
                    (target / name).mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
        if _prepared:
            return report
        _prepared = True

    if report["fallback"]:
        marker = target / LAYOUT_MARKER
        if not marker.exists():
            source = install_root()
            for name in ("config", "memory", "data", "skills", "themes"):
                if not (source / name).is_dir():
                    continue
                try:
                    (target / name).mkdir(parents=True, exist_ok=True)
                except OSError:
                    continue
                _copy_tree(source / name, target / name, report["copied"], report["skipped"])
            for name in ("VERSION",):
                if (source / name).is_file() and not (target / name).exists():
                    try:
                        shutil.copy2(source / name, target / name)
                        report["copied"].append(str(target / name))
                    except OSError:
                        pass
            try:
                marker.write_text(
                    "echo moved its files here on %s\n"
                    "echo.exe stays in %s (read only for this user), so settings, memory,\n"
                    "models and imported skills live in this folder instead.\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"), source),
                    encoding="utf-8")
            except OSError:
                pass
        # models are big: they are downloaded again rather than copied
        for name in ("vosk", "face_landmarker.task"):
            if (install_root() / "models" / name).exists() and not (target / "models" / name).exists():
                report["skipped"].append("models/" + name)
    _seed_shipped(target, report["seeded"])

    if report["copied"] or report["skipped"]:
        try:
            with (target / "data" / MIGRATION_LOG).open("a", encoding="utf-8") as handle:
                handle.write("%s root=%s install=%s copied=%d skipped=%s\n"
                             % (time.strftime("%Y-%m-%d %H:%M:%S"), target, install_root(),
                                len(report["copied"]), ",".join(report["skipped"]) or "-"))
        except OSError:
            pass
    return report


def describe() -> list[str]:
    """Two lines for --selfcheck: where echo writes, and whether that is its own folder."""
    lines = [f"data root {app_root()}",
             f"install root {install_root()}",
             "layout " + ("fallback (echo writes outside its own folder)" if is_fallback() else "in place")]
    return lines
