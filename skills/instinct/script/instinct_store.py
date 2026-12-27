"""What the skill keeps on disk, inside echo's data folder.

The session cookie is the whole login, so it is encrypted with Windows' own
DPAPI (only this Windows user on this machine can read it back) and never put
in a settings file. Every write is atomic: a crash cannot leave half a file.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import time
from pathlib import Path


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]

    crypt32 = ctypes.WinDLL("crypt32")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    target = Blob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError("DPAPI refused")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel32.LocalFree(target.data)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(temp, path)


def write_session(path: Path, cookie: str, gated: str = "") -> None:
    raw = json.dumps({"cookie": cookie, "gated": gated}).encode("utf-8")
    scheme = "plain"
    if sys.platform == "win32":
        try:
            raw, scheme = _dpapi(raw, True), "dpapi"
        except OSError:
            pass
    atomic_write(path, json.dumps({"scheme": scheme,
                                   "data": base64.b64encode(raw).decode()}).encode("ascii"))


def read_session(path: Path) -> tuple:
    try:
        box = json.loads(Path(path).read_text(encoding="ascii"))
        raw = base64.b64decode(box["data"])
        if box.get("scheme") == "dpapi":
            raw = _dpapi(raw, False)
        data = json.loads(raw.decode("utf-8"))
        return str(data.get("cookie") or ""), str(data.get("gated") or "")
    except (OSError, ValueError, KeyError, TypeError):
        return "", ""


class Store:
    def __init__(self, data_dir) -> None:
        self.data = Path(data_dir)
        self.folder = self.data / "instinct"
        self.session = self.folder / "session.bin"
        self.profile = self.folder / "login-profile"   # the login window's browser data
        self.outgoing = self.folder / "outgoing"
        self.downloads = self.folder / "downloads"
        self.cache = self.folder / "cache"
        self.history = self.data / "instinct.json"
        self.log_file = self.folder / "log.txt"

    def log(self, text: str) -> None:
        """A short diary for when something goes wrong. Never holds secrets."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if self.log_file.exists() and self.log_file.stat().st_size > 100_000:
                os.replace(self.log_file, self.log_file.with_suffix(".old.txt"))
            with open(self.log_file, "a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
        except OSError:
            pass

    def load(self) -> dict:
        try:
            data = json.loads(self.history.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        try:
            atomic_write(self.history, json.dumps(data, ensure_ascii=False).encode("utf-8"))
        except OSError:
            pass

    def sign_out(self) -> None:
        for path in (self.session, self.history):
            try:
                path.unlink()
            except OSError:
                pass
        # The browser data too, or the next "link" would sign straight back in.
        for folder in (self.profile, self.outgoing, self.downloads, self.cache):
            shutil.rmtree(folder, ignore_errors=True)
