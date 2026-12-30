"""Build the installer, with the version taken from VERSION.

    py tools/build_setup.py                  build dist/echo-Setup-<version>.exe
    py tools/build_setup.py --print-version   only say which version it would use
    py tools/build_setup.py --iscc <path>     an iscc that is not on PATH

Inno Setup 6 is needed (`winget install --id JRSoftware.InnoSetup`). The exe it
packs is the one next to this file, so build the core first: `py build.py`.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def version() -> str:
    text = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit("VERSION is empty")
    return text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the echo installer.")
    parser.add_argument("--print-version", action="store_true")
    parser.add_argument("--iscc", default="")
    args = parser.parse_args(argv)

    number = version()
    if args.print_version:
        print(number)
        return 0

    iscc = args.iscc or shutil.which("iscc") or shutil.which("ISCC")
    if not iscc:
        print("iscc was not found. Install Inno Setup 6, or pass --iscc <path>.")
        return 2
    if not (ROOT / "echo.exe").is_file():
        print("echo.exe is missing. Run `py build.py` first: the installer packs it.")
        return 2
    command = [iscc, f"/DAppVersion={number}", str(ROOT / "setup.iss")]
    print(">", " ".join(command))
    done = subprocess.run(command, cwd=str(ROOT))
    if done.returncode == 0:
        print(f"built dist/echo-Setup-{number}.exe")
    return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())
