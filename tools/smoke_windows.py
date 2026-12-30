"""The checks nobody has run on Windows yet, in one command.

    py tools/smoke_windows.py

Each line is PASS, SKIP or FAIL with its reason. SKIP means "this script cannot
see it", never "it is fine": the manual steps are in docs/WINDOWS-CHECKLIST.md.
Exit code is 1 when anything FAILs, 0 otherwise (SKIPs do not fail a run).
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IS_WINDOWS = sys.platform.startswith("win")
RESULTS = []


def report(name: str, state: str, detail: str = "") -> None:
    RESULTS.append((name, state, detail))
    print(f"{state:4} {name}" + (f" - {detail}" if detail else ""))


def check(name: str, windows_only: bool = True):
    """Run one check; an exception inside it is a FAIL, not a crash."""
    def wrap(function):
        if windows_only and not IS_WINDOWS:
            report(name, "SKIP", "not Windows")
            return function
        try:
            state, detail = function()
        except Exception as exc:                       # noqa: BLE001 - report, never crash
            state, detail = "FAIL", f"{type(exc).__name__}: {exc}"
        report(name, state, detail)
        return function
    return wrap


@check("python", windows_only=False)
def python_version():
    ok = sys.version_info >= (3, 10)
    return ("PASS" if ok else "FAIL"), f"{sys.version.split()[0]} (needs 3.10+)"


@check("app files", windows_only=False)
def app_files():
    missing = [name for name in ("echo.exe", "VERSION", "python/main.py", "skills")
               if not (ROOT / name).exists()]
    if missing:
        return "FAIL", "missing: " + ", ".join(missing)
    return "PASS", f"version {(ROOT / 'VERSION').read_text(encoding='utf-8').strip()}"


@check("dpi awareness")
def dpi():
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()
    user32 = ctypes.windll.user32
    width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    if width <= 0 or height <= 0:
        return "FAIL", f"screen metrics {width}x{height}"
    return "PASS", f"{width}x{height}"


@check("monitors")
def monitors():
    import ctypes
    from ctypes import wintypes
    seen = []

    MonitorEnumProc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                         ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def callback(monitor, hdc, rect, data):
        seen.append((rect.contents.left, rect.contents.top,
                     rect.contents.right, rect.contents.bottom))
        return 1

    ctypes.windll.user32.EnumDisplayMonitors(None, None, MonitorEnumProc(callback), 0)
    if not seen:
        return "FAIL", "no monitor reported"
    return "PASS", f"{len(seen)} monitor(s): {seen}"


@check("ocr language")
def ocr():
    try:
        from winrt.windows.media.ocr import OcrEngine
    except ImportError:
        return "SKIP", "the winrt package is not installed here"
    languages = [str(language.language_tag) for language in OcrEngine.available_recognizer_languages]
    arabic = [tag for tag in languages if tag.lower().startswith("ar")]
    if not arabic:
        return "FAIL", f"no Arabic OCR language installed (have: {languages[:6]})"
    return "PASS", f"arabic OCR: {arabic}"


@check("microphone")
def microphone():
    import ctypes
    devices = ctypes.windll.winmm.waveInGetNumDevs()
    return ("PASS" if devices else "FAIL"), f"{devices} input device(s)"


@check("network: github releases")
def network_github():
    request = urllib.request.Request(
        "https://api.github.com/repos/Meto-ce/echo/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "echo-smoke"})
    with urllib.request.urlopen(request, timeout=15) as answer:
        payload = json.loads(answer.read().decode("utf-8", "replace"))
    return "PASS", f"latest release {payload.get('tag_name')}"


@check("notch stays alive while hidden")
def notch_alive():
    return "SKIP", "needs the app running: see docs/WINDOWS-CHECKLIST.md"


@check("typing in the notch")
def typing():
    return "SKIP", "needs a person at the keyboard: see docs/WINDOWS-CHECKLIST.md"


def main() -> int:
    failed = [row for row in RESULTS if row[1] == "FAIL"]
    skipped = [row for row in RESULTS if row[1] == "SKIP"]
    passed = len(RESULTS) - len(failed) - len(skipped)
    print(f"\n{len(RESULTS)} checks: {passed} pass, {len(failed)} fail, {len(skipped)} skip")
    if failed:
        print("FAIL: " + ", ".join(row[0] for row in failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
