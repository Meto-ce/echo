"""echo asking Instinct on its own: a fix after a check-up, or a plan to carry out."""
from __future__ import annotations

PROTOCOL = ('رد ببلوك لغته echo فيه JSON: {"steps":[{"op":"control","cap":"..."}]}. '
            "لو ناقصك إمكانية اعملها بـ ext.create وشغلها بـ ext.run. "
            "لما تخلص رد من غير بلوك.")


def busy(notch) -> bool:
    return bool(notch.hands.busy or notch.commands.pending is not None)


def consult(notch, goal: str) -> bool:
    """Send a goal and open a turn for the reply. False when it cannot now.

    What the reply may run without «تأكيد» is still the autonomy level's call.
    """
    skill = getattr(notch, "by_id", {}).get("instinct")
    instance = getattr(skill, "instance", None)
    if not getattr(instance, "signed_in", False) or busy(notch) or not notch.hands.enabled:
        return False
    goal = " ".join(str(goal or "").split())[:1200]
    if not goal:
        return False
    # The router marks the line as echo's on the way out (``echo.commands.MARK``),
    # so the thread - his phone too - never reads this as something he wrote.
    return notch.commands.say(f"{goal}\n{PROTOCOL}", force=True, arm=True)
