"""mock's planner as a capability: show the plan for a sentence, or run it.

``run`` only starts the plan. Every step inside it is checked on its own, so a
dangerous step still stops and waits for «تأكيد».
"""
from __future__ import annotations


def _planner(ctx):
    return getattr(getattr(ctx, "notch", None), "planner", None)


def preview(ctx, guard, goal):
    """The steps a sentence would run, without running them."""
    planner = _planner(ctx)
    plan = planner.plan(goal) if planner is not None else None
    if plan is None:
        return {"ok": False, "out": "مش عارف أعمل خطة للجملة دي من غير موديل"}
    return {"ok": True, "out": planner.preview(plan), "plan": plan}


def run(ctx, guard, goal):
    """Plan a sentence and carry it out, offline."""
    planner = _planner(ctx)
    plan = planner.plan(goal) if planner is not None else None
    if plan is None:
        return {"ok": False, "out": "مش عارف أعمل خطة للجملة دي من غير موديل"}
    if not planner.start(plan, lambda line: ctx.notch.commands.say(line), "auto"):
        return {"ok": False, "out": "فيه خطة شغالة دلوقتي"}
    return {"ok": True, "out": "بدأت — الخطوات ونتيجتها هتظهر تباعًا\n" + planner.preview(plan)}
