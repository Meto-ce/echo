"""Notes: quick lines, to-dos and pinned reminders.

Everything lives in a plain text file you can edit in any editor. A line is
``[12:30] text``; a pinned one carries a star after the time and a finished one
a tick. The clipboard button saves whatever you last copied.
"""
from __future__ import annotations

import datetime
import os
import re
import sys

from echo import apps
from echo.canvas import fade
from echo.ui import UI, Note, fit
from echo.view import Box

PINNED = "\u2605 "
DONE = "\u2713 "
LINE = re.compile(r"^(\[[^\]]{1,20}\] )?(.*)$", re.S)
FILTERS = (("all", "All"), ("open", "To do"), ("done", "Done"))
PER_PAGE = 4
FIELD = "input:note.write"


def create(ctx):
    return Skill(ctx)


def parse(line: str) -> dict:
    stamp, body = LINE.match(line).groups()
    stamp = (stamp or "").strip()[1:-1]
    pinned = body.startswith(PINNED)
    if pinned:
        body = body[len(PINNED):]
    done = body.startswith(DONE)
    if done:
        body = body[len(DONE):]
    return {"stamp": stamp, "text": body, "pinned": pinned, "done": done}


def compose(note: dict) -> str:
    stamp = f"[{note['stamp']}] " if note["stamp"] else ""
    return stamp + (PINNED if note["pinned"] else "") + (DONE if note["done"] else "") + note["text"]


class Skill:
    def __init__(self, ctx) -> None:
        self.path = ctx.notch.data_dir / "notes.txt"
        self.filter = "all"
        self.page = 0
        self.message = Note()
        self.deleted = None          # (line number, text), for one undo
        self._cache = (None, [])

    # -- the file -------------------------------------------------------------
    def _read(self) -> list:
        try:
            info = self.path.stat()
            key = (info.st_mtime_ns, info.st_size)
            if key != self._cache[0]:
                text = self.path.read_text(encoding="utf-8-sig", errors="replace")
                self._cache = (key, [line for line in text.splitlines() if line.strip()])
            return list(self._cache[1])
        except OSError:
            return []

    def _write(self, lines: list) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            self.message.say("The notes file is locked")
        self._cache = (None, [])

    def _append(self, text: str) -> None:
        text = " ".join(text[:2000].split())
        if not text:
            return
        stamp = datetime.datetime.now().strftime("%H:%M")
        self._write(self._read() + [compose({"stamp": stamp, "text": text,
                                             "pinned": False, "done": False})])
        self.page = 0

    def _visible(self) -> list:
        notes = [dict(parse(line), number=number) for number, line in enumerate(self._read())]
        if self.filter == "open":
            notes = [n for n in notes if not n["done"]]
        elif self.filter == "done":
            notes = [n for n in notes if n["done"]]
        # pinned first, then newest first
        notes.sort(key=lambda n: (not n["pinned"], -n["number"]))
        return notes

    def state(self, ctx) -> dict:
        notes = self._visible()
        pages = max(1, (len(notes) + PER_PAGE - 1) // PER_PAGE)
        self.page = max(0, min(self.page, pages - 1))
        everything = [parse(line) for line in self._read()]
        return {"notes": notes[self.page * PER_PAGE:(self.page + 1) * PER_PAGE],
                "pages": pages, "page": self.page, "total": len(everything),
                "todo": sum(not n["done"] for n in everything)}

    # -- drawing -----------------------------------------------------------------
    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "note")
        data = self.state(ctx)
        x, y, w, h = box.x, box.y, box.w, box.h
        total = data["total"]
        subtitle = f"{total} saved \u00b7 {data['todo']} to do" if total else "Plain text, yours to keep"
        top = ui.header(box, "note", "Notes", subtitle,
                        (("grab", "Paste", "paste", "soft"), ("open", "Open file", "external", "soft")))

        ctx.notch.input_widget(canvas, Box(x, top, w - 58, 30), FIELD,
                               "Write a note and press Enter", 11.5)
        ui.button("add", x + w - 52, top, 52, 30, "Add", kind="primary")
        row_y = top + 36
        ui.chips(x, row_y, [(f"filter:{key}", label, key == self.filter)
                            for key, label in FILTERS], h=20, size=9)
        ui.pager(x + w, row_y, data["page"], data["pages"])
        row_y += 26

        if not data["notes"]:
            ui.empty(x, row_y, w, max(70.0, y + h - row_y - 18), "note",
                     "Nothing here yet" if self.filter == "all" else "No notes in this list",
                     "Type above, or copy something and press Paste")
        for note in data["notes"]:
            number = note["number"]
            ui.card(x, row_y, w, 28, radius=8)
            centre = row_y + 14
            if note["done"]:
                canvas.circle(x + 15, centre, 7.5, ui.success)
                ui.icon("check", x + 15, centre, 10, "#ffffffff")
            else:
                canvas.ring(x + 15, centre, 7, fade(ui.muted, 0.8), 1.5)
            ui.hit(f"done:{number}", x + 4, row_y + 3, 22, 22)
            text_x = x + 30
            room = w - 30 - 82 - 44
            colour = ui.muted if note["done"] else ui.text_color
            ui.label(note["text"], text_x, row_y + 5, room, 18, 11.5, colour)
            ui.label(note["stamp"], x + w - 126, row_y + 7, 40, 14, 9, ui.muted, "right")
            pin_hot = ui.hot(f"pin:{number}")
            ui.button(f"pin:{number}", x + w - 80, row_y + 3, 24, 22, icon="pin",
                      kind="ghost" if not note["pinned"] else "soft")
            if note["pinned"] and not pin_hot:
                ui.icon("pin", x + w - 68, centre, 13, ui.accent)
            ui.button(f"copy:{number}", x + w - 54, row_y + 3, 24, 22, icon="copy", kind="ghost")
            ui.button(f"delete:{number}", x + w - 28, row_y + 3, 24, 22, icon="trash", kind="ghost")
            row_y += 32

        if self.deleted is not None:
            ui.caption("Note deleted", x, y + h - 14, 90)
            ui.button("undo", x + 82, y + h - 16, 44, 18, "Undo", size=9)
        elif self.message.text:
            ui.label(self.message.text, x, y + h - 14, w, 14, 9.5, ui.accent)
        return True

    def height(self, ctx, width: float) -> float:
        return 38 + 36 + 26 + PER_PAGE * 32 + 16

    # -- input ----------------------------------------------------------------------
    def wheel(self, ctx, direction: int) -> bool:
        pages = self.state(ctx)["pages"]
        if pages <= 1:
            return False
        self.page = max(0, min(pages - 1, self.page - direction))
        return True

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("note.")
        verb, _, argument = ident.partition(":")
        if verb in ("add", "write"):
            value = ctx.notch.field_text(FIELD, "").strip()
            if not value:
                return True
            self._append(value)
            ctx.notch.set_field_text(FIELD, "")
            ctx.notch.begin_typing(FIELD)
            ctx.badge("note", "note")
        elif verb == "grab":
            text = _clipboard_text()
            if text.strip():
                self._append(text)
                ctx.badge("note", "note")
                self.message.say("Saved from the clipboard")
            else:
                self.message.say("The clipboard has no text")
        elif verb == "open":
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.touch(exist_ok=True)
                os.startfile(str(self.path))
            except (OSError, AttributeError):
                self.message.say(str(self.path))
        elif verb == "filter" and argument in dict(FILTERS):
            self.filter, self.page = argument, 0
        elif verb == "page":
            self.page += 1 if argument == "1" else -1
        elif verb == "undo" and self.deleted is not None:
            lines = self._read()
            number, line = self.deleted
            lines.insert(min(number, len(lines)), line)
            self._write(lines)
            self.deleted = None
        elif verb in ("done", "pin", "delete", "copy") and argument.isdigit():
            lines = self._read()
            number = int(argument)
            if not 0 <= number < len(lines):
                return True
            if verb == "delete":
                self.deleted = (number, lines.pop(number))
                self._write(lines)
                return True
            note = parse(lines[number])
            if verb == "copy":
                if apps._set_clipboard(note["text"]):
                    self.message.say("Copied")
            else:
                key = "done" if verb == "done" else "pinned"
                note[key] = not note[key]
                lines[number] = compose(note)
                self._write(lines)
            self.deleted = None
        else:
            return False
        return True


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
