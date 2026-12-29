"""The check-up: read the whole machine once and say what needs attention."""
from __future__ import annotations


def scan(ctx, guard, open_report=False):
    """Read-only. Saves a page in data/reports and returns the short version."""
    from echo import health as core, report
    try:
        lang = str(ctx.skill_settings("instinct").get("language", "ar") or "ar")
    except Exception:                                  # noqa: BLE001 - no settings, Arabic
        lang = "ar"
    findings = core.evaluate(core.probe(guard.spawn), lang)
    if guard.stopped():
        return {"ok": False, "out": "الفحص اتوقف"}
    head = core.summarise(findings, lang)
    out, path = core.text(findings, lang), ""
    try:
        path = str(report.save(guard.data, "health", core.page(findings, lang)))
        out += f"\nالتقرير: {path}"
    except OSError as exc:
        out += f"\nمقدرتش أحفظ التقرير: {exc}"
    if path and str(open_report).lower() in ("true", "1", "yes"):
        report.open_file(path)
    return {"ok": head["score"] is not None, "out": out, "score": head["score"],
            "findings": findings, "path": path}
