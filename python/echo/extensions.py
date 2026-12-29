"""Abilities added after install: one folder each, run in a process of its own.

    data/capabilities/<name>/capability.json   what it does
    data/capabilities/<name>/main.py           def run(params): ... -> str | dict

They live in the data folder, so the control skill and its contract never have
to change and an update never wipes them. A crash or a hang ends that process
only. A process is not a security sandbox: an extension can do what his account
can, so it asks before running until he trusts that exact code.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
RESERVED = frozenset({"con", "prn", "aux", "nul"} | {f"{p}{n}" for p in ("com", "lpt") for n in range(10)})
MAX_CODE = 100_000
MARK = "ECHO_RESULT:"
RUNNER = """import json, runpy, sys
space = runpy.run_path(sys.argv[1])
with open(sys.argv[2], encoding="utf-8") as handle:
    params = json.load(handle)
out = space["run"](params)
if not isinstance(out, dict):
    out = {"ok": True, "out": "" if out is None else str(out)}
print("\\n" + "ECHO_RESULT:" + json.dumps(out, ensure_ascii=False, default=str))
"""


class Extensions:
    def __init__(self, data_dir) -> None:
        self.folder = Path(data_dir) / "capabilities"
        self.trust_file = Path(data_dir) / "hands.trust.json"

    def _home(self, name) -> Path | None:
        text = str(name or "")
        return self.folder / text if NAME.match(text) and text not in RESERVED else None

    def code(self, name) -> str | None:
        home = self._home(name)
        try:
            return (home / "main.py").read_text(encoding="utf-8") if home else None
        except OSError:
            return None

    def create(self, name, does, code) -> Path:
        home = self._home(name)
        if home is None:
            raise ValueError("الاسم: حروف إنجليزي صغيرة وأرقام و _ فقط")
        body = str(code or "")
        if len(body) > MAX_CODE:
            raise ValueError("الكود كبير قوي")
        compile(body, f"{name}/main.py", "exec")            # a typo fails now, not later
        if not re.search(r"^def run\(", body, re.MULTILINE):
            raise ValueError("الكود لازم فيه def run(params)")
        home.mkdir(parents=True, exist_ok=True)
        (home / "main.py").write_text(body, encoding="utf-8")
        (home / "capability.json").write_text(
            json.dumps({"name": name, "does": " ".join(str(does or "").split())[:200]},
                       ensure_ascii=False), encoding="utf-8")
        return home

    def all(self) -> list:
        if not self.folder.is_dir():
            return []
        rows = []
        for home in sorted(self.folder.iterdir()):
            if self.code(home.name) is None:
                continue
            try:
                does = str(json.loads((home / "capability.json").read_text(encoding="utf-8"))["does"])
            except (OSError, ValueError, KeyError, TypeError):
                does = ""
            rows.append({"name": home.name, "does": does, "trusted": self.trusted(home.name)})
        return rows

    def _digest(self, name) -> str:
        code = self.code(name)
        return "" if code is None else hashlib.sha256(code.encode("utf-8")).hexdigest()

    def _trust(self) -> dict:
        try:
            data = json.loads(self.trust_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def trusted(self, name) -> bool:
        digest = self._digest(name)
        return bool(digest) and self._trust().get(str(name)) == digest

    def set_trust(self, name, on: bool) -> None:
        """His click, never a step's: there is no capability that calls this."""
        data = self._trust()
        data.pop(str(name), None)
        if on and self._digest(name):
            data[str(name)] = self._digest(name)
        self.trust_file.parent.mkdir(parents=True, exist_ok=True)
        self.trust_file.write_text(json.dumps(data), encoding="utf-8")

    def remove(self, name) -> bool:
        home = self._home(name)
        if home is None or not home.is_dir():
            return False
        self.set_trust(name, False)
        shutil.rmtree(home)
        return True

    def run(self, name, params, guard, timeout=120) -> dict:
        if self.code(name) is None:
            return {"ok": False, "out": f"مفيش إضافة بالاسم ده: {name}"}
        python = guard.python()
        if not python:
            return {"ok": False, "out": "مفيش Python على الجهاز"}
        home = self._home(name)
        with tempfile.TemporaryDirectory(prefix="echo-ext-") as temp:
            runner, given = Path(temp) / "runner.py", Path(temp) / "params.json"
            runner.write_text(RUNNER, encoding="utf-8")
            given.write_text(json.dumps(params or {}, ensure_ascii=False), encoding="utf-8")
            result = guard.spawn(argv=[*python, "-B", "-u", str(runner), str(home / "main.py"), str(given)],
                                 cwd=home, timeout=timeout)
        text = str(result.get("out") or "")
        printed, found, tail = text.rpartition(MARK)
        if found and result.get("ok"):
            line, _, rest = tail.partition("\n")
            try:
                answer = json.loads(line)
                out = "\n".join(p for p in (printed.strip(), str(answer.get("out") or ""), rest.strip()) if p)
                return {"ok": bool(answer.get("ok", True)), "out": out}
            except (ValueError, AttributeError):
                pass
        return {"ok": False, "out": text or "الإضافة ما رجعتش نتيجة", "exit": result.get("exit")}
