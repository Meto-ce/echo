"""Opens an application by name, from a small alias table in settings."""
import subprocess
import sys

NAME = "open_app"
DESCRIPTION = "Open an app on this machine"
ARGS = {"app": "str"}

ALIASES = {
    "notepad": "notepad.exe", "نوتباد": "notepad.exe",
    "calc": "calc.exe", "حاسبة": "calc.exe",
    "explorer": "explorer.exe", "ملفات": "explorer.exe",
    "cmd": "cmd.exe", "terminal": "wt.exe",
    "paint": "mspaint.exe", "رسام": "mspaint.exe",
    "chrome": "chrome.exe", "كروم": "chrome.exe", "edge": "msedge.exe", "ايدج": "msedge.exe",
    "firefox": "firefox.exe", "فايرفوكس": "firefox.exe",
    "code": "code", "vscode": "code", "vs code": "code",
    "settings": "ms-settings:", "اعدادات": "ms-settings:", "الاعدادات": "ms-settings:",
    "task manager": "taskmgr.exe", "مدير المهام": "taskmgr.exe",
    "snip": "ms-screenclip:", "لقطة": "ms-screenclip:", "لقطه": "ms-screenclip:",
    "spotify": "spotify:", "سبوتيفاي": "spotify:",
}


def run(context, app: str = "", **_) -> str:
    target = ALIASES.get(app.strip().lower())
    if not target:
        return f"مش عارف أفتح '{app}'. ضيفه في skills/open_app.py في ALIASES."
    try:
        if sys.platform == "win32":
            subprocess.Popen(["cmd", "/c", "start", "", target], shell=False)
        else:
            subprocess.Popen([target])
    except Exception as error:
        return f"فشل: {error}"
    return f"فتحت {app}."
