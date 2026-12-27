"""Selection: the text you highlighted, turned into an action.

Ctrl+Alt+S (the host sends the "selection" command) grabs what is selected in
whatever window has focus and brings it here. The top row asks the chat skill;
the tools under it work on the spot, offline, and put their result on the
clipboard.
"""
from __future__ import annotations

import importlib.util
import re
import threading
import urllib.parse
import webbrowser
from pathlib import Path

from echo.ui import UI, wrap

MODULE = "echo_skill_selection_clipboard"
KEEP = 8

ACTIONS = (
    ("explain", "Explain", "اشرح النص ده ببساطة:\n\n"),
    ("translate", "Translate", "ترجم النص ده للعربي:\n\n"),
    ("summarize", "Summarize", "لخّص النص ده في نقاط قصيرة:\n\n"),
    ("rewrite", "Rewrite", "أعد صياغة النص ده بنفس المعنى وبأسلوب أوضح:\n\n"),
    ("fix", "Fix", "صحّح الأخطاء اللغوية والإملائية في النص ده من غير ما تغيّر المعنى:\n\n"),
)
ENGLISH = "Translate this into English:\n\n"
TOOLS = (("upper", "UPPER"), ("lower", "lower"), ("title", "Title Case"), ("tidy", "Tidy spaces"))


def _clipboard():
    spec = importlib.util.spec_from_file_location(
        MODULE, Path(__file__).resolve().with_name("clipboard.py"))
    if spec is None or spec.loader is None:
        raise RuntimeError("clipboard.py is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tidy(text: str) -> str:
    """Single spaces, no trailing ones, at most one blank line in a row."""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def create(ctx):
    return Selection(ctx)


class Selection:
    HINT = "Select text anywhere, then press Ctrl+Alt+S"

    def __init__(self, ctx) -> None:
        self.text = ""
        self.status = self.HINT
        self.busy = False
        self.recent = []             # earlier selections, newest first
        self.scroll = 0
        self._lock = threading.Lock()
        self.clipboard = _clipboard()

    def _setting(self, ctx, key: str, fallback):
        try:
            return ctx.skill_settings("selection").get(
                key, ctx.skill_defaults("selection").get(key, fallback))
        except Exception:                              # noqa: BLE001
            return fallback

    # -- grabbing ----------------------------------------------------------
    def grab(self, ctx) -> None:
        """Read the selection in the background: the hotkey must answer at once."""
        if self.busy:
            return
        self.busy = True
        self.status = "Reading the selection"
        threading.Thread(target=self._grab_worker, args=(ctx,), name="echo-selection",
                         daemon=True).start()

    def _grab_worker(self, ctx) -> None:
        try:
            taken = self.clipboard.copy_selection(
                restore=bool(self._setting(ctx, "restore_clipboard", True)))
        except Exception as exc:                       # noqa: BLE001
            taken = ""
            self.status = f"Could not read it: {type(exc).__name__}"
        with self._lock:
            if taken:
                if self.text and self.text != taken[:4000]:
                    self.recent = ([self.text] + [t for t in self.recent if t != self.text])[:KEEP]
                self.text = taken[:4000]
                self.scroll = 0
                self.status = f"{len(taken)} characters"
            elif not self.status.startswith("Could not"):
                self.status = "No text was selected"
        self.busy = False
        # Only now: the copy has to happen while the other app still has focus.
        ctx.open_skill("selection")
        ctx.notch.pinned = True
        ctx.notch.set_open(True)

    # -- the view ----------------------------------------------------------
    def state(self, ctx) -> dict:
        with self._lock:
            text = self.text
        preview = text if len(text) <= 700 else text[:700] + " ..."
        return {
            "preview": preview or "Nothing yet.",
            "status": self.status,
            "actions": [{"id": name, "label": label} for name, label, _ in ACTIONS],
            "has_text": bool(text),
            "words": len(text.split()),
            "characters": len(text),
            "lines": len(text.splitlines()),
        }

    def draw(self, ctx, canvas, box) -> bool:
        ui = UI(ctx, canvas, "selection")
        data = self.state(ctx)
        x, y, w, h = box.x, box.y, box.w, box.h
        actions = [("grab", "Read", "selection", "soft")]
        if data["has_text"]:
            actions += [("copy", "Copy", "copy", "soft"), ("clear", "Clear", "close", "soft")]
        top = ui.header(box, "selection", "Selection", data["status"], actions)

        if not data["has_text"]:
            space = 34 if self.recent else 0
            ui.empty(x, top, w, max(90.0, y + h - top - space), "selection",
                     "Highlight text in any app", "Then press Ctrl+Alt+S, or the Read button")
            if self.recent:
                ui.button("restore", x, y + h - 24, 150, 22, "Bring back the last one", "reset",
                          size=9.5)
            return True

        # the text itself, scrollable with the wheel
        ui.card(x, top, w, 80, radius=10)
        lines = wrap(self.text, w - 24, 11)
        self.scroll = max(0, min(self.scroll, max(0, len(lines) - 4)))
        for row, line in enumerate(lines[self.scroll:self.scroll + 4]):
            canvas.text(line, x + 12, top + 8 + row * 16, w - 24, 16, 11, ui.text_color)
        if len(lines) > 4:
            span = 64.0 * 4 / len(lines)
            at = top + 8 + (64.0 - span) * self.scroll / (len(lines) - 4)
            canvas.rrect(x + w - 6, at, 3, span, 1.5, ui.muted)

        row_y = top + 86
        ui.caption(f"{data['words']} words \u00b7 {data['characters']} characters "
                   f"\u00b7 {data['lines']} line{'s' if data['lines'] != 1 else ''}", x, row_y, w)

        row_y += 18
        ui.label("Ask", x, row_y + 6, 40, 16, 9.5, ui.muted, "left", True)
        items = [(name, label) for name, label, _ in ACTIONS]
        items.insert(2, ("english", "To English"))
        each = (w - 40 - (len(items) - 1) * 5) / len(items)
        for index, (name, label) in enumerate(items):
            label = "To Arabic" if name == "translate" else label
            ui.button(name, x + 40 + index * (each + 5), row_y, each, 28, label,
                      kind="primary" if name == "explain" else "soft", size=9.5)

        row_y += 34
        ui.label("Tools", x, row_y + 4, 40, 16, 9.5, ui.muted, "left", True)
        ui.chips(x + 40, row_y, [(f"tool:{key}", label, False) for key, label in TOOLS]
                 + [("note", "Save to Notes", False), ("search", "Search the web", False)],
                 h=24, size=9.5, limit=w - 40)
        return True

    def height(self, ctx, width: float) -> float:
        return 38 + 86 + 18 + 34 + 28 if self.text else 0

    def wheel(self, ctx, direction: int) -> bool:
        if not self.text:
            return False
        self.scroll = max(0, self.scroll - direction)
        return True

    # -- input ---------------------------------------------------------------
    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("selection.")
        if ident == "grab":
            ctx.close()                      # the other app needs the focus back
            self.grab(ctx)
            return True
        if ident == "clear":
            with self._lock:
                if self.text:
                    self.recent = ([self.text] + self.recent)[:KEEP]
                self.text = ""
            self.status = self.HINT
            return True
        if ident == "restore":
            with self._lock:
                if self.recent:
                    self.text = self.recent.pop(0)
                    self.status = f"{len(self.text)} characters"
            return True
        if ident == "copy":
            self._copy(self.text, "Copied")
            return True
        if ident.startswith("tool:"):
            return self._tool(ident.split(":", 1)[1])
        if ident == "note":
            self._save_note(ctx)
            return True
        if ident == "search":
            if self.text:
                query = urllib.parse.quote_plus(" ".join(self.text.split())[:300])
                webbrowser.open("https://www.google.com/search?q=" + query)
            return True
        if ident == "english":
            self.ask(ctx, ENGLISH)
            return True
        for name, _label, prompt in ACTIONS:
            if ident == name:
                self.ask(ctx, prompt)
                return True
        return False

    def _copy(self, text: str, said: str) -> None:
        if text:
            self.clipboard.copy_to_clipboard(text)
            self.status = said

    def _tool(self, name: str) -> bool:
        change = {"upper": str.upper, "lower": str.lower, "title": str.title, "tidy": tidy}.get(name)
        if change is None:
            return False
        if self.text:
            with self._lock:
                self.text = change(self.text)
            self._copy(self.text, "Changed and copied")
        return True

    def _save_note(self, ctx) -> None:
        notes = ctx.skill("note")
        if notes is None or not hasattr(notes, "_append"):
            self.status = "The notes skill is off"
        elif self.text:
            notes._append(self.text)
            self.status = "Saved to Notes"

    def ask(self, ctx, prompt: str) -> None:
        with self._lock:
            text = self.text
        if not text:
            self.status = "No text was selected"
            return
        chat = ctx.skill("chat")
        if chat is None or not hasattr(chat, "send"):
            self.status = "The chat skill is off"
            return
        ctx.open_skill("chat")
        chat.send(ctx, prompt + text)
