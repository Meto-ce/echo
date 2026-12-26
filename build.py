"""Build Echo Notch.

Finds a compiler, configures CMake, builds, runs the core tests and puts
EchoNotch.exe next to this file so it can be started straight away.

    py build.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(command, **kwargs):
    print(">", " ".join(str(c) for c in command))
    return subprocess.call([str(c) for c in command], **kwargs)


def find_cmake():
    found = shutil.which("cmake")
    if found:
        return found
    for base in (
        Path(r"C:\Program Files\CMake\bin"),
        Path(r"C:\Program Files (x86)\CMake\bin"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "CMake" / "bin",
    ):
        candidate = base / "cmake.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def find_mingw():
    """A g++ that targets Windows: on PATH, or a winget WinLibs install."""
    found = shutil.which("g++")
    if found:
        return found
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if base.is_dir():
        for package in base.glob("BrechtSanders.WinLibs*"):
            for candidate in package.glob("mingw64/bin/g++.exe"):
                return str(candidate)
    for guess in (Path(r"C:\mingw64\bin\g++.exe"), Path(r"C:\msys64\mingw64\bin\g++.exe")):
        if guess.is_file():
            return str(guess)
    return None


def build():
    cmake = find_cmake()
    if not cmake:
        print("CMake is not installed. Install it once with:\n")
        print("    winget install --id Kitware.CMake -e\n")
        return 1

    build_dir = ROOT / "build"
    build_dir.mkdir(exist_ok=True)
    environment = dict(os.environ)

    # 1) Visual Studio, when it is installed.
    if shutil.which("cl"):
        if run([cmake, "-S", ROOT, "-B", build_dir, "-A", "x64"]) == 0:
            if run([cmake, "--build", build_dir, "--config", "Release"]) == 0:
                return finish(build_dir / "Release" / "EchoNotch.exe")

    # 2) MinGW-w64 g++ (winget WinLibs or MSYS2).
    mingw = find_mingw()
    if mingw:
        environment["PATH"] = str(Path(mingw).parent) + os.pathsep + environment.get("PATH", "")
        mingw_dir = build_dir / "mingw"
        mingw_dir.mkdir(exist_ok=True)
        if run([cmake, "-S", ROOT, "-B", mingw_dir, "-G", "MinGW Makefiles",
                "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_CXX_COMPILER={mingw}"],
               env=environment) == 0:
            if run([cmake, "--build", mingw_dir, "-j"], env=environment) == 0:
                return finish(mingw_dir / "EchoNotch.exe")

    print("\nNo C++ compiler was found. Install one of these, then run this again:\n")
    print("    winget install --id BrechtSanders.WinLibs.POSIX.UCRT -e    (MinGW)")
    print("    winget install --id Kitware.CMake -e                      (if CMake is missing)\n")
    return 1


def finish(exe: Path) -> int:
    if not exe.is_file():
        print(f"build finished but {exe} is missing")
        return 1
    target = ROOT / "EchoNotch.exe"
    shutil.copy2(exe, target)
    print(f"\nBuilt {target}")
    tests = exe.parent / "EchoCoreTests.exe"
    if tests.is_file():
        subprocess.call([str(tests)])
    print("\nStart it with run.cmd")
    return 0


if __name__ == "__main__":
    sys.exit(build())
