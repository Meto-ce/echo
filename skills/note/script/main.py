"""Notes skill.

There is no text box in the notch, so notes come from the clipboard: copy
anything, open the notch, press "Grab clipboard". The file stays a plain text
file you can edit in any editor, and "Open file" opens it.
"""
from __future__ import annotations

import datetime
import sys

MAX_LINES = 4


def create(ctx):
    return Skill(ctx)


class Skill:
    def __init__(self, ctx) -> None:
        self.path = ctx.notch.data_dir / "notes.txt"

    def _read(self) -> list:
        try:
            return [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError:
            return []

    def _append(self, text: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = text[:2000]
        stamp = datetime.datetime.now().strftime("%H:%M")
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] {text.strip()}\n")

    def state(self, ctx) -> dict:
        lines = self._read()
        shown = lines[-MAX_LINES:]
        return {
            "lines": [{"index": str(i + 1), "text": line[:64]} for i, line in enumerate(shown)],
            "empty": [] if lines else ["Copy something, then press Grab clipboard."],
            "hint": f"{len(lines)} saved \u00b7 {self.path}",
        }

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("note.")
        if ident in ("add", "write"):
            value = ctx.notch.field_text("input:note.write", "").strip()
            if not value:
                return True
            self._append(value)
            ctx.notch.set_field_text("input:note.write", "")
            ctx.notch.begin_typing("input:note.write")
            ctx.badge("note", "note")
            return True
        if ident == "grab":
            text = _clipboard_text()
            if text.strip():
                ctx.badge("note", "note")
                self._append(text.replace("\r", " ").replace("\n", " "))
            return True
        if ident == "open":
            try:
                import os
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.touch(exist_ok=True)
                os.startfile(str(self.path))
            except (OSError, AttributeError):
                pass
            return True
        return False


def _clipboard_text() -> str:
    if not sys.platform.startswith("win"):
        return ""
    try:
        import ctypes
        from ctypes import wintypes as wt
        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        # Handles are pointer sized. ctypes assumes a 32-bit int unless told, which
        # cut them in half on 64-bit Windows and made "Grab clipboard" fail.
        user32.GetClipboardData.restype = wt.HANDLE
        user32.OpenClipboard.argtypes = [wt.HWND]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [wt.HANDLE]
        kernel32.GlobalUnlock.argtypes = [wt.HANDLE]
        if not user32.OpenClipboard(None):
            return ""
        try:
            handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
            if not handle:
                return ""
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                return ""
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except (OSError, AttributeError, ValueError):
        return ""
