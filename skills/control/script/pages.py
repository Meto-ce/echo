"""Documents: text with headings and lists, saved as a clean page."""
from __future__ import annotations


def create(ctx, guard, title, text, open_page=False):
    """Make a page in data/reports from light markdown."""
    from echo import report
    if not str(title or "").strip() or not str(text or "").strip():
        return {"ok": False, "out": "محتاج عنوان ونص"}
    try:
        path = report.save(guard.data, title,
                           report.page(str(title), "<div class='card'>" + report.markdown(text) + "</div>"))
    except OSError as exc:
        return {"ok": False, "out": f"مقدرتش أحفظ الصفحة: {exc}"}
    if str(open_page).lower() in ("true", "1", "yes"):
        report.open_file(path)
    return {"ok": True, "out": f"عملت الصفحة {path}", "path": str(path)}
