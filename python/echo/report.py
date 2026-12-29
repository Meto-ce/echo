"""Self-contained HTML pages: health reports, plans and documents.

Everything that came from the machine or from a reply is escaped before it goes
in, and the page carries no script and loads nothing from outside.
"""
from __future__ import annotations

import datetime
import html
import os
import re
import webbrowser
from pathlib import Path

CSS = """
:root{--bg:#f4f5f8;--card:#fff;--text:#151823;--muted:#687087;--line:#e4e7ef;--accent:#4c6fff;
--ok:#0f9f6e;--warn:#b7791f;--bad:#d64545;--unknown:#8a90a2}
@media (prefers-color-scheme:dark){:root{--bg:#0b0e14;--card:#151a25;--text:#eef1f7;--muted:#929ab0;
--line:#252c3c;--accent:#7b96ff;--ok:#34d399;--warn:#fbbf24;--bad:#f87171;--unknown:#7d859b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.65 "Segoe UI",system-ui,sans-serif;padding:32px 16px}
main{max-width:820px;margin:auto}h1{font-size:28px;margin:0 0 4px;line-height:1.3}
h2{font-size:18px;margin:28px 0 8px}.muted{color:var(--muted)}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:12px 0}
.row{display:flex;gap:12px;align-items:flex-start}.row>div{flex:1;min-width:0;overflow-wrap:anywhere}
.tag{font-size:12px;font-weight:600;border-radius:20px;padding:2px 10px;border:1px solid currentColor;white-space:nowrap}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}.unknown{color:var(--unknown)}
.score{font-size:52px;font-weight:700;line-height:1}
.bar{height:8px;background:var(--line);border-radius:8px;overflow:hidden;margin:12px 0}
.bar i{display:block;height:100%;background:var(--accent)}
pre{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:12px;overflow:auto;direction:ltr;text-align:left}
ul{padding-inline-start:22px}
"""


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def page(title: str, body: str, lang: str = "ar", subtitle: str = "") -> str:
    direction = "rtl" if lang == "ar" else "ltr"
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    return (f'<!doctype html><html lang="{lang}" dir="{direction}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<title>{esc(title)}</title><style>{CSS}</style></head><body><main>"
            f"<h1>{esc(title)}</h1><div class='muted'>{esc(subtitle + ' · ' if subtitle else '')}"
            f"echo · {stamp}</div>{body}</main></body></html>")


def _inline(text: str) -> str:
    out = esc(text)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    return re.sub(r"`([^`]+)`", r"<code dir='ltr'>\1</code>", out)


def markdown(text: str) -> str:
    """The small part of markdown a report needs: headings, lists, code, text."""
    out, items, code = [], [], None

    def flush():
        if items:
            out.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in str(text or "").replace("\r", "").split("\n"):
        if line.strip().startswith("```"):
            flush()
            if code is None:
                code = []
            else:
                out.append("<pre>" + esc("\n".join(code)) + "</pre>")
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        heading = re.match(r"^(#{1,4})\s+(.*)", line)
        bullet = re.match(r"^\s*(?:[-*•]|\d+\.)\s+(.*)", line)
        if bullet:
            items.append(bullet.group(1))
            continue
        flush()
        if heading:
            out.append(f"<h2>{_inline(heading.group(2))}</h2>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    flush()
    if code is not None:
        out.append("<pre>" + esc("\n".join(code)) + "</pre>")
    return "".join(out)


def slug(text: str, fallback: str = "report") -> str:
    name = re.sub(r"[^\w\-]+", "-", str(text or ""), flags=re.UNICODE).strip("-_")[:48]
    return name or fallback


def save(data_dir, stem: str, content: str) -> Path:
    folder = Path(data_dir) / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / f"{slug(stem)}-{stamp}.html"
    number = 1
    while target.exists():
        number += 1
        target = folder / f"{slug(stem)}-{stamp}-{number}.html"
    target.write_text(content, encoding="utf-8")
    return target


def open_file(path) -> bool:
    """Show a file or folder with whatever Windows opens it with."""
    try:
        if hasattr(os, "startfile"):
            os.startfile(str(path))                              # noqa: S606
            return True
        return bool(webbrowser.open(Path(path).resolve().as_uri()))
    except (OSError, ValueError, webbrowser.Error):
        return False
