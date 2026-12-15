"""Answers "في تحديث؟" - asks GitHub, installs nothing."""
from core import updater

NAME = "update_check"
DESCRIPTION = "هل فيه تحديث لـ echo؟"
ARGS = {}


def run(context, **_) -> str:
    state = updater.check(context.root, context.settings)
    return updater.describe(state)
