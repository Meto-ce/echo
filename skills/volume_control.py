"""Volume up, down, mute: the same keys the keyboard sends."""
import sys

NAME = "volume_control"
DESCRIPTION = "رفع الصوت أو خفضه أو كتمه"
ARGS = {"action": "str"}


def run(context, action: str = "", **_) -> str:
    if sys.platform != "win32":
        return "التحكم في الصوت على ويندوز بس."
    from senses.system import SystemSense

    action = (action or "").lower()
    if action not in ("up", "down", "mute"):
        return "قولي علّي الصوت ولا وطّيه ولا اكتمه."
    return SystemSense().volume(action, steps=4)
