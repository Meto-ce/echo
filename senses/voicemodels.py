"""
voicemodels.py - the Vosk models echo can use: what exists, what is installed, download, switch, delete.

Everything that touches the network or the disk takes its hooks as arguments so it
can be tested without either. Nothing here raises to the caller: results come back
as (ok, message) pairs.
"""
from __future__ import annotations

import shutil
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable

from senses import stt

BASE = "https://alphacephei.com/vosk/models/"

# (id, language, label, size in MB). Small models run on any laptop; big ones are more accurate.
CATALOGUE = (
    ("vosk-model-small-ar-0.22", "ar", "عربي — صغير", 43),
    ("vosk-model-ar-mgb2-0.4", "ar", "عربي — كبير (دقة أعلى)", 318),
    ("vosk-model-small-en-us-0.15", "en", "English — small", 40),
    ("vosk-model-en-us-0.22-lgraph", "en", "English — medium", 128),
    ("vosk-model-small-fr-0.22", "fr", "Français — small", 41),
    ("vosk-model-small-de-0.15", "de", "Deutsch — small", 45),
    ("vosk-model-small-es-0.42", "es", "Español — small", 39),
    ("vosk-model-small-tr-0.3", "tr", "Türkçe — small", 35),
)
LANGUAGES = {"ar": "العربية", "en": "English", "fr": "Français", "de": "Deutsch", "es": "Español", "tr": "Türkçe"}


def entry(model_id: str):
    return next((item for item in CATALOGUE if item[0] == model_id), None)


def folder(root: Path | str) -> Path:
    return Path(root) / "models" / "vosk"


def installed(root: Path | str, sizes: bool = False) -> list[dict]:
    """Every folder under models/vosk that really holds a model, plus a bare models/vosk."""
    base = folder(root)
    found: list[dict] = []
    if stt.find_model(base) is not None and (base / "am").is_dir():
        found.append({"id": "vosk", "path": "models/vosk", "size": _size(base) if sizes else 0})
    if base.is_dir():
        for child in sorted(base.iterdir()):
            if child.is_dir() and not child.name.startswith(".") and stt.find_model(child) is not None:
                found.append({"id": child.name, "path": f"models/vosk/{child.name}", "size": _size(child) if sizes else 0})
    return found


def _size(path: Path) -> int:
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    except OSError:
        pass
    return total


def active(settings: dict, lang: str | None = None) -> str:
    """The model path to use: the per-language one when set, else the general one."""
    if lang:
        found = ((settings.get("sensors", {}).get("microphone", {}) or {}).get("models") or {}).get(lang)
        if found:
            return str(found)
    return stt.configured_model(settings)


def activate(settings: dict, path: str, lang: str | None = None) -> None:
    mic = settings.setdefault("sensors", {}).setdefault("microphone", {})
    if lang:
        mic.setdefault("models", {})[lang] = path
    mic["model"] = path


def download(root: Path | str, model_id: str, on_progress: Callable[[int, int], None] | None = None,
             opener: Callable[..., object] | None = None) -> tuple[bool, str]:
    """Fetch a catalogue model and unpack it into models/vosk/<id>."""
    item = entry(model_id)
    if item is None:
        return False, f"unknown model {model_id}"
    root = Path(root)
    base = folder(root)
    base.mkdir(parents=True, exist_ok=True)
    open_url = opener or urllib.request.urlopen
    temp = Path(tempfile.mkdtemp(prefix=".dl-", dir=base))
    archive = temp / "model.zip"
    try:
        with open_url(BASE + model_id + ".zip", timeout=60) as response, archive.open("wb") as out:
            total = int(getattr(response, "length", None) or response.headers.get("Content-Length", 0) or 0)
            done = 0
            while True:
                chunk = response.read(1 << 18)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)
        if archive.stat().st_size < 100_000:
            return False, "الملف اللي نزل صغير بشكل غريب"
        ok, message, extracted = stt.import_vosk_zip(root, archive, name=model_id)
        if not ok or extracted is None:
            return False, message
        return True, str(extracted)
    except Exception as error:
        return False, f"{type(error).__name__}: {error}"
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def remove(root: Path | str, model_id: str) -> tuple[bool, str]:
    target = folder(root) / model_id
    base = folder(root).resolve()
    try:
        if model_id in ("", ".", "..") or "/" in model_id or "\\" in model_id:
            return False, "bad id"
        if not target.is_dir() or base not in target.resolve().parents:
            return False, "not installed"
        shutil.rmtree(target)
        return True, ""
    except OSError as error:
        return False, str(error)
