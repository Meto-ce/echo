"""Updates from the project's GitHub releases.

One request tells us whether there is a newer release; the zip attached to it
is what gets installed. Nothing is downloaded until the user asks for it, and
user data is never touched.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
API = "https://api.github.com/repos/{repo}/releases"
OLD_EXE_NAMES = ("EchoNotch.exe", "echonotch.exe")
NUMBER = re.compile(r"^[^\d]{0,4}(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def version_of(text: str) -> tuple[int, int, int]:
    """2.19.0, v2.19.0 and 2.19 all read as (2, 19, 0); anything else is zero."""
    match = NUMBER.match(str(text or "").strip())
    if not match:
        return (0, 0, 0)
    parts = [int(part or 0) for part in match.groups()]
    return (parts[0], parts[1], parts[2])


def newer(candidate: str, current: str) -> bool:
    return version_of(candidate) > version_of(current)


def pick_asset(release: dict) -> dict | None:
    """The zip to install: the app's own first, then any zip, then a setup exe."""
    assets = [a for a in (release.get("assets") or []) if isinstance(a, dict)]
    for wanted in ("echo", "echo"):
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if name.endswith(".zip") and wanted in name:
                return asset
    for asset in assets:
        if str(asset.get("name", "")).lower().endswith(".zip"):
            return asset
    for asset in assets:
        if str(asset.get("name", "")).lower().endswith(".exe"):
            return asset
    return None


class Updater:
    def __init__(self, root, data_dir, repo: str = "Meto-ce/echo") -> None:
        self.root = Path(root)
        self.data = Path(data_dir)
        self.repo = repo or "Meto-ce/echo"
        self.status = ""
        self.latest: dict | None = None
        self.on_found = None          # called once per version the moment one appears
        self.on_checked = None        # called at the end of every check, found or not
        self.cache_hours = 6.0        # how stale a remembered answer may be
        self._notified = ""           # the version already announced, so restarts stay quiet
        self._load_notified()
        self.progress = 0.0
        self.busy = False
        self._thread = None

    # -- what version are we on --------------------------------------------
    @property
    def current(self) -> str:
        try:
            return (self.root / "VERSION").read_text(encoding="utf-8").strip() or "0.0.0"
        except OSError:
            return "0.0.0"

    @property
    def available(self) -> bool:
        return bool(self.latest and newer(self.latest.get("version", ""), self.current))

    # -- checking ----------------------------------------------------------
    def check(self, quiet: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        self.status = "Checking" if not quiet else ""
        self._thread = threading.Thread(target=self._check_worker, args=(quiet,),
                                        name="echo-update", daemon=True)
        self._thread.start()

    def _check_worker(self, quiet: bool) -> None:
        try:
            request = urllib.request.Request(
                API.format(repo=self.repo),
                headers={"Accept": "application/vnd.github+json",
                         "User-Agent": "echo/" + self.current})
            with urllib.request.urlopen(request, timeout=20) as answer:
                releases = json.loads(answer.read().decode("utf-8", "replace"))
            best = None
            for release in releases if isinstance(releases, list) else []:
                if release.get("draft") or release.get("prerelease"):
                    continue
                tag = str(release.get("tag_name") or release.get("name") or "")
                if best is None or newer(tag, best.get("version", "")):
                    best = {"version": tag, "notes": str(release.get("body") or "")[:2000],
                            "url": release.get("html_url", ""), "asset": pick_asset(release)}
            self.latest = best
            if best and newer(best["version"], self.current):
                self.status = f"{best['version']} available"
            else:
                self.status = "Up to date"
            self._remember()
            if self.available:
                self._announce()
        except Exception as exc:  # noqa: BLE001 - no network is not an error to shout about
            self.status = "" if quiet else f"Check failed: {type(exc).__name__}"
        finally:
            self.busy = False
            hook = getattr(self, "on_checked", None)
            if callable(hook):
                try:
                    hook(self.status, self.available)
                except Exception:                  # noqa: BLE001 - a check must not crash
                    pass

    # -- a quiet look every few hours --------------------------------------
    def auto_check(self) -> None:
        stamp = self.data / "updates.json"
        try:
            seen = json.loads(stamp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            seen = {}
        if isinstance(seen, dict):
            self._notified = str(seen.get("notified") or self._notified)
        if isinstance(seen, dict) and time.time() - float(seen.get("checked", 0)) < self.cache_hours * 3600:
            self.latest = seen.get("latest") or None
            self.status = (f"{self.latest['version']} available"
                           if self.available else "Up to date")
            if self.available:
                self._announce()
            return
        self.check(quiet=True)

    def _load_notified(self) -> None:
        try:
            seen = json.loads((self.data / "updates.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(seen, dict):
            self._notified = str(seen.get("notified") or "")

    def _announce(self) -> None:
        """Say it once per version: the same release must not ring on every check."""
        version = str((self.latest or {}).get("version") or "")
        if not version or version == self._notified or not self.available:
            return
        self._notified = version
        self._remember()
        hook = getattr(self, "on_found", None)
        if callable(hook):
            try:
                hook(dict(self.latest or {}))
            except Exception:                          # noqa: BLE001 - never break a check
                pass

    def _remember(self) -> None:
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            (self.data / "updates.json").write_text(json.dumps(
                {"checked": time.time(), "latest": self.latest,
                 "notified": self._notified}, ensure_ascii=False),
                encoding="utf-8")
        except OSError:
            pass

    # -- installing --------------------------------------------------------
    def install(self) -> bool:
        if not self.available or self.busy or self._thread and self._thread.is_alive():
            return False
        asset = (self.latest or {}).get("asset")
        if not asset:
            self.status = "No download in that release"
            return False
        self.busy = True
        self.status = "Downloading"
        threading.Thread(target=self._install_worker, args=(asset,),
                         name="echo-update-install", daemon=True).start()
        return True

    def _install_worker(self, asset: dict) -> None:
        tag = str((self.latest or {}).get("version", "new")).replace("/", "-")
        folder = self.data / "updates"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            archive = folder / f"{tag}.zip"
            self._download(str(asset.get("browser_download_url", "")), archive)
            unpacked = folder / tag
            if unpacked.exists():
                _rmtree(unpacked)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(unpacked)
            source = _single_root(unpacked)
            exe = next((item.name for item in source.glob("*.exe")), "echo.exe")
            script = folder / "apply.cmd"
            script.write_text(_apply_script(source, self.root, exe), encoding="utf-8")
            self.status = "Restarting"
            subprocess.Popen(["cmd", "/c", str(script)], creationflags=NO_WINDOW | 0x00000008,
                             close_fds=True)
            self.busy = False
            self._quit()
        except Exception as exc:  # noqa: BLE001
            self.status = f"Install failed: {type(exc).__name__}"
            self.busy = False

    def _download(self, url: str, target: Path) -> None:
        request = urllib.request.Request(url, headers={"User-Agent": "echo/" + self.current})
        with urllib.request.urlopen(request, timeout=120) as source, open(target, "wb") as out:
            total = int(source.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = source.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                self.progress = (done / total) if total else 0.0
                if total:
                    self.status = f"Downloading {int(self.progress * 100)}%"

    def _quit(self) -> None:
        hook = getattr(self, "on_ready", None)
        if callable(hook):
            hook()


def _single_root(folder: Path) -> Path:
    """A zip that holds one folder should install that folder's contents."""
    entries = [entry for entry in folder.iterdir() if entry.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return folder


def _rmtree(path: Path) -> None:
    import shutil
    shutil.rmtree(path, ignore_errors=True)


def _apply_script(source: Path, root: Path, exe: str = "echo.exe") -> str:
    """A cmd file that waits for this process to exit, then copies over it.

    An exe left behind by an older name is removed too, so the folder, the
    shortcut and the autostart entry cannot keep starting a build nobody runs.
    """
    root_text = str(root).rstrip(chr(92))
    stale = "".join(
        f'if exist "{root_text}\\{name}" del "{root_text}\\{name}"\r\n'
        for name in OLD_EXE_NAMES if name.lower() != exe.lower())
    return (
        "@echo off\r\n"
        "timeout /t 2 /nobreak >nul\r\n"
        f'robocopy "{source}" "{root}" /E /XF apply.cmd /XD data /NFL /NDL /NJH /NJS >nul\r\n'
        + stale
        + f'start "" "{root_text}\\{exe}"\r\n'
        'del "%~f0"\r\n'
    )
