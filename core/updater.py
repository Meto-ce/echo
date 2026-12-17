"""
updater.py - echo asking GitHub whether there is a newer echo, and becoming it.

Nothing here raises to the caller. Offline, rate-limited, no releases yet, a
reply that is not JSON - each one comes back as a result dict with ok=False and
a reason, and `describe` turns it into one short sentence for the notch.

GitHub allows 60 unauthenticated requests an hour, so an answer is remembered in
data/updates.json for 6 hours and the app never asks twice in that window. A
token, if the person put one in data/keys.json under "github", raises the limit.

The version itself lives in one place: the VERSION file at the project root.
`version()` reads it, setup.iss reads it at compile time, and the build copies
it into dist so the installed app can read it too.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

API = "https://api.github.com/repos"
DEFAULT_REPO = "Meto-ce/echo"
USER_AGENT = "echo-updater"
UNKNOWN = "0.0.0"
CACHE_TTL = 6 * 60 * 60                 # seconds; 60 requests an hour unauthenticated
CACHE_NAME = "updates.json"
KEYS_NAME = "keys.json"
ASSET_PATTERN = re.compile(r"^setup.*\.exe$", re.I)
INSTALL_FLAGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS")
USER_FOLDERS = ("data", "memory", "config", "models")   # the person's own things, kept across an install
MAX_BYTES = 4_000_000


# -- where echo lives ---------------------------------------------------------
def app_root() -> Path:
    """The folder echo writes in: its own when that accepts a write, else %LOCALAPPDATA%\\echo."""
    from core import paths
    return paths.app_root()


def _folders() -> list[Path]:
    """Where to look for VERSION when nobody named a folder, nearest first."""
    from core import paths
    found = [paths.app_root(), paths.install_root(), Path(__file__).resolve().parents[1]]
    if getattr(sys, "frozen", False):
        found.append(Path(sys.executable).resolve().parent)
    found.append(Path.cwd())
    return found


def version(root: Path | str | None = None) -> str:
    """The version written in VERSION.

    With `root` only that folder is read (tests and the installer want exactly
    that); without it, the folder echo was loaded from, then the exe's own.
    """
    for folder in ([Path(root)] if root else _folders()):
        try:
            line = (Path(folder) / "VERSION").read_text(encoding="utf-8").strip().splitlines()[0]
        except (OSError, IndexError):
            continue
        line = line.strip().lstrip("vV")
        if re.search(r"\d", line):
            return line
    return UNKNOWN


# -- comparing versions -------------------------------------------------------
def _numbers(text: Any) -> list[int] | None:
    """'v2.10.0' -> [2, 10, 0]; None when there is no number in it at all."""
    value = str(text or "").strip()
    if not re.search(r"\d", value):
        return None
    parts: list[int] = []
    for piece in value.lstrip("vV").split("."):
        found = re.match(r"\d+", piece.strip())
        parts.append(int(found.group()) if found else 0)
    return parts


def is_newer(local: str, remote: str) -> bool:
    """True when `remote` is a later version than `local`. A junk tag never wins, and nothing raises."""
    far, near = _numbers(remote), _numbers(local) or [0]
    if far is None:
        return False
    width = max(len(far), len(near))
    return far + [0] * (width - len(far)) > near + [0] * (width - len(near))


# -- talking to GitHub --------------------------------------------------------
def _blank(reason: str = "", message: str = "") -> dict[str, Any]:
    return {"ok": False, "reason": reason, "message": message, "tag": "", "version": "", "name": "",
            "notes": "", "published": "", "asset": None}


def _http_reason(error: urllib.error.HTTPError) -> dict[str, str]:
    """GitHub says why it refused in the status code; say it back in our own words."""
    if error.code == 404:
        return {"reason": "no_release", "message": "no release"}
    if error.code in (403, 429):
        return {"reason": "rate_limited", "message": f"HTTP {error.code}"}
    return {"reason": "http_error", "message": f"HTTP {error.code}"}


def _pick_asset(assets: Any) -> dict[str, Any] | None:
    """The installer in the release, if there is one: setup.exe, setup-2.4.0.exe, anything setup*.exe."""
    for asset in assets if isinstance(assets, list) else []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if url and ASSET_PATTERN.match(name):
            try:
                size = int(asset.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            return {"name": name, "size": size, "url": url, "api_url": str(asset.get("url") or "")}
    return None


def latest(repo: str, token: str | None = None, channel: str = "stable",
           opener: Callable[..., Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
    """The newest release, or a plain reason there is not one.

    `channel` "stable" asks for the latest published release; anything else also
    accepts pre-releases, which GitHub's own "latest" endpoint leaves out.
    """
    repo = (repo or "").strip().strip("/")
    if "/" not in repo:
        return _blank("no_repo", "repo must look like owner/name")
    listy = str(channel or "stable").strip().lower() not in ("", "stable", "release")
    url = f"{API}/{repo}/" + ("releases?per_page=1" if listy else "releases/latest")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            raw = response.read(MAX_BYTES)
    except urllib.error.HTTPError as error:
        return _blank(**_http_reason(error))
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as error:
        return _blank("offline", str(error) or type(error).__name__)
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        return _blank("bad_response", "not JSON")
    if isinstance(data, list):
        data = data[0] if data else None
        if not isinstance(data, dict):
            return _blank("no_release", "no release")
    if not isinstance(data, dict):
        return _blank("bad_response", "not an object")
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    return {"ok": True, "reason": "", "message": "", "tag": tag,
            "version": tag.lstrip("vV") or tag, "name": str(data.get("name") or ""),
            "notes": str(data.get("body") or ""), "published": str(data.get("published_at") or ""),
            "asset": _pick_asset(data.get("assets"))}


# -- the two small files in data/ --------------------------------------------
def cache_path(root: Path | str | None = None) -> Path:
    return Path(root or app_root()) / "data" / CACHE_NAME


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, payload: dict[str, Any]) -> bool:
    """Write through a .tmp file, so a crash never leaves half a file behind."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return False
    return True


def _token(root: Path | str | None = None) -> str | None:
    """An optional GitHub token from data/keys.json, under "github"."""
    keys = _read_json(Path(root or app_root()) / "data" / KEYS_NAME)
    value = keys.get("github")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _from_remote(state: dict[str, Any], remote: dict[str, Any]) -> dict[str, Any]:
    """Fold one latest() answer into the state the app and the command line read."""
    merged = {**state, "ok": bool(remote.get("ok")), "reason": str(remote.get("reason") or ""),
              "message": str(remote.get("message") or "")}
    if merged["ok"]:
        merged.update({key: str(remote.get(key) or "")
                       for key in ("tag", "version", "name", "notes", "published")})
        merged["latest"] = str(remote.get("version") or "")
        merged["asset"] = remote.get("asset")
        merged["newer"] = is_newer(state["current"], merged["latest"])
    return merged


def is_skipped(state: dict[str, Any], settings: dict[str, Any] | None = None) -> bool:
    """True when the person said "skip this version" for exactly the version on offer."""
    skip = str(((settings or {}).get("updates") or {}).get("skip_version") or "").strip().lstrip("vV")
    return bool(skip) and skip == str(state.get("latest") or "").lstrip("vV")


def due(root: Path | str | None, settings: dict[str, Any] | None, now: float | None = None) -> bool:
    """Is a periodic check owed? Uses updates.interval_hours (0 = only at start / by hand)."""
    hours = float(((settings or {}).get("updates") or {}).get("interval_hours") or 0)
    if hours <= 0:
        return False
    cache = _read_json(cache_path(root))
    stamp = float(now if now is not None else time.time())
    return stamp - float(cache.get("checked_at") or 0) >= hours * 3600


def check(root: Path | str | None = None, settings: dict[str, Any] | None = None,
          force: bool = False, opener: Callable[..., Any] | None = None,
          now: float | None = None) -> dict[str, Any]:
    """What is installed, what GitHub has, and whether the second is newer.

    A check inside the 6 hour window comes from data/updates.json and costs
    nothing. `force` skips the cache, for when the person asked by hand.
    """
    root = Path(root) if root else app_root()
    config = (settings or {}).get("updates") or {}
    current = version(root)
    state: dict[str, Any] = {"ok": False, "reason": "", "message": "", "current": current,
                             "latest": "", "newer": False, "tag": "", "name": "", "notes": "",
                             "published": "", "asset": None, "cached": False, "checked_at": 0.0,
                             "repo": str(config.get("repo") or DEFAULT_REPO).strip().strip("/")}
    if not config.get("enabled", True):
        return {**state, "reason": "disabled", "message": "updates are switched off"}
    stamp = float(now if now is not None else time.time())
    cache = _read_json(cache_path(root))
    age = stamp - float(cache.get("checked_at") or 0)
    channel = str(config.get("channel") or "stable")
    if not force and cache.get("repo") == state["repo"] and cache.get("channel", "stable") == channel and 0 <= age < CACHE_TTL:
        return {**_from_remote(state, cache.get("result") or {}), "cached": True,
                "checked_at": float(cache.get("checked_at") or 0)}
    remote = latest(state["repo"], _token(root), channel=channel,
                    opener=opener)
    _write_json(cache_path(root), {"repo": state["repo"], "channel": channel, "checked_at": stamp, "result": remote})
    return {**_from_remote(state, remote), "checked_at": stamp}


# -- downloading --------------------------------------------------------------
def download(url: str, dest: Path | str, expected_size: int | None = None,
             on_progress: Callable[[int, int | None], None] | None = None,
             opener: Callable[..., Any] | None = None, timeout: float = 60.0,
             chunk: int = 1 << 16, headers: dict[str, str] | None = None) -> dict[str, Any]:
    """Stream the file into <dest>.part, check its size, then put it in place.

    A download that fails, or arrives short, leaves nothing behind: the .part
    file is deleted, so a half installer can never be run by mistake.
    """
    dest = Path(dest)
    part = dest.with_suffix(dest.suffix + ".part")
    open_url = opener or urllib.request.urlopen
    source = urllib.request.Request(url, headers=headers) if headers else url
    written = 0
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open_url(source, timeout=timeout) as response, part.open("wb") as handle:
            while True:
                block = response.read(chunk)
                if not block:
                    break
                handle.write(block)
                written += len(block)
                if on_progress is not None:
                    try:
                        on_progress(written, expected_size)
                    except Exception:                     # a progress line must never stop a download
                        pass
    except (urllib.error.URLError, OSError, ValueError) as error:
        _unlink(part)
        return {"ok": False, "reason": "offline", "message": str(error) or type(error).__name__,
                "path": "", "size": 0}
    if expected_size is not None and written != int(expected_size):
        _unlink(part)
        return {"ok": False, "reason": "size_mismatch",
                "message": f"got {written} bytes, expected {int(expected_size)}", "path": "", "size": written}
    try:
        part.replace(dest)
    except OSError as error:
        _unlink(part)
        return {"ok": False, "reason": "failed", "message": str(error), "path": "", "size": 0}
    return {"ok": True, "reason": "", "message": "", "path": str(dest), "size": written}


def _unlink(path: Path) -> None:
    try:
        Path(path).unlink()
    except OSError:
        pass


# -- installing ---------------------------------------------------------------
def _backup(root: Path) -> Path | None:
    """Copy data/ and memory/ somewhere safe before an installer walks over them."""
    folder = Path(tempfile.mkdtemp(prefix="echo-update-"))
    kept = 0
    for name in USER_FOLDERS:
        source = Path(root) / name
        if source.is_dir():
            try:
                shutil.copytree(source, folder / name, dirs_exist_ok=True)
                kept += 1
            except OSError:
                pass
    if not kept:
        shutil.rmtree(folder, ignore_errors=True)
        return None
    return folder


def _restore(backup: Path, root: Path) -> bool:
    """Put data/ and memory/ back over whatever the installer wrote."""
    ok = True
    for name in USER_FOLDERS:
        source = Path(backup) / name
        if not source.is_dir():
            continue
        try:
            shutil.copytree(source, Path(root) / name, dirs_exist_ok=True)
        except OSError:
            ok = False
    return ok


def _restore_script(backup: Path, root: Path, setup: Path) -> Path:
    """A small batch file that runs the installer and then puts the person's things back.

    The installer closes echo (/CLOSEAPPLICATIONS), so the copy back cannot happen
    in this process: the script waits for setup.exe, copies data/ and memory/ over
    the new install and starts echo again.
    """
    lines = [
        "@echo off",
        "setlocal",
        f'"{Path(setup)}" ' + " ".join(INSTALL_FLAGS),
        *[f'if exist "{Path(backup) / name}" robocopy "{Path(backup) / name}" "{Path(root) / name}" /E /NFL /NDL /NJH /NJS >nul'
          for name in USER_FOLDERS],
        f'if exist "{Path(root) / "echo.exe"}" start "" "{Path(root) / "echo.exe"}"',
        'del "%~f0" >nul 2>&1',
        "",
    ]
    script = Path(backup) / "restore.bat"
    with script.open("w", encoding="utf-8", newline="\r\n") as handle:
        handle.write("\n".join(lines))
    return script


def install(setup_path: Path | str, root: Path | str | None = None,
            runner: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Back up data/ and memory/, run the installer silently, and put the person's things back.

    Only Windows has an installer to run: everywhere else this says so and
    touches nothing.
    """
    if sys.platform != "win32":
        return {"ok": False, "reason": "unsupported", "message": "installing echo is Windows only",
                "installed": False, "restored": False, "backup": "", "code": 0}
    setup = Path(setup_path)
    if not setup.is_file():
        return {"ok": False, "reason": "missing_installer", "message": f"no installer at {setup}",
                "installed": False, "restored": False, "backup": "", "code": 0}
    root = Path(root) if root else app_root()
    backup = _backup(root)
    if backup is None and not (root / "data").exists() and not (root / "config").exists():
        backup = Path(tempfile.mkdtemp(prefix="echo-update-"))        # nothing to keep; the script still needs a home
    if backup is None:
        return {"ok": False, "reason": "backup_failed", "message": "could not copy data/ and memory/",
                "installed": False, "restored": False, "backup": "", "code": 0}
    script = _restore_script(backup, root, setup)
    run = runner or subprocess.run
    code = 0
    try:
        completed = run([os.environ.get("COMSPEC", "cmd.exe"), "/c", str(script)],
                        cwd=str(backup), timeout=900)
        code = int(getattr(completed, "returncode", 0) or 0)
    except (OSError, subprocess.SubprocessError) as error:
        restored = _restore(backup, root)
        shutil.rmtree(backup, ignore_errors=True)
        return {"ok": False, "reason": "failed", "message": str(error), "installed": False,
                "restored": restored, "backup": "", "code": code}
    restored = _restore(backup, root)          # the script did it; doing it again is harmless
    if restored:
        shutil.rmtree(backup, ignore_errors=True)
    if code != 0:
        return {"ok": False, "reason": "installer_failed", "message": f"setup.exe returned {code}",
                "installed": False, "restored": restored, "backup": "" if restored else str(backup),
                "code": code}
    return {"ok": True, "reason": "", "message": "", "installed": True, "restored": restored,
            "backup": "" if restored else str(backup), "code": 0}


def apply(state: dict[str, Any], root: Path | str | None = None,
          on_progress: Callable[[int, int | None], None] | None = None,
          opener: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Download the release's installer and hand it to install(), in that order."""
    if not state.get("ok"):
        return {"ok": False, "reason": state.get("reason") or "nothing_to_do",
                "message": state.get("message") or "", "path": "", "size": 0}
    if not state.get("newer"):
        return {"ok": False, "reason": "nothing_to_do", "message": "already on the latest version",
                "path": "", "size": 0}
    asset = state.get("asset") or {}
    if not asset.get("url"):
        return {"ok": False, "reason": "no_asset", "message": "this release has no setup*.exe",
                "path": "", "size": 0}
    root = Path(root) if root else app_root()
    token = _token(root)
    headers = {"Accept": "application/octet-stream", "User-Agent": USER_AGENT,
               "Authorization": f"Bearer {token}"} if token else None
    # a private repository serves its assets through the API, not through the browser link
    url = str(asset.get("api_url") or asset["url"]) if token else str(asset["url"])
    target = Path(tempfile.gettempdir()) / "echo-updates" / (asset.get("name") or "setup.exe")
    got = download(url, target, asset.get("size"), on_progress=on_progress, opener=opener, headers=headers)
    if not got["ok"]:
        return got
    return install(got["path"], root)


# -- what the notch says ------------------------------------------------------
PROBLEMS = {
    "disabled": "التحديث مقفول في الإعدادات.",
    "no_release": "مفيش إصدارات على GitHub لسه.",
    "offline": "مش قادر أوصل لـ GitHub دلوقتي.",
    "rate_limited": "GitHub رفض الطلب دلوقتي (عدد الطلبات كتير).",
    "bad_response": "رد GitHub مش مفهوم.",
    "no_repo": "اسم الريبو في الإعدادات مش مظبوط.",
    "http_error": "GitHub رد بخطأ.",
}


def describe(state: dict[str, Any]) -> str:
    """One short sentence for the notch about a check result."""
    current = state.get("current") or UNKNOWN
    if not state.get("ok"):
        return PROBLEMS.get(str(state.get("reason")), "مش قادر أتأكد من التحديث دلوقتي.")
    if state.get("newer"):
        return f"فيه إصدار جديد ({state.get('latest')})، إنت على {current}."
    return f"إنت على آخر إصدار ({current})."


def describe_install(result: dict[str, Any]) -> str:
    """One short sentence about a download-and-install attempt."""
    if result.get("ok"):
        return "التحديث اتنزّل واتثبّت. echo هيرجع لوحده."
    reason = str(result.get("reason") or "")
    if reason == "unsupported":
        return "التثبيت التلقائي على ويندوز بس. نزّل setup.exe من صفحة الإصدارات وثبّته بإيدك."
    if reason == "nothing_to_do":
        return "مفيش تحديث أعمله."
    if reason == "no_asset":
        return "الإصدار الجديد مفيهوش setup.exe."
    if reason == "size_mismatch":
        return "الملف اللي نزّل ناقص، مسحت الجزء ده."
    if reason == "offline":
        return "التحميل وقف: النت قطع."
    return "التثبيت فشل: " + str(result.get("message") or reason or "مش عارف ليه")
