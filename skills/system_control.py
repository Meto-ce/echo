"""Wi-Fi and Bluetooth, by voice, through the same radio calls the notch uses."""
import sys

NAME = "system_control"
DESCRIPTION = "يشغل أو يقفل الواي فاي والبلوتوث"
ARGS = {"target": "str", "action": "str"}

ON_WORDS = ("شغل", "افتح", "وصل", "on", "enable")
OFF_WORDS = ("اقفل", "قفل", "افصل", "off", "disable")


def run(context, target: str = "", action: str = "", **_) -> str:
    if sys.platform != "win32":
        return "التحكم في النظام على ويندوز بس."
    from senses.system import SystemSense

    sense = SystemSense()
    name = str(target or "").lower()
    verb = str(action or "").lower()
    want_on = any(word in verb for word in ON_WORDS)
    if any(word in verb for word in OFF_WORDS):
        want_on = False
    if not verb:
        return "قولي شغل ولا اقفل."
    if "blue" in name or "بلوتو" in name:
        return sense.toggle_bluetooth(want_on)
    return sense.toggle_wifi(want_on)
