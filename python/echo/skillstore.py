"""Skills as packages: import, export, verify and update.

A skill is a folder with a ``manifest.json``. This module turns that folder
into a zip, brings a zip back in, checks whether a skill is signed by a key the
app trusts, and updates a skill from its own release source.

A skill that wants updates declares where they come from in its manifest::

    "update": {"repo": "Meto-ce/echo-skill-media"}      # GitHub releases
    "update": {"url": "https://example.com/media.json"} # {"version","zip"}

A signed skill carries::

    "signature": {"algo": "rsa-sha256", "key": "echo-1", "value": "<base64>"}

The signed bytes are ``folder_digest()``: every file's path and SHA-256, sorted,
joined by newlines. The manifest is part of that digest too, as its own canonical
form with the signature block removed, so the permissions a skill declares are
covered by the signature: editing them after the fact stops it verifying.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

MANIFEST = "manifest.json"
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
API = "https://api.github.com/repos/{repo}/releases"
SKIP = {"signature.json"}
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class PackageError(Exception):
    pass


# -- versions --------------------------------------------------------------
NUMBER = re.compile(r"^[^\d]{0,4}(\d+)(?:\.(\d+))?(?:\.(\d+))?")
VERSION_IN_NAME = re.compile(r"-(\d+(?:\.\d+){0,2})\.zip$", re.I)


def _version_in_name(name: str) -> str:
    """The version a skill zip's file name declares, or "" when it names none."""
    match = VERSION_IN_NAME.search(str(name or ""))
    return match.group(1) if match else ""


def version_of(text) -> tuple:
    match = NUMBER.match(str(text or "").strip())
    if not match:
        return (0, 0, 0)
    parts = [int(part or 0) for part in match.groups()]
    return (parts[0], parts[1], parts[2])


def newer(candidate, current) -> bool:
    return version_of(candidate) > version_of(current)


# -- what a signature covers ----------------------------------------------
def manifest_digest(manifest: dict) -> str:
    """The manifest on its own, minus the signature that describes it."""
    clean = {key: value for key, value in dict(manifest or {}).items() if key != "signature"}
    return hashlib.sha256(json.dumps(clean, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def folder_digest(folder: Path, manifest: dict | None = None) -> str:
    """One hash over every file in the skill, paths included."""
    folder = Path(folder)
    lines = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(folder).as_posix()
        if relative in SKIP or "__pycache__" in relative:
            continue
        if relative == MANIFEST:
            # Without the manifest in hand there is nothing to canonicalise, and
            # hashing the file would fold the signature into its own input.
            if manifest is not None:
                lines.append(f"{relative}\0{manifest_digest(manifest)}")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{relative}\0{digest}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _rsa_verify(message: bytes, signature: bytes, n_hex: str, exponent: int) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256, verify only: no private key here."""
    try:
        modulus = int(str(n_hex), 16)
        size = (modulus.bit_length() + 7) // 8
        if len(signature) != size or modulus <= 0:
            return False
        value = pow(int.from_bytes(signature, "big"), int(exponent), modulus)
        expected = (b"\x00\x01" + b"\xff" * (size - 3 - len(SHA256_PREFIX) - 32)
                    + b"\x00" + SHA256_PREFIX + hashlib.sha256(message).digest())
        return value.to_bytes(size, "big") == expected
    except (ValueError, TypeError):
        return False


def trusted_keys(extra=None) -> dict:
    """Keys the app accepts as official: built-in table, plus settings."""
    from . import keys as keyfile
    table = dict(getattr(keyfile, "OFFICIAL", {}) or {})
    for name, entry in (extra or {}).items():
        if isinstance(entry, dict) and entry.get("n"):
            table[str(name)] = entry
    return table


def verify(folder: Path, manifest: dict, trusted=None) -> dict:
    """official when a trusted key signed it, unofficial otherwise - and why."""
    block = manifest.get("signature")
    if not isinstance(block, dict) or not block.get("value"):
        return {"kind": "unofficial", "reason": "not signed", "key": ""}
    algo = str(block.get("algo") or "rsa-sha256")
    if algo != "rsa-sha256":
        return {"kind": "unofficial", "reason": f"unknown algorithm {algo}", "key": ""}
    name = str(block.get("key") or "")
    table = trusted_keys(trusted)
    key = table.get(name)
    if not key:
        return {"kind": "unofficial", "reason": f"key {name} is not trusted", "key": name}
    try:
        signature = base64.b64decode(str(block["value"]), validate=True)
    except (ValueError, TypeError):
        return {"kind": "unofficial", "reason": "signature is not base64", "key": name}
    message = folder_digest(folder, manifest).encode("ascii")
    if not _rsa_verify(message, signature, str(key.get("n", "")), int(key.get("e", 65537))):
        return {"kind": "unofficial", "reason": "signature does not match", "key": name}
    return {"kind": "official", "reason": f"signed by {name}", "key": name}


# -- what the screen calls a skill -----------------------------------------
# Two words, and only two, because the question a person asks is "did this come
# from echo or not". Both are decided by the signature: a skill no trusted key
# signed is unofficial even when it shipped inside the app.
TIER_WORDS = {"official": ("Official", "رسمي"), "unofficial": ("Unofficial", "غير رسمي")}


def tier(kind: str) -> str:
    """The tier a trust kind shows as: official, or unofficial."""
    return "official" if str(kind or "") == "official" else "unofficial"


def tier_label(kind: str, language: str = "en") -> str:
    """The word itself, in the language the interface is speaking."""
    english, arabic = TIER_WORDS[tier(kind)]
    return arabic if str(language or "").lower().startswith("ar") else english


# -- zips ------------------------------------------------------------------
def read_package(zip_path) -> tuple:
    """The manifest inside a skill zip and the folder prefix it sits under."""
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise PackageError("no such file")
    try:
        with zipfile.ZipFile(zip_path) as bundle:
            names = [name for name in bundle.namelist() if not name.endswith("/")]
            for candidate in (MANIFEST, *[n for n in names if n.endswith("/" + MANIFEST)]):
                if candidate not in names:
                    continue
                prefix = candidate[: -len(MANIFEST)].rstrip("/")
                if prefix.count("/") > 1:
                    continue
                manifest = json.loads(bundle.read(candidate).decode("utf-8-sig"))
                if not isinstance(manifest, dict):
                    raise PackageError("manifest is not an object")
                return manifest, prefix
    except zipfile.BadZipFile as exc:
        raise PackageError(f"not a zip: {exc}") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise PackageError(f"manifest.json: {exc}") from exc
    raise PackageError("no manifest.json in that zip")


def looks_like_skill(zip_path) -> bool:
    try:
        read_package(zip_path)
        return True
    except PackageError:
        return False


def _safe_extract(bundle: zipfile.ZipFile, target: Path) -> None:
    target = target.resolve()
    for member in bundle.infolist():
        name = member.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/"):
            raise PackageError(f"unsafe path in zip: {member.filename}")
        if member.is_dir():
            continue
        out = (target / name).resolve()
        if target not in out.parents and out != target:
            raise PackageError(f"unsafe path in zip: {member.filename}")
        out.parent.mkdir(parents=True, exist_ok=True)
        with bundle.open(member) as source, open(out, "wb") as handle:
            shutil.copyfileobj(source, handle)


def install_package(zip_path, skills_root: Path, backups: Path, trusted=None) -> dict:
    """Unpack a skill zip into the skills folder, keeping the old version."""
    skills_root = Path(skills_root)
    manifest, prefix = read_package(zip_path)
    ident = str(manifest.get("id") or "").strip()
    if not SAFE_ID.match(ident):
        raise PackageError(f"bad skill id: {ident!r}")
    version = str(manifest.get("version") or "0.0.0")
    with tempfile.TemporaryDirectory(prefix="echo-skill-") as staging:
        staging_path = Path(staging)
        with zipfile.ZipFile(zip_path) as bundle:
            _safe_extract(bundle, staging_path)
        source = staging_path / prefix if prefix else staging_path
        if not (source / MANIFEST).is_file():
            raise PackageError("the zip has no manifest.json at its top")
        verdict = verify(source, manifest, trusted)
        target = skills_root / ident
        backups = Path(backups)
        previous = ""
        if target.is_dir():
            previous = str(json.loads((target / MANIFEST).read_text(encoding="utf-8")).get(
                "version", "0.0.0")) if (target / MANIFEST).is_file() else "unknown"
            backups.mkdir(parents=True, exist_ok=True)
            saved = backups / f"{ident}-{previous}-{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.copytree(target, saved)
            shutil.rmtree(target)
        skills_root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
    return {"id": ident, "name": str(manifest.get("name") or ident), "version": version,
            "previous": previous, "kind": verdict["kind"], "reason": verdict["reason"]}


def export_package(folder: Path, out_dir: Path) -> Path:
    """Zip a skill folder the way it can be imported again."""
    folder = Path(folder)
    manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    ident = str(manifest.get("id") or folder.name)
    version = str(manifest.get("version") or "0.0.0")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{ident}-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or "__pycache__" in path.as_posix():
                continue
            bundle.write(path, f"{ident}/{path.relative_to(folder).as_posix()}")
    return target


# -- updates ---------------------------------------------------------------
class SkillUpdates:
    """Each skill updates from its own source, in the background."""

    def __init__(self, skills_root, data_dir, trusted=None, default_repo="") -> None:
        self.skills_root = Path(skills_root)
        self.data = Path(data_dir)
        self.trusted = trusted or {}
        self.default_repo = str(default_repo or "")
        self.status = ""              # one line for the manager
        self.busy = False
        self.found = {}               # skill id -> {"version","zip","repo"}
        self.on_change = None
        self._load()

    # -- remembered results ------------------------------------------------
    def _stamp(self) -> Path:
        return self.data / "skill-updates.json"

    def _load(self) -> None:
        try:
            saved = json.loads(self._stamp().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(saved, dict):
            self.found = {k: v for k, v in (saved.get("found") or {}).items()
                          if isinstance(v, dict)}

    def _save(self) -> None:
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            self._stamp().write_text(json.dumps({"checked": time.time(), "found": self.found},
                                                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _changed(self) -> None:
        hook = self.on_change
        if callable(hook):
            try:
                hook()
            except Exception:      # noqa: BLE001 - a redraw must never break an update
                pass

    # -- checking ----------------------------------------------------------
    def available(self, skill) -> dict | None:
        found = self.found.get(getattr(skill, "id", ""))
        if not found:
            return None
        return found if newer(found.get("version", ""), getattr(skill, "version", "0.0.0")) else None

    def check_all(self, skills) -> None:
        if self.busy:
            return
        targets = [skill for skill in skills if self.source_of(skill)]
        if not targets:
            self.status = "No skill says where its updates come from"
            self._changed()
            return
        self.busy = True
        self.status = "Checking skills"
        threading.Thread(target=self._check_worker, args=(targets,), name="echo-skill-updates",
                         daemon=True).start()

    def source_of(self, skill) -> dict:
        """A skill's own source, or its own zip in the app's releases."""
        block = (getattr(skill, "manifest", {}) or {}).get("update")
        if isinstance(block, dict) and (block.get("repo") or block.get("url")):
            return block
        if self.default_repo:
            return {"repo": self.default_repo,
                    "asset": str(block.get("asset") if isinstance(block, dict) else "")
                    or f"{getattr(skill, 'id', '')}.zip", "exact": True}
        return {}

    def _check_worker(self, skills) -> None:
        try:
            for skill in skills:
                try:
                    self._check_one(skill)
                except Exception:  # noqa: BLE001 - one bad source is not the others' problem
                    continue
            count = len([1 for skill in skills if self.available(skill)])
            self.status = (f"{count} update{'s' if count != 1 else ''} ready" if count
                           else "Every skill is up to date")
            self._save()
        finally:
            self.busy = False
            self._changed()

    def _check_one(self, skill) -> None:
        source = self.source_of(skill)
        found = None
        if source.get("repo"):
            found = self._from_github(str(source["repo"]), str(source.get("asset") or ""),
                                      bool(source.get("exact")))
        elif source.get("url"):
            found = self._from_json(str(source["url"]))
        if found and newer(found.get("version", ""), getattr(skill, "version", "0.0.0")):
            self.found[skill.id] = found
        else:
            self.found.pop(skill.id, None)

    def _from_github(self, repo: str, wanted: str, exact: bool = False) -> dict | None:
        request = urllib.request.Request(
            API.format(repo=repo),
            headers={"Accept": "application/vnd.github+json", "User-Agent": "echo-notch"})
        with urllib.request.urlopen(request, timeout=20) as answer:
            releases = json.loads(answer.read().decode("utf-8", "replace"))
        best = None
        for release in releases if isinstance(releases, list) else []:
            if release.get("draft") or release.get("prerelease"):
                continue
            tag = str(release.get("tag_name") or release.get("name") or "")
            name, url = self._asset(release, wanted, exact)
            if not url:
                continue
            version = tag
            if exact:
                # A skill's own zip carries its own version in the file name
                # (media-1.2.0.zip). The app's release tag is not the skill's
                # version, and using it would reinstall the same zip forever.
                version = _version_in_name(name)
                if not version:
                    continue
            if best is None or newer(version, best.get("version", "")):
                best = {"version": version, "zip": url, "repo": repo,
                        "notes": str(release.get("body") or "")[:400]}
        return best if best and best.get("zip") else None

    @staticmethod
    def _asset(release: dict, wanted: str, exact: bool = False) -> tuple:
        """The asset to download and its file name."""
        assets = [a for a in (release.get("assets") or []) if isinstance(a, dict)]
        base = wanted.lower()
        base = base[:-4] if base.endswith(".zip") else base
        for asset in assets:
            name = str(asset.get("name", ""))
            low = name.lower()
            if base and (low == wanted.lower()
                         or (exact and low.startswith(base + "-") and low.endswith(".zip"))):
                return name, str(asset.get("browser_download_url", ""))
        if exact:
            return "", ""                # a skill's own zip, or nothing
        for asset in assets:
            name = str(asset.get("name", ""))
            if name.lower().endswith(".zip"):
                return name, str(asset.get("browser_download_url", ""))
        return "", ""

    def _from_json(self, url: str) -> dict | None:
        request = urllib.request.Request(url, headers={"User-Agent": "echo-notch"})
        with urllib.request.urlopen(request, timeout=20) as answer:
            data = json.loads(answer.read().decode("utf-8", "replace"))
        if not isinstance(data, dict) or not data.get("zip"):
            return None
        return {"version": str(data.get("version") or ""), "zip": str(data["zip"]),
                "repo": "", "notes": str(data.get("notes") or "")[:400]}

    # -- installing --------------------------------------------------------
    def install(self, skill) -> dict | None:
        found = self.available(skill)
        if not found:
            return None
        target = self.data / "skill-updates" / f"{skill.id}-{found.get('version', 'new')}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(str(found.get("zip", "")),
                                         headers={"User-Agent": "echo-notch"})
        with urllib.request.urlopen(request, timeout=120) as answer, open(target, "wb") as out:
            shutil.copyfileobj(answer, out)
        where = Path(getattr(skill, "folder", self.skills_root)).parent
        result = install_package(target, where, self.data / "skill-backups", self.trusted)
        self.found.pop(skill.id, None)
        self._save()
        self.status = f"{result['name']} {result['version']} installed"
        self._changed()
        return result
