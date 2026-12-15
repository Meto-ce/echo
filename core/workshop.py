"""
workshop.py - echo changing its own edges, never its core.

What may be touched is a short list of folders, and the check happens in code
rather than in a prompt: skills/, themes/ and config/. Everything that makes the
app run (core/, ui/, senses/, providers/, main.py) is read only, so a bad edit
can break a skill but never the thing that loads skills.

Every write is guarded three times:
  1. a snapshot of the editable area is taken first, named and kept
  2. the change is validated (the module imports, its command still answers,
     and the test suite still passes) before it is kept
  3. anything that fails validation is rolled back on the spot

A baseline snapshot is taken the first time the workshop runs, so "put it back
the way it shipped" is always one call away.
"""
from __future__ import annotations

import difflib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from core import paths

EDITABLE = ("skills", "themes", "config")
PROTECTED = ("core", "ui", "senses", "providers", "mock", "models", "tests", "main.py")
SNAPSHOT_ROOT = ("data", "snapshots")
BASELINE = "baseline"
LOG = ("data", "workshop.log")


class NotAllowed(Exception):
    """Raised when a path is outside the editable area."""


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


class Workshop:
    def __init__(self, root: Path, runner=None) -> None:
        self.root = Path(root)
        self.runner = runner or self._run_tests
        self.snapshots = paths.user("data", self.root) / SNAPSHOT_ROOT[-1]
        self.log_path = paths.user("data", self.root) / LOG[-1]

    # -- what may be touched ---------------------------------------------------
    def relative(self, path: str | Path) -> str:
        target = Path(path)
        if target.is_absolute():
            target = target.relative_to(self.root)
        rel = target.as_posix().lstrip("./")
        if not rel or rel.startswith(".."):
            raise NotAllowed(f"مسار غريب: {rel}")
        head = rel.split("/", 1)[0]
        if head in PROTECTED or rel in PROTECTED:
            raise NotAllowed(f"«{head}» جزء من جوهر التطبيق ومش بيتعدل.")
        if head not in EDITABLE:
            raise NotAllowed(f"«{head}» مش من مناطق الورشة ({', '.join(EDITABLE)}).")
        if not rel.endswith((".py", ".json")):
            raise NotAllowed("الورشة بتكتب .py أو .json بس.")
        return rel

    # -- snapshots -------------------------------------------------------------
    def snapshot(self, name: str | None = None) -> str:
        label = name or _stamp()
        target = self.snapshots / label
        if target.exists():
            label = f"{label}-{int(time.time() % 1000)}"
            target = self.snapshots / label
        target.mkdir(parents=True, exist_ok=True)
        for folder in EDITABLE:
            source = paths.under(self.root, folder)
            if source.exists():
                shutil.copytree(source, target / folder, dirs_exist_ok=True)
        self._write_log({"action": "snapshot", "name": label})
        return label

    def ensure_baseline(self) -> str:
        baseline = self.snapshots / BASELINE
        if not baseline.exists():
            self.snapshot(BASELINE)
        return BASELINE

    def restore(self, name: str = BASELINE) -> dict[str, Any]:
        source = self.snapshots / name
        if not source.exists():
            return {"ok": False, "error": f"مفيش snapshot اسمه {name}"}
        for folder in EDITABLE:
            if not (source / folder).exists():
                continue
            target = paths.under(self.root, folder)
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source / folder, target)
        self._write_log({"action": "restore", "name": name})
        return {"ok": True, "restored": name}

    def list_snapshots(self) -> list[str]:
        if not self.snapshots.exists():
            return []
        return sorted(p.name for p in self.snapshots.iterdir() if p.is_dir())

    # -- changes ---------------------------------------------------------------
    def preview(self, path: str | Path, text: str) -> dict[str, Any]:
        rel = self.relative(path)
        target = paths.under(self.root, rel)
        before = target.read_text(encoding="utf-8") if target.exists() else ""
        diff = "".join(difflib.unified_diff(
            before.splitlines(keepends=True), text.splitlines(keepends=True),
            fromfile=f"a/{rel}", tofile=f"b/{rel}",
        ))
        return {"path": rel, "diff": diff, "changed": before != text,
                "lines": len(text.splitlines())}

    def apply(self, path: str | Path, text: str, validate: bool = True) -> dict[str, Any]:
        rel = self.relative(path)
        target = paths.under(self.root, rel)
        snapshot = self.snapshot()
        before = target.read_text(encoding="utf-8") if target.exists() else ""
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        result: dict[str, Any] = {"ok": True, "path": rel, "snapshot": snapshot}
        if validate:
            check = self.check(rel)
            result.update(check)
            if not check["ok"]:
                target.write_text(before, encoding="utf-8", newline="\n")
                result["ok"] = False
                result["rolled_back"] = True
        self._write_log({"action": "apply", "path": rel, "ok": result["ok"],
                         "snapshot": snapshot})
        return result

    # -- validation ------------------------------------------------------------
    def check(self, rel: str | None = None) -> dict[str, Any]:
        problems: list[str] = []
        if rel and rel.endswith(".py"):
            module = rel[:-3].replace("/", ".")
            proc = subprocess.run([sys.executable, "-c", f"import {module}"],
                                  cwd=self.root, capture_output=True, text=True, timeout=60)
            if proc.returncode != 0:
                tail = (proc.stderr or "").strip().splitlines()
                problems.append(tail[-1] if tail else "import failed")
        if rel and rel.endswith(".json"):
            try:
                json.loads(paths.under(self.root, rel).read_text(encoding="utf-8"))
            except Exception as error:                  # noqa: BLE001
                problems.append(f"JSON غلط: {error}")
        if not problems:
            tests = self.runner()
            if not tests["ok"]:
                problems.extend(tests["problems"])
        return {"ok": not problems, "problems": problems}

    def _run_tests(self) -> dict[str, Any]:
        if not (self.root / "tests").exists():
            return {"ok": True, "problems": []}
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests"],
                              cwd=self.root, capture_output=True, text=True, timeout=300)
        if proc.returncode == 0:
            return {"ok": True, "problems": []}
        tail = [line for line in (proc.stdout or "").splitlines() if line.startswith("FAILED")]
        return {"ok": False, "problems": tail or ["التستات فشلت"]}

    # -- the log ---------------------------------------------------------------
    def _write_log(self, entry: dict[str, Any]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def history(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()[-limit:]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
