"""Plans: a goal cut into steps he can tick off, kept in ``data/plans``."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import report

STATUSES = ("todo", "doing", "done", "blocked")
MARKS = {"todo": "○", "doing": "◐", "done": "✓", "blocked": "⚠"}
WORDS = {"todo": "لسه", "doing": "شغال", "done": "خلص", "blocked": "متعطل"}
MAX_STEPS = 40
ID = re.compile(r"^plan-\d+$")


def _clean(text, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def steps_from(value) -> list:
    """Steps from a list (of strings or objects) or from one line per step."""
    if isinstance(value, str):
        value = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line) for line in value.splitlines()]
    steps = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            title, detail = _clean(item.get("title"), 160), str(item.get("detail") or "")[:600]
        else:
            title, detail = _clean(item, 160), ""
        if title:
            steps.append({"title": title, "detail": detail, "status": "todo"})
    return steps[:MAX_STEPS]


def progress(plan: dict) -> float:
    steps = plan.get("steps") or []
    return sum(s["status"] == "done" for s in steps) / len(steps) if steps else 0.0


class Plans:
    def __init__(self, data_dir) -> None:
        self.folder = Path(data_dir) / "plans"

    def create(self, title, steps, goal="") -> dict:
        title, parsed = _clean(title, 120), steps_from(steps)
        if not title or not parsed:
            raise ValueError("الخطة محتاجة عنوان وخطوة واحدة على الأقل")
        number = int(time.time() * 1000)
        while (self.folder / f"plan-{number}.json").exists():
            number += 1
        plan = {"id": f"plan-{number}", "title": title, "goal": str(goal or "")[:600],
                "created": time.time(), "steps": parsed}
        self._save(plan)
        return plan

    def get(self, ident) -> dict | None:
        """One plan by id; the newest one when no id is given."""
        if not ident:
            found = self.all()
            return found[0] if found else None
        if not ID.match(str(ident)):
            return None
        return self._read(self.folder / f"{ident}.json")

    def all(self) -> list:
        if not self.folder.is_dir():
            return []
        found = [self._read(path) for path in self.folder.glob("plan-*.json")]
        return sorted((p for p in found if p), key=lambda p: p["id"], reverse=True)

    def update(self, ident, step: int, status: str) -> dict:
        plan = self.get(ident)
        if plan is None:
            raise ValueError("مفيش خطة بالرقم ده")
        if status not in STATUSES:
            raise ValueError(f"الحالة لازم تكون: {', '.join(STATUSES)}")
        if not 1 <= int(step) <= len(plan["steps"]):
            raise ValueError(f"الخطوة لازم من 1 لـ {len(plan['steps'])}")
        plan["steps"][int(step) - 1]["status"] = status
        self._save(plan)
        return plan

    def text(self, plan: dict) -> str:
        done = sum(s["status"] == "done" for s in plan["steps"])
        rows = [f"{plan['title']} ({plan['id']}) · {done}/{len(plan['steps'])}"]
        rows += [f"{n}. {MARKS[s['status']]} {s['title']}" for n, s in enumerate(plan["steps"], 1)]
        return "\n".join(rows)

    def html(self, plan: dict) -> str:
        e = report.esc
        percent = round(progress(plan) * 100)
        body = [f"<div class='card'><div class='score'>{percent}%</div>"
                f"<div class='bar'><i style='width:{percent}%'></i></div>"
                f"<div>{e(plan['goal'])}</div></div>"]
        tone = {"done": "ok", "doing": "warn", "blocked": "bad", "todo": "unknown"}
        for number, step in enumerate(plan["steps"], 1):
            body.append(f"<div class='card row'><b>{number}</b><div><b>{e(step['title'])}</b>"
                        f"<div class='muted'>{e(step['detail'])}</div></div>"
                        f"<span class='tag {tone[step['status']]}'>{WORDS[step['status']]}</span></div>")
        return report.page(plan["title"], "".join(body), subtitle="خطة")

    def _read(self, path: Path) -> dict | None:
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
            if ID.match(plan["id"]) and all(s["status"] in STATUSES for s in plan["steps"]):
                return plan
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _save(self, plan: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / f"{plan['id']}.json"
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        temp.replace(target)
