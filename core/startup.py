"""Windows per-user startup registration."""
from __future__ import annotations

import sys
from pathlib import Path


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "echo"


def command(root: Path) -> str:
    """Return the quoted command Windows should run at sign-in."""
    executable = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{executable}"'
    return f'"{executable}" "{Path(root) / "main.py"}"'


def set_enabled(enabled: bool, root: Path) -> tuple[bool, str]:
    """Enable or disable echo in the current user's startup list."""
    if sys.platform != "win32":
        return False, "تشغيل echo عند بداية ويندوز متاح على ويندوز بس."
    try:
        import winreg
    except ImportError:
        return False, "تعذّر الوصول إلى إعدادات بدء تشغيل ويندوز."

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command(root))
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as error:
        action = "تفعيل" if enabled else "إلغاء"
        return False, f"تعذّر {action} التشغيل التلقائي: {error}"
    return True, ""
