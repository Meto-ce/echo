"""Answers "حدّث نفسك" - downloads the newest release and installs it.

Listed in skills.ask_before, so the notch shows the question with yes/no and
nothing is downloaded until the person presses yes.
"""
from core import updater

NAME = "self_update"
DESCRIPTION = "تحديث echo نفسه"
ARGS = {}


def run(context, **_) -> str:
    state = updater.check(context.root, context.settings)
    if not state.get("ok") or not state.get("newer"):
        return updater.describe(state)
    return updater.describe_install(updater.apply(state, context.root))
