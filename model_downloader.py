"""
Optional model downloader used by setup.exe.

The installer chooses which downloads to run. This helper is intentionally
separate from echo so setup can download models without starting the app.
"""
from __future__ import annotations

import argparse
import tempfile
import urllib.request
from pathlib import Path

from senses import face, stt


VOSK_URL = "https://alphacephei.com/vosk/models/vosk-model-small-ar-zamia-0.5.zip"


def _download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as output:
            while chunk := response.read(1 << 20):
                output.write(chunk)
        if part.stat().st_size < 100_000:
            raise OSError("the downloaded file is unexpectedly small")
        part.replace(target)
    except Exception:
        part.unlink(missing_ok=True)
        raise


def download_vosk(root: Path) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="echo-vosk-") as directory:   # never inside the app folder
        archive = Path(directory) / "vosk.zip"
        try:
            _download(VOSK_URL, archive)
            ok, message, _ = stt.import_vosk_zip(root, archive)
            return ok, message
        except Exception as error:
            return False, str(error)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download optional echo models")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--face", action="store_true")
    parser.add_argument("--vosk", action="store_true")
    args = parser.parse_args(argv)
    if not (args.face or args.vosk):
        parser.error("choose --face and/or --vosk")

    root = args.root.resolve()
    failed = False
    if args.face:
        ok, message = face.download_model(root)
        print(f"[echo] face model: {'ok' if ok else 'failed'} - {message}")
        failed |= not ok
    if args.vosk:
        ok, message = download_vosk(root)
        print(f"[echo] Vosk model: {'ok' if ok else 'failed'} - {message}")
        failed |= not ok
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
