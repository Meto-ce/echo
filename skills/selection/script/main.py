"""Selection: the text you highlighted, turned into an action.

Ctrl+Alt+S (the host sends the "selection" command) grabs what is selected in
whatever window has focus, brings it here, and offers five things to do with it.
The answer goes through the chat skill, so it lands in the conversation like any
other question and keeps its history.
"""
from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

MODULE = "echo_skill_selection_clipboard"

ACTIONS = (
    ("explain", "Explain", "اشرح النص ده ببساطة:\n\n"),
    ("translate", "Translate", "ترجم النص ده للعربي:\n\n"),
    ("summarize", "Summarize", "لخّص النص ده في نقاط قصيرة:\n\n"),
    ("rewrite", "Rewrite", "أعد صياغة النص ده بنفس المعنى وبأسلوب أوضح:\n\n"),
    ("fix", "Fix", "صحّح الأخطاء اللغوية والإملائية في النص ده من غير ما تغيّر المعنى:\n\n"),
)


def _clipboard():
    spec = importlib.util.spec_from_file_location(
        MODULE, Path(__file__).resolve().with_name("clipboard.py"))
    if spec is None or spec.loader is None:
        raise RuntimeError("clipboard.py is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def create(ctx):
    return Selection(ctx)


class Selection:
    def __init__(self, ctx) -> None:
        self.text = ""
        self.status = "Select text anywhere, then press Ctrl+Alt+S"
        self.busy = False
        self._lock = threading.Lock()
        self.clipboard = _clipboard()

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
            taken = self.clipboard.copy_selection()
        except Exception as exc:                       # noqa: BLE001
            taken = ""
            self.status = f"Could not read it: {type(exc).__name__}"
        with self._lock:
            if taken:
                self.text = taken[:4000]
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
        }

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        ident = ident.removeprefix("selection.")
        if ident == "grab":
            self.grab(ctx)
            return True
        if ident == "clear":
            with self._lock:
                self.text = ""
            self.status = "Select text anywhere, then press Ctrl+Alt+S"
            return True
        if ident == "copy":
            if self.text:
                self.clipboard.copy_to_clipboard(self.text)
                self.status = "Copied"
            return True
        for name, _label, prompt in ACTIONS:
            if ident == name:
                self.ask(ctx, prompt)
                return True
        return False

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
