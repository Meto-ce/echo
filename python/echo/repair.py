"""Undo and replay: what ran, written down so it can be traced and run again.

When a plan breaks halfway he wants to see the steps behind it and get back to
where it worked. The journal already keeps every call with its parameters and
the state to put back, so a repair is read out of it rather than remembered:

    repair.rows(data)        the last steps, oldest first, reads left out
    repair.block(rows)       the same steps as one echo block he can send back
    repair.script(rows)      a small .py that prints the trace, kept in scripts
    repair.write(data, rows) writes the script and the report, returns the paths
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

from . import journal

COUNT = 12
SKIP = ("files.list", "files.read", "files.find", "files.stat", "health.", "history.",
        "screen.find", "windows.list", "voice.")
REPORT_FOLDER = "reports"
SCRIPT_FOLDER = "scripts"


def rows(data_dir, count: int = COUNT) -> list:
    """The last steps that changed something, oldest first."""
    book = journal.Journal(data_dir)
    found = list(reversed(book.recent(max(1, min(50, int(count))))))
    return [row for row in found if not str(row.get("cap") or "").startswith(SKIP)]


def failed(data_dir, count: int = 6) -> list:
    """The steps that did not work, newest first, from the hands log."""
    path = Path(data_dir) / "hands.log"
    if not path.is_file():
        return []
    found = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("ok") is False and row.get("op") not in (None, "note"):
            found.append(row)
    return list(reversed(found))[:count]


def _steps(rows_: list) -> list:
    steps = []
    for row in rows_:
        cap = str(row.get("cap") or "")
        if not cap:
            continue
        step = {"op": "control", "cap": cap}
        step.update({key: value for key, value in (row.get("params") or {}).items()
                     if value not in (None, "")})
        steps.append(step)
    return steps


def block(rows_: list) -> str:
    """One echo block that runs the same steps again, through every gate."""
    steps = _steps(rows_)
    if not steps:
        return ""
    return "```echo\n" + json.dumps({"steps": steps}, ensure_ascii=False) + "\n```"


def _lines(rows_: list) -> list:
    out = []
    for row in rows_:
        when = datetime.datetime.fromtimestamp(float(row.get("at") or 0)).strftime("%H:%M:%S")
        params = ", ".join(f"{key}={value!r}"[:40] for key, value in
                           (row.get("params") or {}).items() if value not in (None, ""))
        out.append(f"{when}  {'✓' if row.get('ok') else '⚠'}  {row.get('cap')}({params})")
    return out


def script(rows_: list) -> str:
    """A script that prints the trace, so the steps survive on disk."""
    trace = _lines(rows_)
    steps = _steps(rows_)
    return (
        '"""ما جرى على الجهاز، مكتوب عشان يتراجع ويتكرر.\n\n'
        "شغّله من تاب أدوات > السكربتات، أو خد البلوك اللي في آخره وابعته لـ echo.\n"
        '"""\n'
        "STEPS = " + json.dumps(steps, ensure_ascii=False, indent=1) + "\n"
        "TRACE = " + json.dumps(trace, ensure_ascii=False, indent=1) + "\n\n"
        "if __name__ == '__main__':\n"
        "    print('الخطوات اللي اتعملت:')\n"
        "    for line in TRACE:\n"
        "        print(' ', line)\n"
        "    print()\n"
        "    print('تكررها بأمر واحد: ابعت لـ echo البلوك ده')\n"
        "    print('```echo')\n"
        "    print(__import__('json').dumps({'steps': STEPS}, ensure_ascii=False))\n"
        "    print('```')\n")


def write(data_dir, rows_: list) -> dict:
    """Save the trace as a script and a report. Returns where they landed."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    made = {"script": "", "report": "", "count": len(_steps(rows_)), "block": block(rows_)}
    data = Path(data_dir)
    try:
        folder = data / SCRIPT_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"repair-{stamp}.py"
        path.write_text(script(rows_), encoding="utf-8")
        made["script"] = str(path)
    except OSError:
        pass
    try:
        folder = data / REPORT_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"repair-{stamp}.md"
        body = ["# تتبع الخطوات", ""] + [f"- {line}" for line in _lines(rows_)]
        if made["block"]:
            body += ["", "## نفس الخطوات تاني", "", made["block"]]
        path.write_text("\n".join(body) + "\n", encoding="utf-8")
        made["report"] = str(path)
    except OSError:
        pass
    return made
