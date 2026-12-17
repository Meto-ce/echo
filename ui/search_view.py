"""
Search results in a bubble, the same window family as Settings.

Layout, top to bottom: the query box; a direct answer when there is one (calculation, Wikipedia, an
engine's instant answer, or the sentences most results agree on); filter chips by kind (video, code,
wiki, news...); the result cards with the query words highlighted; follow-up searches; the last queries
when the page is empty. Click a card to open the page, right-click for copy/open/search-this-site.

All the thinking is done by core.searchsmart before anything gets here: this file only draws.
"""
from __future__ import annotations

import html
import webbrowser

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QClipboard, QFontMetrics, QPainter, QPen, QTextDocument, QTextOption
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea, QVBoxLayout,
                               QWidget)

from core import searchsmart
from core.i18n import tr, tr_text
from core.textnorm import is_arabic
from ui.badge import draw_badge
from ui.bubble import Bubble
from ui.controls import IconButton, Pill
from ui.theme import qcolor

PAD = 14


def _doc(text: str, terms: list[str], font, colour: str, hi: str, width: float) -> QTextDocument:
    """A rich-text document of `text` with the query words coloured, laid out in the text's own direction."""
    doc = QTextDocument()
    doc.setDefaultFont(font)
    option = QTextOption()
    option.setTextDirection(Qt.RightToLeft if is_arabic(text) else Qt.LeftToRight)
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    doc.setDefaultTextOption(option)
    body = "".join(f'<span style="color:{hi};font-weight:700">{html.escape(piece)}</span>' if hit
                   else html.escape(piece) for piece, hit in searchsmart.highlight(text, terms))
    doc.setHtml(f'<div style="color:{colour}">{body}</div>')
    doc.setTextWidth(max(40.0, width))
    return doc


def _discard(widget: QWidget) -> None:
    """Remove a widget now (hidden and unparented) and free it later; deleteLater alone leaves it painted until the loop turns."""
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


class ResultCard(QWidget):
    SNIPPET_LINES = 3

    def __init__(self, result: dict, theme, terms: list[str] | None = None) -> None:
        super().__init__()
        self.result, self.theme, self.hover = result, theme, False
        self.terms = terms or []
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(result.get("url", ""))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self._relayout()

    # -- geometry ------------------------------------------------------------------------
    def _snippet_doc(self, width: float) -> QTextDocument:
        return _doc(self.result.get("snippet", ""), self.terms, self.theme.qfont(9.5), self.theme.text,
                    self.theme.accent, width)

    def _inner_width(self) -> float:
        return max(120.0, (self.width() or 520) - 2 * PAD - 40)

    def _snippet_height(self, doc: QTextDocument) -> float:
        line = QFontMetrics(self.theme.qfont(9.5)).lineSpacing()
        return min(doc.size().height(), line * self.SNIPPET_LINES + 2)

    def _relayout(self) -> None:
        doc = self._snippet_doc(self._inner_width())
        snippet = self._snippet_height(doc) if self.result.get("snippet") else 0.0
        self.setFixedHeight(int(PAD + 22 + 16 + (6 + snippet if snippet else 0) + PAD))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    # -- interaction ---------------------------------------------------------------------
    def enterEvent(self, event) -> None:
        self.hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.open_page()

    def open_page(self) -> None:
        url = self.result.get("url", "")
        if url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def _menu(self, pos) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(self.theme.qss())
        menu.addAction(tr("افتح الصفحة"), self.open_page)
        menu.addAction(tr("انسخ الرابط"), lambda: QApplication.clipboard().setText(self.result.get("url", "")))
        host = self.result.get("host", "")
        if host:
            menu.addAction(tr("دوّر في الموقع ده") + f" ({host})", lambda: self._site_search(host))
        menu.exec(self.mapToGlobal(pos))

    def _site_search(self, host: str) -> None:
        view = self.window()
        if hasattr(view, "submitted") and hasattr(view, "current_query"):
            view.submitted.emit(f"site:{host} {view.current_query}")

    # -- painting ------------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(30 if self.hover else 16))
        painter.drawRoundedRect(rect, 14, 14)

        title = self.result.get("title", "")
        host = self.result.get("host", "")
        rtl = is_arabic(title)
        badge = QRectF((rect.right() - PAD - 28) if rtl else (rect.left() + PAD), rect.top() + 10, 28, 28)
        draw_badge(painter, badge, host, self.theme.qfont(10, 700))
        text_left = rect.left() + PAD + (0 if rtl else 38)
        text_width = rect.width() - 2 * PAD - 38
        flags = (Qt.AlignRight if rtl else Qt.AlignLeft) | Qt.AlignVCenter

        painter.setPen(qcolor(self.theme.accent))
        painter.setFont(self.theme.qfont(10.5, 600))
        painter.drawText(QRectF(text_left, rect.top() + 8, text_width, 22), flags,
                         painter.fontMetrics().elidedText(title, Qt.ElideRight, int(text_width)))
        painter.setPen(qcolor(self.theme.muted))
        painter.setFont(self.theme.qfont(8.5))
        meta = " · ".join(part for part in (host, self.result.get("date", ""),
                                              tr(searchsmart.KIND_LABELS.get(self.result.get("kind", ""), ""))
                                              if self.result.get("kind") not in ("", "web", None) else "") if part)
        painter.drawText(QRectF(text_left, rect.top() + 30, text_width, 16), flags,
                         painter.fontMetrics().elidedText(meta, Qt.ElideRight, int(text_width)))
        snippet = self.result.get("snippet", "")
        if snippet:
            doc = self._snippet_doc(text_width)
            painter.save()
            top = rect.top() + 52
            clip = QRectF(0, 0, text_width, self._snippet_height(doc))
            painter.translate(QPointF(text_left, top))
            painter.setClipRect(clip)
            doc.drawContents(painter, clip)
            painter.restore()
        painter.end()


class AnswerCard(QWidget):
    """The direct answer: a calculation, an encyclopedia summary, or the sentences the results agree on."""

    clicked = Signal(str)

    def __init__(self, theme) -> None:
        super().__init__()
        self.theme = theme
        self.answer: dict = {}
        self.extra = ""                         # an optional provider summary, shown under the answer
        self.setCursor(Qt.PointingHandCursor)
        self.hide()

    def set_theme(self, theme) -> None:
        self.theme = theme
        self._relayout()
        self.update()

    def set_answer(self, answer: dict | None, extra: str = "") -> None:
        self.answer, self.extra = answer or {}, extra
        self.setVisible(bool(self.answer.get("text") or extra))
        self._relayout()
        self.update()

    def _text(self) -> str:
        parts = [self.answer.get("text", ""), self.extra]
        return "\n".join(p for p in parts if p)

    def _doc(self, width: float) -> QTextDocument:
        text = self._text()
        doc = QTextDocument()
        doc.setDefaultFont(self.theme.qfont(10.5))
        option = QTextOption()
        option.setTextDirection(Qt.RightToLeft if is_arabic(text) else Qt.LeftToRight)
        doc.setDefaultTextOption(option)
        doc.setHtml(f'<div style="color:{self.theme.text}">{html.escape(text).replace(chr(10), "<br>")}</div>')
        doc.setTextWidth(max(80.0, width))
        return doc

    def _relayout(self) -> None:
        if not self._text():
            return
        doc = self._doc((self.width() or 520) - 2 * PAD)
        self.setFixedHeight(int(PAD + 18 + 6 + doc.size().height() + (22 if self.answer.get("source") else 0) + PAD - 6))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def mouseReleaseEvent(self, event) -> None:
        url = self.answer.get("url", "")
        if event.button() == Qt.LeftButton and url:
            self.clicked.emit(url)

    def paintEvent(self, event) -> None:
        if not self._text():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setBrush(self.theme.q("accent", 30))
        painter.setPen(QPen(self.theme.q("accent", 90), 1.0))
        painter.drawRoundedRect(rect, 16, 16)
        rtl = is_arabic(self._text())
        flags = (Qt.AlignRight if rtl else Qt.AlignLeft) | Qt.AlignVCenter
        painter.setPen(qcolor(self.theme.accent))
        painter.setFont(self.theme.qfont(8.5, 700))
        label = {"calc": "حاسبة", "wiki": "موسوعة", "summary": "خلاصة النتايج", "definition": "تعريف",
                 "answer": "إجابة", "abstract": "ملخص"}.get(self.answer.get("kind", ""), "إجابة")
        painter.drawText(QRectF(rect.left() + PAD, rect.top() + 8, rect.width() - 2 * PAD, 18), flags, tr(label))
        doc = self._doc(rect.width() - 2 * PAD)
        painter.save()
        painter.translate(rect.left() + PAD, rect.top() + 30)
        doc.drawContents(painter, QRectF(0, 0, rect.width() - 2 * PAD, doc.size().height()))
        painter.restore()
        source = self.answer.get("source", "")
        if source:
            painter.setPen(qcolor(self.theme.muted))
            painter.setFont(self.theme.qfont(8))
            painter.drawText(QRectF(rect.left() + PAD, rect.bottom() - 24, rect.width() - 2 * PAD, 18), flags, source)
        painter.end()


class SearchView(Bubble):
    submitted = Signal(str)

    def __init__(self, theme, history=None) -> None:
        super().__init__(theme, "بحث", (580, 660))
        self.history = history
        self.current_query = ""
        self.response: dict = {}
        self.kind = "all"
        self._busy = False
        self.setLayoutDirection(Qt.RightToLeft)
        shell = QWidget()
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText(tr("دوّر على حاجة تانية…"))
        self.input.setMinimumHeight(38)
        self.input.returnPressed.connect(self._submit)
        row.addWidget(self.input, 1)
        self.go_button = IconButton("search", theme, size=38, accent=True, glyph=0.46, tip=tr("ابحث"))
        self.go_button.clicked.connect(self._submit)
        row.addWidget(self.go_button)
        layout.addLayout(row)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.retry_button = Pill(tr("جرّب تاني"), theme, kind="refresh", height=30)
        self.retry_button.clicked.connect(lambda: self.submitted.emit(self.current_query))
        self.retry_button.hide()
        layout.addWidget(self.retry_button, 0, Qt.AlignRight)

        self.chips_holder = QWidget()
        self.chips = QHBoxLayout(self.chips_holder)
        self.chips.setContentsMargins(0, 0, 0, 0)
        self.chips.setSpacing(6)
        layout.addWidget(self.chips_holder)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.rows = QVBoxLayout(self.holder)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(2)
        self.answer_card = AnswerCard(theme)
        self.answer_card.clicked.connect(lambda url: webbrowser.open(url) if url.startswith("http") else None)
        self.scroll.setWidget(self.holder)
        layout.addWidget(self.scroll, 1)
        self.set_content(shell)
        self.set_theme(theme)
        self._show_idle()

    # -- theme -----------------------------------------------------------------------------
    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        if hasattr(self, "status"):
            self.status.setFont(theme.qfont(9.5))
            self.status.setStyleSheet(f"color:{theme.muted}; background:transparent;")
            self.holder.setStyleSheet("background:transparent;")
            self.chips_holder.setStyleSheet("background:transparent;")
            self.go_button.set_theme(theme)
            self.retry_button.set_theme(theme)
            self.answer_card.set_theme(theme)
            for i in range(self.rows.count()):
                widget = self.rows.itemAt(i).widget()
                if isinstance(widget, ResultCard):
                    widget.theme = theme
                    widget._relayout()
                    widget.update()
            self._fill_chips()

    # -- helpers ---------------------------------------------------------------------------
    def _submit(self) -> None:
        text = self.input.text().strip()
        if text:
            self.submitted.emit(text)

    def _clear_rows(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is None:
                continue
            if widget is self.answer_card:
                widget.hide()
                widget.setParent(self.holder)           # keep it alive: it is reused for every search
            else:
                _discard(widget)

    def _fill_chips(self) -> None:
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item.widget() is not None:
                _discard(item.widget())
        kinds = (self.response or {}).get("kinds") or {}
        total = sum(kinds.values())
        self.chips_holder.setVisible(len(kinds) > 1)
        if len(kinds) <= 1:
            return
        order = [("all", total)] + sorted(kinds.items(), key=lambda kv: -kv[1])
        for kind, count in order:
            chip = Pill(f"{tr(searchsmart.KIND_LABELS.get(kind, kind))} {count}", self.theme,
                        primary=(kind == self.kind), height=28)
            chip.clicked.connect(lambda _=False, k=kind: self._set_kind(k))
            self.chips.addWidget(chip)
        self.chips.addStretch(1)

    def _set_kind(self, kind: str) -> None:
        self.kind = kind
        self._render()

    def _suggestion_row(self, queries: list[str], title: str) -> None:
        if not queries:
            return
        caption = QLabel(tr(title))
        caption.setStyleSheet(f"color:{self.theme.muted}; background:transparent; padding-top:8px;")
        caption.setFont(self.theme.qfont(9))
        self.rows.addWidget(caption)
        for query in queries:
            pill = Pill(query, self.theme, kind="search", height=30)
            pill.clicked.connect(lambda _=False, q=query: self.submitted.emit(q))
            self.rows.addWidget(pill, 0, Qt.AlignRight if is_arabic(query) else Qt.AlignLeft)

    # -- states ----------------------------------------------------------------------------
    def _show_idle(self) -> None:
        self._clear_rows()
        self.status.setText(tr("اكتب اللي عايز تدوّر عليه، أو اختار من آخر عمليات البحث."))
        self.retry_button.hide()
        recent = self.history.recent(6) if self.history is not None else []
        self._suggestion_row(recent, "آخر ما بحثت عنه")
        self.rows.addStretch(1)

    def show_busy(self, query: str) -> None:
        self._busy = True
        self.current_query = query
        self.set_title(f"{tr('بحث')}: {query}")
        self.input.setText(query)
        self._clear_rows()
        self.retry_button.hide()
        self.status.setText(tr("بدوّر…"))

    def show_results(self, query: str, results: list[dict], error: str = "", response: dict | None = None) -> None:
        """`response` is core.websearch.search_full(); a bare list of results still works."""
        self._busy = False
        self.current_query = query
        self.kind = "all"
        self.response = dict(response or {})
        self.response.setdefault("query", query)
        self.response["results"] = results
        if not self.response.get("kinds"):
            kinds: dict[str, int] = {}
            for item in results:
                kinds[item.get("kind") or "web"] = kinds.get(item.get("kind") or "web", 0) + 1
            self.response["kinds"] = kinds
        self.response["error"] = error
        self.set_title(f"{tr('بحث')}: {query}")
        self.input.setText(query)
        self._render()

    def set_summary(self, text: str) -> None:
        """A provider summary that arrived after the results."""
        if text and self.response:
            self.answer_card.set_answer(self.response.get("answer"), text)

    def _render(self) -> None:
        response = self.response
        results = response.get("results") or []
        error = response.get("error", "")
        self._clear_rows()
        self._fill_chips()
        terms = response.get("terms") or searchsmart.analyze(self.current_query)["terms"]
        shown = [r for r in results if self.kind in ("all", r.get("kind") or "web")]
        if error:
            self.status.setText(tr_text(error))
            self.retry_button.show()
        else:
            self.retry_button.hide()
            if results:
                bits = [f"{len(shown)} {tr('نتيجة')}"]
                if response.get("took"):
                    bits.append(f"{response['took']:.1f}s" + (f" ({tr('محفوظ')})" if response.get("cached") else ""))
                engines = [name for name, state in (response.get("engines") or {}).items() if state == "ok"]
                if engines:
                    bits.append(", ".join(engines))
                self.status.setText("  ·  ".join(bits))
            else:
                self.status.setText(tr("ملقيتش حاجة"))
        answer = response.get("answer")
        if answer and answer.get("text") and self.kind == "all":
            self.answer_card.set_answer(answer)
            self.rows.addWidget(self.answer_card)
            self.answer_card.show()
        for result in shown:
            self.rows.addWidget(ResultCard(result, self.theme, terms))
        if self.kind == "all":
            self._suggestion_row(response.get("suggestions") or [], "ممكن كمان تدوّر على")
        self.rows.addStretch(1)
