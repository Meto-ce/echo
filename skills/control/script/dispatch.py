"""Reading the catalogue, checking it against the code, and running one call.

The catalogue (``capabilities.json``, beside the manifest) is the contract:
every capability names the file and the function that carries it, the
parameters it takes, what it returns and whether it is safe or needs his
«تأكيد». ``check()`` walks it in both directions - every listed capability must
exist in the code, and every public function in a capability file must be
listed - so the file cannot drift away from what actually runs.

A call always goes through the same three steps: the catalogue decides whether
the capability may run now, the guard decides whether the path and his
confirmation allow it, and only then is the function called. The dispatcher
never imports another skill and never touches the machine itself.
"""
from __future__ import annotations

import importlib
import inspect
import json
import time
from pathlib import Path

TIERS = ("read", "control", "confirm")
CAP_FILE = "capabilities.json"
HELPERS = ("__init__", "dispatch", "main")
PACKAGE = __package__ or "echo_control"


class CatalogueError(Exception):
    """The catalogue is missing or unreadable: nothing may run."""


def _signature(fn) -> tuple:
    """(every parameter a capability takes, the ones without a default)."""
    names, required = [], []
    for name, item in inspect.signature(fn).parameters.items():
        if name in ("ctx", "guard"):
            continue
        if item.kind in (item.VAR_KEYWORD, item.VAR_POSITIONAL):
            continue
        names.append(name)
        if item.default is inspect.Parameter.empty:
            required.append(name)
    return names, required


class Dispatcher:
    """The catalogue, the code it describes, and the one way to call it."""

    def __init__(self, folder, ctx=None, logger=None) -> None:
        self.folder = Path(folder)                 # the skill's script/ folder
        self.cap_file = self.folder.parent / CAP_FILE
        self.ctx = ctx
        self.logger = logger
        self.modules = {}
        self.catalogue = {}
        self.problems = []
        self._load()

    # -- loading ----------------------------------------------------------
    def _load(self) -> None:
        self.modules = {}
        for path in sorted(self.folder.glob("*.py")):
            if path.stem in HELPERS or path.stem.startswith("_"):
                continue
            self.modules[path.stem] = importlib.import_module(f"{PACKAGE}.{path.stem}")
        self.catalogue = self._read()
        self.problems = self.check()

    def _read(self) -> dict:
        try:
            data = json.loads(self.cap_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CatalogueError(f"{CAP_FILE}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("capabilities"), dict):
            raise CatalogueError(f"{CAP_FILE}: مفيش قايمة capabilities")
        return data

    # -- the catalogue and the code, both ways ----------------------------
    def check(self) -> list:
        problems = []
        listed = set()
        for cap, spec in (self.catalogue.get("capabilities") or {}).items():
            if not isinstance(spec, dict):
                problems.append(f"{cap}: مش وصف")
                continue
            listed.add(cap)
            module = self.modules.get(str(spec.get("file") or "").removesuffix(".py"))
            function = str(spec.get("function") or "")
            if module is None:
                problems.append(f"{cap}: مفيش ملف {spec.get('file')}")
                continue
            fn = getattr(module, function, None)
            if not callable(fn):
                problems.append(f"{cap}: مفيش دالة {function} في {spec.get('file')}")
                continue
            names, required = _signature(fn)
            declared = spec.get("params") or {}
            if set(names) != set(declared):
                problems.append(f"{cap}: الكتالوج {sorted(declared)} والكود {sorted(names)}")
            for name in required:
                if not (declared.get(name) or {}).get("required"):
                    problems.append(f"{cap}: {name} لازم في الكود ومش مكتوب كده")
            for name, item in declared.items():
                if isinstance(item, dict) and item.get("required") and name not in required:
                    problems.append(f"{cap}: {name} مكتوب لازم وليه قيمة افتراضية")
            if spec.get("tier") not in TIERS:
                problems.append(f"{cap}: tier مش معروف {spec.get('tier')!r}")
            tiers = list(spec.get("tiers") or [])
            for tier in tiers:
                if tier not in TIERS:
                    problems.append(f"{cap}: tier مش معروف {tier!r}")
            if len(tiers) > 1 and not callable(getattr(module, function + "_tier", None)):
                problems.append(f"{cap}: معلن أكتر من tier ومفيش {function}_tier")
        for name, module in self.modules.items():
            for attr, value in vars(module).items():
                if not inspect.isfunction(value) or value.__module__ != module.__name__:
                    continue
                if attr.startswith("_") or attr.endswith("_tier"):
                    continue
                if f"{name}.{attr}" not in listed:
                    problems.append(f"{name}.{attr}: في الكود ومش في {CAP_FILE}")
        described = {str(entry.get("file") or "") for entry in self.catalogue.get("files") or []
                     if isinstance(entry, dict)}
        for name in self.modules:
            if f"{name}.py" not in described:
                problems.append(f"{name}.py: في المهارة ومش في {CAP_FILE}")
        for entry in described:
            if entry and not (self.folder / entry).is_file():
                problems.append(f"{entry}: مكتوب في {CAP_FILE} ومش في المهارة")
        return problems

    # -- what the catalogue says -----------------------------------------
    def ids(self) -> list:
        return sorted(self.catalogue.get("capabilities") or {})

    def spec(self, cap: str) -> dict:
        found = (self.catalogue.get("capabilities") or {}).get(str(cap or ""))
        return found if isinstance(found, dict) else {}

    def summary(self) -> list:
        """Every capability, in file order, for the thread and for mock."""
        order = [str(entry.get("file") or "") for entry in self.catalogue.get("files") or []
                 if isinstance(entry, dict)]
        rows = []
        for cap, spec in (self.catalogue.get("capabilities") or {}).items():
            if isinstance(spec, dict):
                rows.append({"cap": cap, "tier": str(spec.get("tier") or ""),
                             "does": str(spec.get("does") or ""),
                             "file": str(spec.get("file") or "")})
        rows.sort(key=lambda row: (order.index(row["file"]) if row["file"] in order else 99,
                                   row["cap"]))
        return rows

    def tier(self, cap: str, params: dict | None = None, guard=None) -> str:
        """The tier this exact call needs: the catalogue's, narrowed by the code."""
        params = dict(params or {})
        spec = self.spec(cap)
        if not spec:
            return "confirm"
        tier = spec.get("tier") if spec.get("tier") in TIERS else "confirm"
        module = self.modules.get(str(spec.get("file") or "").removesuffix(".py"))
        hook = getattr(module, str(spec.get("function") or "") + "_tier", None)
        if callable(hook):
            names, _ = _signature(hook)
            args = {key: value for key, value in params.items() if key in names}
            try:
                wanted = hook(self.ctx, guard, **args)
            except Exception:                                  # noqa: BLE001 - tier must answer
                wanted = None
            if wanted in TIERS:
                tier = wanted
        outside = spec.get("tier_outside")
        if outside in TIERS and guard is not None:
            for key in ("path", "source", "destination"):
                raw = params.get(key)
                if raw and not guard.inside(raw):
                    return outside
        return tier

    def describe(self, cap: str, params: dict | None = None) -> str:
        spec = self.spec(cap)
        target = ""
        for key in ("command", "path", "source", "target", "name", "ident", "package",
                    "keys", "text", "code", "action"):
            value = (params or {}).get(key)
            if value not in (None, ""):
                target = " ".join(str(value).split())[:120]
                break
        does = str(spec.get("does") or "")
        if target:
            return f"{cap} — {target}"
        return f"{cap} — {does}" if does else str(cap)

    def hook(self, cap: str, kind: str, params: dict, guard):
        """What ``_<function><kind>`` beside a capability answers, or None."""
        spec = self.spec(cap)
        module = self.modules.get(str(spec.get("file") or "").removesuffix(".py"))
        hook = getattr(module, "_" + str(spec.get("function") or "") + kind, None)
        fn = getattr(module, str(spec.get("function") or ""), None)
        if not callable(hook) or not callable(fn):
            return None
        names, required = _signature(fn)
        if set(params) - set(names) or set(required) - set(params):
            return None
        try:
            return hook(self.ctx, guard, **params)
        except Exception:                                      # noqa: BLE001 - a hint, not a step
            return None

    # -- running ----------------------------------------------------------
    def call(self, cap: str, params: dict | None = None, guard=None, via: str = "echo") -> dict:
        started = time.monotonic()
        result = self._call(cap, dict(params or {}), guard)
        spent = int((time.monotonic() - started) * 1000)
        if self.logger is not None:
            try:
                self.logger({"cap": str(cap), "tier": self.tier(cap, params, guard),
                             "via": str(via), "ok": bool(result.get("ok")),
                             "held": bool(result.get("held")), "ms": spent,
                             "params": _brief(params), "out": str(result.get("out") or "")[:400]})
            except Exception:                                  # noqa: BLE001 - the log never breaks a step
                pass
        return result

    def _call(self, cap: str, params: dict, guard) -> dict:
        spec = self.spec(cap)
        if not spec:
            return {"ok": False, "out": f"إمكانية مش معروفة: {cap}", "unknown": True}
        module = self.modules.get(str(spec.get("file") or "").removesuffix(".py"))
        fn = getattr(module, str(spec.get("function") or ""), None)
        if not callable(fn):
            return {"ok": False, "out": f"{cap}: الكود مش موجود"}
        names, required = _signature(fn)
        extra = sorted(set(params) - set(names))
        if extra:
            return {"ok": False, "out": f"{cap}: معامل مش معروف: {', '.join(extra)}"}
        missing = [name for name in required if name not in params]
        if missing:
            return {"ok": False, "out": f"{cap}: ناقص {', '.join(missing)}"}
        tier = self.tier(cap, params, guard)
        if tier == "confirm" and not (guard is not None and guard.confirmed):
            return {"ok": False, "held": True, "tier": tier,
                    "out": f"{cap} محتاجة «تأكيد» منك قبل ما تتنفذ"}
        try:
            result = fn(self.ctx, guard, **params)
        except Exception as exc:                               # noqa: BLE001 - one capability only
            return {"ok": False, "out": f"{type(exc).__name__}: {exc}", "tier": tier}
        if not isinstance(result, dict):
            return {"ok": False, "out": f"{cap}: رجعت {type(result).__name__} مش نتيجة"}
        result.setdefault("ok", False)
        result["tier"] = tier
        return result


def _brief(params: dict | None) -> dict:
    """What goes in the log: the parameters, short enough to read back."""
    out = {}
    for key, value in (params or {}).items():
        text = str(value)
        out[str(key)] = text[:120]
    return out
