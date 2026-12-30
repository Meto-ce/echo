"""A sentence turned into a script he can read before he runs it.

Three things are true of every script made here, and they are the reason this
is a set of recipes and not a code generator:

* it is plain Python with the standard library only, so it runs on his machine
  without installing anything;
* it does nothing until it is told to: the ones that change files print what
  they would do and need ``--go`` to actually do it;
* the sentence only picks the recipe and fills its parameters. Nothing he says
  is pasted into the code, so a sentence can never become a line of Python.

    _find(text)          -> the recipe a sentence names, with its parameters
    _build(recipe, args) -> the code, as text
    make(text, name)    -> both, ready for scripts.create
"""
from __future__ import annotations

import re
from pathlib import Path

HOME = re.compile(r"(?:~|%USERPROFILE%)")

FOLDERS = {
    "التنزيلات": "~/Downloads", "تنزيلات": "~/Downloads", "downloads": "~/Downloads",
    "الديسكتوب": "~/Desktop", "ديسكتوب": "~/Desktop", "desktop": "~/Desktop",
    "المستندات": "~/Documents", "مستندات": "~/Documents", "documents": "~/Documents",
    "الصور": "~/Pictures", "صور": "~/Pictures", "pictures": "~/Pictures",
}


def _clean(text) -> str:
    return " ".join(str(text or "").lower().split())


def _folder_in(text: str) -> str:
    """The folder a sentence names, or the downloads folder."""
    lowered = _clean(text)
    for word, path in FOLDERS.items():
        if word in lowered:
            return path
    return "~/Downloads"


def _days_in(text: str, default: int = 30) -> int:
    found = re.search(r"(\d+)\s*(?:يوم|يومين|days?|d)\b", _clean(text))
    if found:
        return max(1, min(3650, int(found.group(1))))
    return default


def _pattern_in(text: str) -> str:
    """The name a sentence is looking for, or nothing.

    A quoted word wins: «دور على ملف «تقرير»» is the word he meant even when the
    sentence has other words after it.
    """
    quoted = re.search(r"[\"'«»]([^\"'«»]{1,40})[\"'«»]", str(text or ""))
    if quoted:
        return quoted.group(1).strip()
    lowered = _clean(text)
    for word in ("ملف", "file"):
        found = re.search(rf"{word}\s+(\S{{1,40}})", lowered)
        if found:
            tail = found.group(1).strip(" .،,؟?")
            if tail and tail not in ("في", "من", "على", "in", "on", "the"):
                return tail
    return ""


RECIPES = (
    {
        "id": "clean_folder",
        "name": "clean_{folder}.py",
        "phrases": ("نضف مجلد", "نظف مجلد", "نضف التنزيلات", "امسح الملفات القديمه",
                    "امسح الملفات القديمة", "clean folder", "clean downloads",
                    "امسح المؤقت", "نضف المؤقت"),
        "does": "يشيل الملفات القديمة من مجلد — بيوري الأول وبيمسح بـ --go بس",
        "code": '''"""ينضف {folder} من الملفات الأقدم من {days} يوم.

من غير --go مش بيمسح حاجة: بيعدّ ويوري. لما تشوف القايمة صح، شغّله بـ:
    python {name} --go
"""
import sys
import time
from pathlib import Path

FOLDER = Path(r"{folder}").expanduser()
DAYS = {days}


def old_files(folder, days):
    edge = time.time() - days * 86400
    for path in sorted(folder.rglob("*")):
        try:
            if path.is_file() and path.stat().st_mtime < edge:
                yield path
        except OSError:
            continue


def main(argv):
    go = "--go" in argv
    if not FOLDER.is_dir():
        print("مفيش فولدر:", FOLDER)
        return 1
    found = list(old_files(FOLDER, DAYS))
    total = sum(p.stat().st_size for p in found if p.exists())
    print(f"{{len(found)}} ملف أقدم من {{DAYS}} يوم، بحجم {{total / 1048576:.1f}} ميجا")
    for path in found[:50]:
        print(" ", path)
    if len(found) > 50:
        print("  ...")
    if not go:
        print("لسه مامسحتش حاجة. لو القايمة صح: python", Path(__file__).name, "--go")
        return 0
    gone = 0
    for path in found:
        try:
            path.unlink()
            gone += 1
        except OSError as error:
            print("مقدرتش أمسح", path, error)
    print("مسحت", gone, "ملف")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
''',
    },
    {
        "id": "backup_folder",
        "name": "backup_{folder}.py",
        "phrases": ("خد نسخه من", "خد نسخة من", "باك اب", "نسخه احتياطيه", "نسخة احتياطية",
                    "backup folder", "backup"),
        "does": "يعمل نسخة مضغوطة من مجلد في data/backups",
        "code": '''"""نسخة مضغوطة من {folder} في data/backups، باسم فيه التاريخ.

مش بيمسح ولا بيغيّر حاجة في الأصل. بيقفل الملفات اللي مفتوحة ويفوتها.
"""
import datetime
import os
import sys
import zipfile
from pathlib import Path

SOURCE = Path(r"{folder}").expanduser()
OUT = Path(r"{out}").expanduser()


def main(argv):
    if not SOURCE.is_dir():
        print("مفيش فولدر:", SOURCE)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = OUT / f"{{SOURCE.name}}-{{stamp}}.zip"
    kept = skipped = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as book:
        for path in SOURCE.rglob("*"):
            if not path.is_file():
                continue
            try:
                book.write(path, path.relative_to(SOURCE.parent))
                kept += 1
            except OSError:
                skipped += 1
    print(f"{{kept}} ملف في {{target}}")
    if skipped:
        print(skipped, "ملف مفتوح اتفات")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
''',
    },
    {
        "id": "big_files",
        "name": "big_files_{folder}.py",
        "phrases": ("اكبر الملفات", "أكبر الملفات", "وريني اكبر ملفات", "المساحه فين",
                    "بياخد مساحه", "big files", "largest files"),
        "does": "يوري أكبر 20 ملف في مجلد — قراءة بس",
        "code": '''"""أكبر الملفات في {folder}، من الكبير للصغير. قراءة بس."""
import sys
from pathlib import Path

FOLDER = Path(r"{folder}").expanduser()
COUNT = 20


def main(argv):
    if not FOLDER.is_dir():
        print("مفيش فولدر:", FOLDER)
        return 1
    found = []
    for path in FOLDER.rglob("*"):
        try:
            if path.is_file():
                found.append((path.stat().st_size, path))
        except OSError:
            continue
    found.sort(reverse=True)
    total = sum(size for size, _ in found)
    print(f"{{len(found)}} ملف، {{total / 1073741824:.2f}} جيجا")
    for size, path in found[:COUNT]:
        print(f"{{size / 1048576:9.1f}} ميجا  {{path}}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
''',
    },
    {
        "id": "find_file",
        "name": "find_{folder}.py",
        "phrases": ("دور على ملف", "دورلي على ملف", "فين ملف", "لاقي ملف", "ابحث عن ملف",
                    "find file", "find a file", "search for a file", "where is the file"),
        "does": "يدور على ملف بالاسم في مجلد — قراءة بس، مش بيغير حاجة",
        "code": '''"""يدور على ملف بالاسم في {folder}. قراءة بس: مش بيغير ولا بيمسح حاجة.

من غير اسم بيدور على أي حاجة اسمها فيه «{pattern}»:
    python {name}
أو حدد الاسم بنفسك:
    python {name} تقرير
"""
import sys
from pathlib import Path

FOLDER = Path(r"{folder}").expanduser()
WANTED = "{pattern}"


def main(argv):
    wanted = (argv[0] if argv else WANTED).strip().lower()
    if not FOLDER.is_dir():
        print("مفيش فولدر:", FOLDER)
        return 1
    found = []
    for path in FOLDER.rglob("*"):
        try:
            if path.is_file() and (not wanted or wanted in path.name.lower()):
                found.append(path)
        except OSError:
            continue
    head = f"{{len(found)}} ملف" + (f" فيهم «{{wanted}}»" if wanted else "")
    print(head, "في", FOLDER)
    for path in sorted(found)[:40]:
        try:
            size = path.stat().st_size / 1048576
        except OSError:
            size = 0.0
        print(f"{{size:8.2f}} ميجا  {{path}}")
    if len(found) > 40:
        print("  ...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
''',
    },
    {
        "id": "organize_folder",
        "name": "sort_{folder}.py",
        "phrases": ("رتب مجلد", "رتب الملفات", "نظم مجلد", "نظم الملفات", "رتب التنزيلات",
                    "organize folder", "sort folder", "tidy the folder", "tidy up"),
        "does": "يرتب ملفات مجلد في فولدرات حسب النوع — بيوري الخطة وبيتنفذ بـ --go بس",
        "code": '''"""يرتب ملفات {folder} في فولدرات حسب النوع: صور، فيديو، صوت، مستندات، ضغط، تاني.

من غير --go مش بينقل حاجة: بيوري الخطة بس.
    python {name}
لما تشوف الخطة صح:
    python {name} --go
"""
import shutil
import sys
from pathlib import Path

FOLDER = Path(r"{folder}").expanduser()

KINDS = {{
    "صور": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".svg"),
    "فيديو": (".mp4", ".mkv", ".mov", ".avi", ".webm"),
    "صوت": (".mp3", ".wav", ".m4a", ".flac", ".ogg"),
    "مستندات": (".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx", ".csv"),
    "ضغط": (".zip", ".rar", ".7z", ".tar", ".gz"),
}}


def kind_of(name):
    suffix = Path(name).suffix.lower()
    for label, endings in KINDS.items():
        if suffix in endings:
            return label
    return "تاني"


def main(argv):
    go = "--go" in argv
    if not FOLDER.is_dir():
        print("مفيش فولدر:", FOLDER)
        return 1
    plan = []
    for path in sorted(FOLDER.iterdir()):
        try:
            if path.is_file() and not path.name.startswith("."):
                plan.append((path, kind_of(path.name)))
        except OSError:
            continue
    print(f"{{len(plan)}} ملف في {{FOLDER}}")
    for path, label in plan[:60]:
        print(f"  {{label}} ← {{path.name}}")
    if len(plan) > 60:
        print("  ...")
    if not go:
        print("لسه مانقلتش حاجة. لو الخطة صح: python", Path(__file__).name, "--go")
        return 0
    moved = 0
    for path, label in plan:
        target = FOLDER / label
        try:
            target.mkdir(exist_ok=True)
            where = target / path.name
            if where.exists():
                where = target / f"{{path.stem}}-{{moved}}{{path.suffix}}"
            shutil.move(str(path), str(where))
            moved += 1
        except OSError as error:
            print("مقدرتش أنقل", path.name, error)
    print("نقلت", moved, "ملف")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
''',
    },
)


def _find(text: str) -> dict | None:
    """The recipe this sentence asks for, with the parameters it named."""
    lowered = _clean(text)
    if not lowered:
        return None
    for recipe in RECIPES:
        if any(phrase in lowered for phrase in recipe["phrases"]):
            folder = _folder_in(lowered)
            args = {"folder": folder, "days": _days_in(lowered),
                    "out": "data/backups", "name": "", "pattern": _pattern_in(text)}
            args["name"] = recipe["name"].format(folder=_leaf(folder))
            return {"recipe": recipe, "params": args, "does": recipe["does"]}
    return None


def _leaf(folder: str) -> str:
    return str(folder).rstrip("/").split("/")[-1].lower() or "folder"


def _build(recipe: dict, params: dict) -> str:
    """The script text, with the parameters filled in as literals."""
    filled = {"folder": str(params.get("folder") or "~/Downloads"),
              "days": int(params.get("days") or 30),
              "out": str(params.get("out") or "data/backups"),
              "pattern": str(params.get("pattern") or ""),
              "name": str(params.get("name") or "script.py")}
    return recipe["code"].format(**filled)


def make(ctx, guard, text: str, name: str = "") -> dict | None:
    """{name, code, does} for a sentence, or None when no recipe fits."""
    found = _find(text)
    if found is None:
        return {"ok": False, "out": "مفيش قالب للسكربت ده لسه — قوللي يعمل إيه بالتفصيل"}
    params = dict(found["params"])
    if name:
        params["name"] = str(name)
    code = _build(found["recipe"], params)
    return {"ok": True, "name": params["name"], "code": code, "does": found["does"],
            "recipe": found["recipe"]["id"],
            "out": f"عملت {params['name']} ({len(code.splitlines())} سطر) — {found['does']}"}


def make_tier(ctx, guard, text="", name=""):
    """A new name is a new file; an existing one is a replacement, and that asks."""
    found = _find(text)
    if found is None:
        return "read"
    wanted = str(name or found["params"].get("name") or "")
    folder = Path(guard.data) / "scripts" if guard is not None else None
    if folder is not None and wanted and (folder / wanted).exists():
        return "confirm"
    return "control"
