"""control: every capability echo has on this machine, one file each.

There is no view and no tab. This file is the door: it loads the capability
files as a package, keeps the catalogue they are described in, and runs one
call. Who calls is either the core's hands layer (a reply block from Instinct),
mock, or a test - all three go through the same three checks, so a capability
cannot behave one way for Instinct and another for echo itself.

    control.call("files.list", {"path": "skills"}, guard=guard, via="hands")
    control.tier("files.write", {"path": "/etc/x"}, guard)   -> "confirm"
    control.catalogue()                                     -> the JSON, as it is

``capabilities.json`` beside the manifest is the contract: what each file does,
the parameters, what comes back and whether it is safe or needs his «تأكيد».
The dispatcher checks it against the code in both directions on load, and the
test suite fails if they ever disagree.
"""
from __future__ import annotations

import datetime
import hashlib
import importlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG_NAME = "control.log"
LOG_BYTES = 200 * 1024


def _package():
    """This skill as an importable package, so a capability file can import its neighbours.

    It is imported fresh every time the skill loads, because a skill is meant to
    be updated in place: a cached module would keep the old code until the app
    restarted, and the new files he just dropped in would do nothing.
    """
    name = "echo_control_" + hashlib.sha1(str(HERE).encode("utf-8")).hexdigest()[:8]
    for key in [key for key in sys.modules if key == name or key.startswith(name + ".")]:
        del sys.modules[key]
    spec = importlib.util.spec_from_file_location(
        name, HERE / "__init__.py", submodule_search_locations=[str(HERE)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def create(ctx):
    return Control(ctx)


class Control:
    """The catalogue, and the one way to run something from it."""

    def __init__(self, ctx, folder=None) -> None:
        self.ctx = ctx
        self.folder = Path(folder or HERE)
        self.calls = 0
        package = _package()
        dispatch = importlib.import_module(package.__name__ + ".dispatch")
        self.dispatcher = dispatch.Dispatcher(self.folder, ctx=ctx, logger=self._log)

    # -- what it knows ----------------------------------------------------
    def catalogue(self) -> dict:
        return self.dispatcher.catalogue

    def capabilities(self) -> list:
        return self.dispatcher.ids()

    def summary(self) -> list:
        return self.dispatcher.summary()

    @property
    def problems(self) -> list:
        return list(self.dispatcher.problems)

    # -- the one way in ---------------------------------------------------
    def call(self, cap, params=None, guard=None, via="echo") -> dict:
        """Every driver comes through here: hands, mock, plans, commands, voice."""
        from echo import journal
        self.calls += 1
        params = dict(params or {})
        guard = guard if guard is not None else self.guard()
        inverse = None
        if self.dispatcher.tier(cap, params, guard) != "confirm" or guard.confirmed:
            inverse = self.dispatcher.hook(cap, "_undo", params, guard)   # state before
        result = self.dispatcher.call(cap, params, guard, via=via)
        inverse = result.pop("undo", None) or inverse
        if not result.get("held") and not result.get("unknown") \
                and self.dispatcher.spec(cap).get("tier") != "read":
            ident = journal.Journal(guard.data).record(str(cap), params, bool(result.get("ok")),
                                                       via, inverse)
            if ident:
                result["step"] = ident
        if not result.get("ok") and not result.get("held"):
            result.setdefault("hint", self._hint(cap))
        return result

    def run(self, cap, params=None, via="echo", confirmed=False) -> dict:
        """For a local driver: the same guard and autonomy level a reply gets."""
        from echo import autonomy
        params = dict(params or {})
        notch = getattr(self.ctx, "notch", None)
        if not confirmed and notch is not None and self.tier(cap, params) == "confirm":
            confirmed = autonomy.allows(autonomy.mode_of(notch.settings), str(cap), params,
                                        self.guard())
        return self.call(cap, params, guard=self.guard(confirmed), via=via)

    def preview(self, cap, params=None, guard=None) -> dict:
        """What would happen, in Arabic, without doing it."""
        params = dict(params or {})
        guard = guard if guard is not None else self.guard()
        spec = self.dispatcher.spec(cap)
        if not spec:
            return {"ok": False, "out": f"إمكانية مش معروفة: {cap}"}
        tier = self.dispatcher.tier(cap, params, guard)
        text = self.dispatcher.hook(cap, "_preview", params, guard) or str(spec.get("does"))
        details = " · ".join(f"{k}={' '.join(str(v).split())[:80]}" for k, v in params.items())
        out = f"{text}" + (f" ({details})" if details else "")
        if tier == "confirm":
            out += " — محتاج «تأكيد»"
        return {"ok": True, "out": out, "tier": tier}

    def full(self, cap, params, guard=None) -> str:
        """One step with every value, nothing cut: what a confirmation shows."""
        guard = guard if guard is not None else self.guard()
        note = self.dispatcher.hook(cap, "_preview", dict(params), guard)
        does = str(self.dispatcher.spec(cap).get("does") or cap)
        values = " · ".join(f"{k}={v}" for k, v in params.items())
        return f"{cap} — {note or does}" + (f"\n   {values}" if values else "")

    def pin(self, cap, params) -> dict:
        """«undo» and «repeat» name their step before he confirms, not after."""
        from echo import journal
        params = dict(params or {})
        if cap not in ("history.undo", "history.repeat") or params.get("ident"):
            return params
        book = journal.Journal(self.guard().data)
        row = book.undoable() if cap == "history.undo" else book.repeatable()
        return {**params, "ident": row["id"]} if row else params

    def _hint(self, cap) -> str:
        return {"mouse.py": "تأكد إن الإحداثيات جوه الشاشة (screen.monitors)",
                "keyboard.py": "دوس على البرنامج المطلوب أو ابعت اسمه في window",
                "apps.py": "شوف الأسماء المفتوحة بـ apps.windows",
                "files.py": "اتأكد من المسار بـ files.list",
                "screen.py": "خد screen.find وشوف الكلام اللي باين فعلاً",
                }.get(str(self.dispatcher.spec(cap).get("file")), "راجع القيم وجرب تاني")

    def tier(self, cap, params=None, guard=None) -> str:
        return self.dispatcher.tier(cap, params, guard if guard is not None else self.guard())

    def describe(self, cap, params=None) -> str:
        return self.dispatcher.describe(cap, params)

    def guard(self, confirmed: bool = False):
        """A guard with this notch's folders and the core's own policy."""
        from echo import autonomy
        from echo.guard import Guard
        notch = getattr(self.ctx, "notch", None)
        hands = getattr(notch, "hands", None)
        return Guard(getattr(notch, "root", None), getattr(notch, "data_dir", None),
                     confirmed=confirmed, stop=getattr(hands, "_stop", None),
                     read_only=getattr(hands, "_benign", None), label="control",
                     reach=notch is not None and autonomy.mode_of(notch.settings) != "ask")

    # -- what the notch asks of a skill -----------------------------------
    def state(self, ctx=None) -> dict:
        return {"capabilities": len(self.capabilities()), "calls": self.calls,
                "problems": self.problems}

    def action(self, ctx, ident: str, x: float, y: float) -> bool:
        return False                      # no view, no clicks

    # -- the log ----------------------------------------------------------
    def _log(self, entry: dict) -> None:
        """One line per call, in the data folder, so nothing runs unrecorded."""
        notch = getattr(self.ctx, "notch", None)
        folder = getattr(notch, "data_dir", None)
        if folder is None:
            return
        row = {"at": datetime.datetime.now().isoformat(timespec="seconds")}
        row.update(entry)
        path = Path(folder) / LOG_NAME
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size > LOG_BYTES:
                shutil.copyfile(path, path.with_suffix(".log.1"))
                path.unlink()
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass
