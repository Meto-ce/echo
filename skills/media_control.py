"""Play, pause, skip: whatever is playing, in any app or browser tab."""
import sys

NAME = "media_control"
DESCRIPTION = "التحكم في الميديا (تشغيل / إيقاف / التالي / السابق)"
ARGS = {"action": "str"}


def run(context, action: str = "toggle", **_) -> str:
    if sys.platform != "win32":
        return "التحكم في الميديا على ويندوز بس."
    from senses.media import MediaController

    controller = MediaController()
    if not controller.available:
        return "محتاج winrt-Windows.Media.Control: py -m pip install winrt-Windows.Media.Control"
    action = (action or "toggle").lower()
    if action in ("next", "skip"):
        return controller.skip("next")
    if action in ("prev", "previous", "back"):
        return controller.skip("prev")
    result = controller.toggle()
    if isinstance(result, dict):
        return str(result.get("message") or ("تشغيل" if result.get("playing") else "إيقاف"))
    return str(result)
