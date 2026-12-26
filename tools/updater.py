"""Check GitHub releases and optionally stage an EchoNotch.exe update."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "data" / "updater.json"


def repository() -> str:
    if CONFIG.is_file():
        try:
            value = json.loads(CONFIG.read_text(encoding="utf-8")).get("repository")
            if isinstance(value, str) and "/" in value:
                return value
        except (OSError, json.JSONDecodeError):
            pass
    return ""


def github_json(url: str):
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": "EchoNotch-Updater"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--repository", help="owner/repository")
    args = parser.parse_args()
    repo = args.repository or repository()
    if not repo:
        print("Update repository is not configured.")
        print(f"Create {CONFIG} with: {{\"repository\":\"owner/repository\"}}")
        return 2
    try:
        release = github_json(f"https://api.github.com/repos/{repo}/releases/latest")
        tag = str(release.get("tag_name") or "")
        assets = {asset["name"]: asset["browser_download_url"]
                  for asset in release.get("assets", []) if isinstance(asset, dict)}
        print(f"Latest release: {tag}")
        if "EchoNotch.exe" not in assets:
            print("This release does not contain EchoNotch.exe.")
            return 3
        if not args.apply:
            print(assets["EchoNotch.exe"])
            return 0
        target = ROOT / "EchoNotch.exe"
        download = ROOT / "data" / "EchoNotch.update.exe"
        download.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(assets["EchoNotch.exe"], download)
        script = ROOT / "data" / "apply-update.cmd"
        script.write_text(
            "@echo off\r\n"
            "ping 127.0.0.1 -n 3 >nul\r\n"
            f'move /y "{download}" "{target}" >nul\r\n'
            f'start "" "{target}"\r\n',
            encoding="utf-8",
        )
        subprocess.Popen(["cmd.exe", "/d", "/c", str(script)],
                         cwd=str(ROOT), creationflags=subprocess.CREATE_NO_WINDOW)
        print("Update staged. Echo Notch will restart it after the host exits.")
        return 0
    except Exception as error:
        print(f"Update check failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
