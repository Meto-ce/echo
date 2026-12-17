"""
transfer.py - getting things in and out of echo.

Six kinds of file, one shape of answer, so the settings window can offer them as
one feature:

    theme       a theme JSON            -> the theme list, usable at once
    skill       a skill .py             -> the skill registry, usable at once
    memory      a memory JSON           -> merged into what echo remembers
    model       a Vosk ZIP or a face .task/.tflite
    learning    an archive of what echo learned (the lexicon, memory, feedback, usage)
    everything  one archive of all of it: settings, themes, skills, memory, models list,
                learning and the conversation

Two rules for every import, because a half-written import is worse than a refusal:

  1. check first. The file is read, parsed and loaded somewhere temporary; nothing in
     echo's own folders changes until that passed. A refusal says why in one line.
  2. leave the new thing usable straight away where that is possible: the theme list,
     the skill registry, the memory and the vocabulary are reloaded in place.

Both archives carry a marker, so an import can tell "an echo archive from a version I
understand" from "somebody's zip of photos":

    manifest.json   {"format": "echo-learning" | "echo-backup", "version": 1, ...}

Nothing here raises to the caller: every function returns (ok, message) or
(ok, message, path).
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from core import config as config_module
from core import paths
from core.textnorm import normalize

LEARNING_FORMAT = "echo-learning"
BACKUP_FORMAT = "echo-backup"
FORMAT_VERSION = 1
MANIFEST = "manifest.json"

MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 6000
MAX_MEMORY_ENTRIES = 200_000

KINDS = ("theme", "skill", "memory", "model", "learning", "everything")

# what each import button in the settings window asks for
FILTERS = {
    "theme": "ثيم echo (*.json)",
    "skill": "مهارة echo (*.py)",
    "memory": "ملف ذاكرة (*.json)",
    "model": "موديل (*.zip *.task *.tflite)",
    "learning": "بيانات تعلّم echo (*.zip)",
    "everything": "نسخة echo كاملة (*.zip)",
}

LEARNING_FILES = ("memory/pairs.json", "memory/lexicon.json", "memory/dictionary.json",
                  "memory/pending.json", "memory/log.jsonl", "data/usage.json", "data/selftune.json")
BACKUP_FILES = ("config/settings.json", "memory/pairs.json", "memory/lexicon.json",
                "memory/dictionary.json", "memory/pending.json", "memory/state.json",
                "memory/log.jsonl", "data/usage.json", "data/selftune.json",
                "data/search_history.json", "data/chat.json", "models/list.json")
BACKUP_FOLDERS = ("themes", "skills")


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M")


def _read_json(path: Path) -> tuple[Any, str]:
    """(data, error). A file that is not JSON comes back as (None, one plain sentence)."""
    try:
        with Path(path).open(encoding="utf-8") as handle:
            return json.load(handle), ""
    except FileNotFoundError:
        return None, "الملف مش موجود."
    except UnicodeDecodeError:
        return None, "الملف مش نص UTF-8، غالباً مش ملف echo."
    except json.JSONDecodeError as error:
        return None, f"الملف مش JSON صالح (السطر {error.lineno})."
    except OSError as error:
        return None, f"مش قادر أقرا الملف: {error}"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=1)
    os.replace(temporary, path)


def normalise_memory(data: Any) -> tuple[dict[str, dict], str]:
    """Any of the memory shapes echo has used -> {prompt_key: {replies, hits}}.

    Accepts memory/pairs.json itself, a flat {prompt: reply} file, a list of
    {prompt, reply} rows, and either of those wrapped in "pairs" or "memory".
    """
    if isinstance(data, dict) and isinstance(data.get("pairs"), (dict, list)):
        data = data["pairs"]
    elif isinstance(data, dict) and isinstance(data.get("memory"), (dict, list)):
        data = data["memory"]
    pairs: dict[str, dict] = {}
    if isinstance(data, list):
        for row in data[:MAX_MEMORY_ENTRIES]:
            if not isinstance(row, dict):
                continue
            prompt, reply = row.get("prompt"), row.get("reply")
            if not isinstance(prompt, str) or not isinstance(reply, str) or not prompt.strip() or not reply.strip():
                continue
            _add_pair(pairs, normalize(prompt) or prompt.strip(), reply, int(row.get("count", 1) or 1))
        if not pairs:
            return {}, "الملف مفيهوش ولا سطر ذاكرة (محتاج prompt و reply)."
        return pairs, ""
    if not isinstance(data, dict):
        return {}, "الملف مش شكل ذاكرة echo."
    for prompt, entry in list(data.items())[:MAX_MEMORY_ENTRIES]:
        if not isinstance(prompt, str) or not prompt.strip():
            continue
        key = normalize(prompt) or prompt.strip()
        if isinstance(entry, str):
            if entry.strip():
                _add_pair(pairs, key, entry, 1)
            continue
        if not isinstance(entry, dict):
            continue
        replies = entry.get("replies")
        if isinstance(replies, dict):
            for reply, meta in list(replies.items())[:200]:
                if not isinstance(reply, str) or not reply.strip():
                    continue
                count = meta.get("count", 1) if isinstance(meta, dict) else meta
                try:
                    count = max(1, int(count))
                except (TypeError, ValueError):
                    count = 1
                _add_pair(pairs, key, reply, count, (meta or {}).get("last", "") if isinstance(meta, dict) else "")
        elif isinstance(entry.get("reply"), str):
            _add_pair(pairs, key, entry["reply"], int(entry.get("count", 1) or 1))
    if not pairs:
        return {}, "الملف مفيهوش ولا رد محفوظ، فمفيش حاجة أضيفها."
    return pairs, ""


def _add_pair(pairs: dict[str, dict], key: str, reply: str, count: int, last: str = "") -> None:
    slot = pairs.setdefault(key, {"replies": {}, "hits": 0})
    slot["hits"] = int(slot.get("hits", 0)) + count
    current = slot["replies"].get(reply)
    if current is None:
        slot["replies"][reply] = {"count": count, "last": str(last or "")}
    else:
        current["count"] = max(int(current.get("count", 0)), count)


class Transfer:
    """Import and export for one running echo."""

    def __init__(self, rt, themes=None, chat_log=None) -> None:
        self.rt = rt
        self.themes = themes
        self.chat_log = chat_log
        self.root = Path(rt.root)

    # -- helpers ---------------------------------------------------------------
    def exports_dir(self) -> Path:
        folder = self.root / "data" / "exports"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return folder

    def _default_target(self, prefix: str) -> Path:
        target = self.exports_dir() / f"{prefix}-{_stamp()}.zip"
        number = 2
        while target.exists():
            target = self.exports_dir() / f"{prefix}-{_stamp()}-{number}.zip"
            number += 1
        return target

    def _flush(self) -> None:
        """Write the counters that are still only in memory, so an export holds them."""
        for name in ("usage",):
            part = getattr(self.rt, name, None)
            try:
                if part is not None:
                    part.flush()
            except Exception:
                pass

    # -- one file at a time ----------------------------------------------------
    def import_file(self, kind: str, source) -> tuple[bool, str]:
        handler = {"theme": self.import_theme, "skill": self.import_skill,
                   "memory": self.import_memory, "model": self.import_model,
                   "learning": self.import_learning, "everything": self.import_everything}.get(kind)
        if handler is None:
            return False, f"نوع استيراد مش معروف: {kind}"
        try:
            return handler(source)
        except Exception as error:                     # a broken file must never reach the person as a traceback
            return False, f"الاستيراد فشل: {type(error).__name__}: {error}"

    def import_theme(self, source) -> tuple[bool, str]:
        source = Path(source)
        data, error = _read_json(source)
        if data is None:
            return False, error
        if not isinstance(data, dict) or not any(key in data for key in ("surface", "accent", "text", "extends")):
            return False, "الملف ده مش ثيم (مفيهوش ألوان)."
        if self.themes is None:
            return False, "الثيمات مش محمّلة دلوقتي."
        ok, name = self.themes.import_file(source)
        if not ok:
            return False, str(name)
        return True, f"الثيم اتضاف: {name}"

    def import_skill(self, source) -> tuple[bool, str]:
        source = Path(source)
        if source.suffix.lower() != ".py":
            return False, "المهارة لازم تكون ملف .py."
        ok, name = self.rt.skills.add_file(source)
        if not ok:
            return False, str(name)
        return True, f"المهارة اتضافت: {name}"

    def import_memory(self, source) -> tuple[bool, str]:
        data, error = _read_json(source)
        if data is None:
            return False, error
        pairs, problem = normalise_memory(data)
        if problem:
            return False, problem
        added = self.rt.memory.merge(pairs)
        self.rt.memory.save()
        self.rt.learner.refresh()
        prompts = len(self.rt.memory.pairs)
        return True, f"الذاكرة اتضافت: {len(pairs)} سطر ({added} جديد)، عندك دلوقتي {prompts} سطر محفوظ."

    def import_model(self, source) -> tuple[bool, str]:
        source = Path(source)
        suffix = source.suffix.lower()
        if suffix == ".zip":
            from senses import stt
            ok, message, target = stt.import_vosk_zip(self.root, source)
            if not ok:
                return False, f"الـ ZIP مش موديل Vosk صالح: {message}"
            return True, f"موديل الصوت اتسطّب في {Path(target).relative_to(self.root)}"
        if suffix in (".task", ".tflite"):
            try:
                size = source.stat().st_size
            except OSError as error:
                return False, f"مش قادر أقرا الملف: {error}"
            if size < 100_000:
                return False, "الملف صغير أوي لموديل تتبّع وجه (لازم أكبر من 100 كيلوبايت)."
            if size > 128 * 1024 * 1024:
                return False, "الملف كبير أوي (الحد 128 ميجابايت)."
            try:
                head = source.open("rb").read(16)
            except OSError as error:
                return False, f"مش قادر أقرا الملف: {error}"
            if head.startswith((b"{", b"[", b"<", b"\xef\xbb\xbf")):
                return False, "الملف ده نص، مش موديل."
            from senses import face
            target = paths.model_path(face.MODEL_NAME) if self.root == paths.app_root() else \
                (self.root / "models" / face.MODEL_NAME)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_suffix(".part")
                shutil.copyfile(source, temporary)
                os.replace(temporary, target)
            except OSError as error:
                return False, f"مش قادر أحفظ الموديل: {error}"
            return True, f"موديل تتبّع الوجه اتسطّب في {target.relative_to(self.root)}"
        return False, "الموديل لازم يكون ZIP لموديل Vosk، أو ملف .task / .tflite لتتبّع الوجه."

    # -- the two archives ------------------------------------------------------
    def _manifest(self, kind: str) -> dict[str, Any]:
        from core import updater
        return {"format": kind, "version": FORMAT_VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "app": "echo", "app_version": updater.version(self.root)}

    def export_learning(self, target=None) -> tuple[bool, str, Path | None]:
        target = Path(target) if target else self._default_target("echo-learning")
        self._flush()
        counts = {"prompts": len(self.rt.memory.pairs), "words": self.rt.lexicon.stats()["words"],
                  "lines": self.rt.dictionary.stats()["lines"]}
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(MANIFEST, json.dumps({**self._manifest(LEARNING_FORMAT), "counts": counts},
                                                      ensure_ascii=False, indent=1))
                for name in LEARNING_FILES:
                    source = self.root / name
                    if source.is_file():
                        archive.write(source, name)
        except OSError as error:
            return False, f"مش قادر أكتب الملف: {error}", None
        return True, f"بيانات التعلّم اتصدّرت ({counts['prompts']} سطر ذاكرة، {counts['words']} كلمة).", target

    def export_everything(self, target=None) -> tuple[bool, str, Path | None]:
        target = Path(target) if target else self._default_target("echo-backup")
        self._flush()
        models = self.model_list()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                manifest = {**self._manifest(BACKUP_FORMAT),
                            "counts": {"prompts": len(self.rt.memory.pairs),
                                       "themes": len(list((self.root / "themes").glob("*.json"))),
                                       "skills": len(list((self.root / "skills").glob("*.py"))),
                                       "models": len(models)}}
                archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
                for name in BACKUP_FILES:
                    if name == "models/list.json":
                        archive.writestr(name, json.dumps(models, ensure_ascii=False, indent=1))
                        continue
                    source = self.root / name
                    if source.is_file() and source.stat().st_size <= MAX_MEMBER_BYTES:
                        archive.write(source, name)
                for folder in BACKUP_FOLDERS:
                    for item in sorted((self.root / folder).glob("*")):
                        if item.is_file() and not item.name.startswith(".") and item.stat().st_size <= MAX_MEMBER_BYTES:
                            archive.write(item, f"{folder}/{item.name}")
        except OSError as error:
            return False, f"مش قادر أكتب الملف: {error}", None
        return True, "النسخة الكاملة اتصدّرت.", target

    def model_list(self) -> list[dict]:
        """What models are installed, as a list (the files themselves are never in an archive)."""
        found: list[dict] = []
        base = self.root / "models"
        try:
            from senses import stt
            for entry in self._vosk_folders(base):
                found.append({"kind": "vosk", "name": entry.name,
                              "path": str(entry.relative_to(self.root)).replace("\\", "/"),
                              "size": _size(entry)})
        except Exception:
            pass
        face = base / "face_landmarker.task"
        if face.is_file():
            found.append({"kind": "face", "name": "face_landmarker.task", "path": "models/face_landmarker.task",
                          "size": face.stat().st_size})
        return found

    @staticmethod
    def _vosk_folders(base: Path) -> list[Path]:
        from senses import stt
        found: list[Path] = []
        if not base.is_dir():
            return found
        vosk = base / "vosk"
        if vosk.is_dir():
            if (vosk / "am").is_dir() or stt.find_model(vosk) is not None:
                found.append(vosk)
            for child in sorted(vosk.iterdir()):
                if child.is_dir() and stt.find_model(child) is not None:
                    found.append(child)
        return found

    # -- reading an archive ----------------------------------------------------
    def _open_archive(self, source, expected: str) -> tuple[Any, dict, str]:
        source = Path(source)
        try:
            if source.stat().st_size > MAX_ARCHIVE_BYTES:
                return None, {}, "الملف كبير أوي."
        except OSError as error:
            return None, {}, f"مش قادر أقرا الملف: {error}"
        try:
            archive = zipfile.ZipFile(source)
        except (zipfile.BadZipFile, OSError):
            return None, {}, "الملف مش ZIP صالح (يمكن ناقص أو اتغيّر)."
        names = archive.namelist()
        if len(names) > MAX_MEMBERS:
            archive.close()
            return None, {}, "الملف فيه ملفات كتير أوي."
        if MANIFEST not in names:
            archive.close()
            return None, {}, "ده مش أرشيف echo (مفيش manifest.json جواه)."
        try:
            manifest = json.loads(archive.read(MANIFEST).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            archive.close()
            return None, {}, "manifest.json جوه الملف تالف."
        if not isinstance(manifest, dict) or manifest.get("format") != expected:
            archive.close()
            return None, {}, ("ده أرشيف نوع تاني، مش " +
                              ("بيانات تعلّم echo." if expected == LEARNING_FORMAT else "نسخة echo كاملة."))
        if int(manifest.get("version", 0) or 0) != FORMAT_VERSION:
            archive.close()
            return None, {}, (f"النسخة دي من صيغة أقدم أو أحدث (v{manifest.get('version')}) "
                              f"وecho ده بيقرا v{FORMAT_VERSION}.")
        return archive, manifest, ""

    def _extract(self, archive: zipfile.ZipFile, target: Path, wanted: tuple[str, ...]) -> list[str]:
        """Extract only the members echo knows, never a path that escapes the folder."""
        taken: list[str] = []
        for member in archive.infolist():
            name = member.filename.replace("\\", "/")
            if name == MANIFEST or name.endswith("/"):
                continue
            if member.file_size > MAX_MEMBER_BYTES:
                continue
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                continue
            if not _wanted(name, wanted):
                continue
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, destination.open("wb") as output:
                shutil.copyfileobj(source, output)
            taken.append(name)
        return taken

    def import_learning(self, source) -> tuple[bool, str]:
        archive, manifest, problem = self._open_archive(source, LEARNING_FORMAT)
        if archive is None:
            return False, problem
        staging = Path(tempfile.mkdtemp(prefix="echo-learning-"))
        try:
            taken = self._extract(archive, staging, LEARNING_FILES)
        finally:
            archive.close()
        try:
            if not taken:
                return False, "الأرشيف مفيهوش بيانات تعلّم."
            applied = self._apply_learning(staging)
            if not applied:
                return True, "الأرشيف مقروء، ومفيش فيه حاجة جديدة تضاف."
            return True, "بيانات التعلّم رجعت: " + applied
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _apply_learning(self, staging: Path) -> str:
        parts: list[str] = []
        pairs_file = staging / "memory" / "pairs.json"
        if pairs_file.is_file():
            data, error = _read_json(pairs_file)
            pairs, problem = normalise_memory(data) if data is not None else ({}, error)
            if pairs:
                added = self.rt.memory.merge(pairs)
                self.rt.memory.save()
                parts.append(f"{len(pairs)} سطر ذاكرة ({added} جديد)")
        lexicon_file = staging / "memory" / "lexicon.json"
        if lexicon_file.is_file():
            data, _ = _read_json(lexicon_file)
            if isinstance(data, dict):
                added = self.rt.lexicon.absorb(data)
                if added:
                    self.rt.lexicon.save()
                    parts.append(f"{added} كلمة جديدة")
        dictionary_file = staging / "memory" / "dictionary.json"
        if dictionary_file.is_file():
            data, _ = _read_json(dictionary_file)
            if isinstance(data, dict):
                added = self.rt.dictionary.absorb(data)
                if added:
                    self.rt.dictionary.save()
                    parts.append(f"{added} جملة مولّدة")
        pending_file = staging / "memory" / "pending.json"
        if pending_file.is_file():
            data, _ = _read_json(pending_file)
            if isinstance(data, dict) and hasattr(self.rt.lexicon, "merge_pending"):
                added = self.rt.lexicon.merge_pending(data)
                if added:
                    parts.append(f"{added} كلمة مستنية")
        usage_file = staging / "data" / "usage.json"
        if usage_file.is_file():
            data, _ = _read_json(usage_file)
            counts = (data or {}).get("counts") if isinstance(data, dict) else None
            if isinstance(counts, dict):
                merged = self.rt.usage.merge(counts)
                if merged:
                    parts.append(f"{merged} عدّاد استخدام")
        log_file = staging / "memory" / "log.jsonl"
        if log_file.is_file():
            lines = _tail_lines(log_file, MAX_MEMORY_ENTRIES)
            if lines:
                target = self.root / "memory" / "log.jsonl"
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as handle:
                    for line in lines:
                        handle.write(line + "\n")
                parts.append(f"{len(lines)} سطر سجل")
        self.rt.reload_learning()
        return "، ".join(parts)

    def import_everything(self, source) -> tuple[bool, str]:
        archive, manifest, problem = self._open_archive(source, BACKUP_FORMAT)
        if archive is None:
            return False, problem
        staging = Path(tempfile.mkdtemp(prefix="echo-backup-"))
        try:
            taken = self._extract(archive, staging, tuple(BACKUP_FILES) + BACKUP_FOLDERS)
        finally:
            archive.close()
        try:
            if not taken:
                return False, "النسخة مفيهاش أي ملف echo."
            # check every part before anything is written
            settings = None
            settings_file = staging / "config" / "settings.json"
            if settings_file.is_file():
                data, error = _read_json(settings_file)
                if data is None:
                    return False, f"الإعدادات جوه النسخة تالفة: {error}"
                if not isinstance(data, dict):
                    return False, "الإعدادات جوه النسخة مش شكل settings.json."
                settings = data
            themes = [p for p in sorted((staging / "themes").glob("*.json"))] if (staging / "themes").is_dir() else []
            for path in themes:
                data, error = _read_json(path)
                if not isinstance(data, dict):
                    return False, f"ثيم تالف جوه النسخة ({path.name}): {error or 'مش JSON object'}"
            skills = [p for p in sorted((staging / "skills").glob("*.py"))] if (staging / "skills").is_dir() else []
            for path in skills:
                try:
                    compile(path.read_text(encoding="utf-8"), path.name, "exec")
                except (SyntaxError, UnicodeDecodeError) as error:
                    return False, f"مهارة تالفة جوه النسخة ({path.name}): {error}"

            report: list[str] = []
            if settings is not None:
                self._restore_settings(settings)
                report.append("الإعدادات")
            copied_themes = self._restore_themes(themes)
            if copied_themes:
                report.append(f"{copied_themes} ثيم")
            copied_skills = self._restore_skills(skills)
            if copied_skills:
                report.append(f"{copied_skills} مهارة")
            learning = self._apply_learning(staging)
            if learning:
                report.append(learning)
            chat_file = staging / "data" / "chat.json"
            if chat_file.is_file():
                data, _ = _read_json(chat_file)
                if isinstance(data, list):
                    added = self.chat_log.merge(data) if self.chat_log is not None else 0
                    if added:
                        report.append(f"{added} رسالة")
            models_file = staging / "models" / "list.json"
            models = []
            if models_file.is_file():
                data, _ = _read_json(models_file)
                models = [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []
                if models:
                    _write_json(self.root / "models" / "list.json", models)
            if not report:
                return True, "كل حاجة في النسخة موجودة عندك بالفعل، فمفيش حاجة اتغيرت."
            message = "رجعت النسخة: " + "، ".join(report) + "."
            if models:
                message += (f" الموديلات مش جوه النسخة (كان فيها {len(models)}): نزّلها تاني من صفحة الصوت والكاميرا.")
            return True, message
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _restore_settings(self, archived: dict) -> None:
        merged = config_module._merge(config_module.DEFAULTS, archived)      # same merge a normal start uses
        target = self.root / "config" / "settings.json"
        try:
            if target.is_file():
                shutil.copy2(target, target.with_name(f"settings.json.bak-{_stamp()}"))
        except OSError:
            pass
        config_module.save(merged, target)
        self.rt.settings.clear()
        self.rt.settings.update(merged)

    def _restore_themes(self, paths_in: list[Path]) -> int:
        folder = self.root / "themes"
        folder.mkdir(parents=True, exist_ok=True)
        copied = 0
        for source in paths_in:
            target = folder / source.name
            if target.exists():
                continue                      # a theme with that name is already here: keep it
            shutil.copy2(source, target)
            copied += 1
        if copied and self.themes is not None:
            self.themes.load()
        return copied

    def _restore_skills(self, paths_in: list[Path]) -> int:
        copied = 0
        for source in paths_in:
            ok, _ = self.rt.skills.add_file(source)
            copied += 1 if ok else 0
        return copied


def _wanted(name: str, wanted: tuple[str, ...]) -> bool:
    """Is this archive member one echo knows? A folder name matches everything inside it."""
    for want in wanted:
        if name == want:
            return True
        if want.endswith("/") and name.startswith(want):
            return True
        if name.startswith(want + "/"):
            return True
    return False


def _size(path: Path) -> int:
    total = 0
    try:
        for item in Path(path).rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    except OSError:
        pass
    return total


def _tail_lines(path: Path, limit: int) -> list[str]:
    """The last `limit` non-empty lines of a jsonl file, as text."""
    try:
        with Path(path).open(encoding="utf-8", errors="replace") as handle:
            lines = [line.strip() for line in handle if line.strip()]
    except OSError:
        return []
    return lines[-limit:]
