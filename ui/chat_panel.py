"""
The conversation, drawn by hand.

Every message is a QTextDocument painted into a bubble, so wrapping, height and
Arabic/Latin direction are always right (the old label-based bubbles clipped).
On top of the text:

  - each echo reply carries a chip saying where it came from: memory, a line echo
    wrote itself, mock (the provider), or a skill; so you can watch echo needing
    mock less and less
  - hovering a reply shows 👍 👎 and copy; a rating feeds the learner
  - a skill that needs permission shows [نفّذ] [لأ] inside the bubble
  - echo's replies type themselves out; while a reply is pending, three dots bounce
  - new messages rise and fade in; the empty chat suggests things to try
"""
from __future__ import annotations

import html
import re
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QClipboard, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QTextDocument, QTextOption
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from core.textnorm import is_arabic
from ui import icons
from ui.controls import IconButton
from ui.motion import clamp, ease_out
from ui.theme import mix, qcolor, rgba

# source -> (label, theme colour attribute)
SOURCES = {
    "memory": ("من الذاكرة", "good"),
    "generated": ("كتبتها بنفسي", "accent2"),
    "mock": ("من mock", "accent"),
    "skill": ("مهارة", "warn"),
    "approval": ("محتاجة موافقتك", "warn"),
    "none": ("", "muted"),
    "error": ("مشكلة", "bad"),
}
RATABLE = ("memory", "generated", "mock")

SUGGESTIONS = [
    "انا مبسوط النهارده",
    "انا تعبان ومضغوط",
    "الساعة كام؟",
    "اشرحلي الـ recursion",
]

PAD_X, PAD_Y = 13, 9
GAP = 10
META_H = 18
APPEAR = 0.32


def to_html(text: str, fg: str, theme) -> str:
    safe = html.escape(text)
    safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
    safe = re.sub(r"`([^`]+)`",
                  lambda m: f'<span style="font-family:\'{theme.mono}\'; background-color:{rgba(fg, 40)};">'
                            f'&nbsp;{m.group(1)}&nbsp;</span>', safe)
    safe = safe.replace("\n", "<br>")
    direction = "rtl" if is_arabic(text) else "ltr"
    return f'<div dir="{direction}" style="color:{fg};">{safe}</div>'


class Item:
    """One row of the conversation: the entry, its document, and where it was drawn."""

    def __init__(self, entry: dict) -> None:
        self.entry = entry
        self.doc: QTextDocument | None = None
        self.shown: QTextDocument | None = None       # what is typed out so far
        self.y = 0.0
        self.h = 0.0
        self.bubble = QRectF()
        self.thumb_up = QRectF()
        self.thumb_down = QRectF()
        self.copy = QRectF()
        self.yes = QRectF()
        self.no = QRectF()
        self.born = time.time()
        self.typed = 0            # characters revealed, -1 = all
        self.copied_at = 0.0

    @property
    def mine(self) -> bool:
        return self.entry.get("role") == "user"

    @property
    def source(self) -> str:
        return str(self.entry.get("source") or "")

    @property
    def has_meta(self) -> bool:
        return not self.mine and self.source in SOURCES and bool(SOURCES[self.source][0])


class ChatCanvas(QWidget):
    suggestion = Signal(str)
    rated = Signal(object, bool)
    approved = Signal(object, bool)
    copied = Signal(str)
    double_clicked = Signal()
    grew = Signal()

    def __init__(self, theme, compact: bool, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.compact = compact
        self.items: list[Item] = []
        self.typing_since = 0.0           # 0 = not waiting for a reply
        self.hover: tuple[Item, str] | None = None
        self._total = 0.0
        self._offset = 0.0
        self._chips: list[tuple[QRectF, str]] = []
        self.setMouseTracking(True)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    # -- data ------------------------------------------------------------------
    def set_theme(self, theme) -> None:
        self.theme = theme
        for item in self.items:
            item.doc = item.shown = None
        self.relayout()

    def set_entries(self, entries: list[dict]) -> None:
        self.items = [Item(e) for e in entries]
        for item in self.items:
            item.born = 0.0
            item.typed = -1
        self.relayout()

    def add_entry(self, entry: dict, live: bool = True) -> None:
        item = Item(entry)
        if live and not item.mine and len(entry.get("text", "")) < 420 and entry.get("source") != "approval":
            item.typed = 0
        else:
            item.typed = -1
        self.items.append(item)
        self.relayout()
        self._wake()
        self.grew.emit()

    def refresh_entry(self, entry: dict) -> None:
        for item in self.items:
            if item.entry is entry:
                item.doc = item.shown = None
        self.relayout()
        self.update()

    def clear(self) -> None:
        self.items = []
        self.relayout()

    def set_typing(self, waiting: bool) -> None:
        if waiting and not self.typing_since:
            self.typing_since = time.time()
            self._wake()
        elif not waiting and self.typing_since:
            self.typing_since = 0.0
            self.relayout()
        self.update()

    # -- layout ----------------------------------------------------------------
    def _max_text_width(self) -> float:
        return max(120.0, self.width() * (0.80 if self.compact else 0.74) - 2 * PAD_X)

    def _font_size(self) -> float:
        return 10.0 if self.compact else 10.5

    def _make_doc(self, text: str, fg: str, width: float) -> QTextDocument:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(self.theme.qfont(self._font_size()))
        option = QTextOption()
        option.setTextDirection(Qt.RightToLeft if is_arabic(text) else Qt.LeftToRight)
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        doc.setDefaultTextOption(option)
        doc.setHtml(to_html(text, fg, self.theme))
        doc.setTextWidth(width)
        ideal = min(width, doc.idealWidth())
        doc.setTextWidth(max(24.0, ideal))
        return doc

    def _fg(self, item: Item) -> str:
        return self.theme.on_accent if item.mine else self.theme.text

    def relayout(self) -> None:
        width = float(self.width())
        if width < 40:
            return
        max_w = self._max_text_width()
        y = 12.0
        previous: Item | None = None
        for item in self.items:
            text = str(item.entry.get("text", ""))
            if item.doc is None:
                item.doc = self._make_doc(text, self._fg(item), max_w)
                item.shown = None
            doc = item.doc
            tw, th = doc.size().width(), doc.size().height()
            bw, bh = tw + 2 * PAD_X, th + 2 * PAD_Y
            actions = item.entry.get("actions")
            if actions:
                bh += 34
                bw = max(bw, 168)
            gap = GAP if previous is None or previous.mine != item.mine else 4
            y += gap if previous is not None else 0
            x = width - bw - 14 if item.mine else 14.0
            item.bubble = QRectF(x, y, bw, bh)
            item.y = y
            y += bh
            if item.has_meta or (not item.mine):
                y += META_H if item.has_meta else 0
            item.h = y - item.y
            previous = item
        if self.typing_since:
            y += GAP + 34
        y += 12
        self._total = y
        viewport = self.parent().height() if self.parent() is not None else 0
        height = max(y, float(viewport))
        self._offset = height - y
        if self.height() != int(height):
            self.setMinimumHeight(int(height))
        self.update()

    def resizeEvent(self, event) -> None:
        if event.oldSize().width() != event.size().width():
            for item in self.items:
                item.doc = item.shown = None
        self.relayout()

    # -- animation -------------------------------------------------------------
    def _wake(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        busy = bool(self.typing_since)
        now = time.time()
        for item in self.items:
            if item.born and now - item.born < APPEAR + 0.05:
                busy = True
            if item.typed >= 0:
                total = len(str(item.entry.get("text", "")))
                item.typed += 2 if total < 120 else 4
                if item.typed >= total:
                    item.typed = -1
                else:
                    item.shown = None
                    busy = True
            if item.copied_at and now - item.copied_at < 1.2:
                busy = True
        self.update()
        if not busy:
            self._timer.stop()

    # -- painting --------------------------------------------------------------
    def _shown_doc(self, item: Item) -> QTextDocument:
        if item.typed < 0 or item.doc is None:
            return item.doc
        if item.shown is None:
            text = str(item.entry.get("text", ""))[: item.typed]
            item.shown = self._make_doc(text, self._fg(item), item.doc.textWidth())
            item.shown.setTextWidth(item.doc.textWidth())
        return item.shown

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        now = time.time()
        clip = event.rect()
        if not self.items and not self.typing_since:
            self._paint_empty(painter)
            painter.end()
            return
        painter.translate(0, self._offset)
        for item in self.items:
            if item.y + item.h < clip.top() - self._offset - 30 or item.y > clip.bottom() - self._offset + 30:
                continue
            self._paint_item(painter, item, now)
        if self.typing_since and now - self.typing_since > 0.28:
            self._paint_typing(painter, now)
        painter.end()

    def _paint_item(self, painter: QPainter, item: Item, now: float) -> None:
        t = ease_out((now - item.born) / APPEAR) if item.born else 1.0
        theme = self.theme
        rect = QRectF(item.bubble)
        painter.save()
        painter.setOpacity(t)
        painter.translate(0, (1.0 - t) * 10)

        radius = 15.0
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        corner = QPainterPath()                      # the corner nearest the speaker is squarer
        spot = QRectF(rect.right() - radius, rect.bottom() - radius, radius, radius) if item.mine \
            else QRectF(rect.left(), rect.bottom() - radius, radius, radius)
        corner.addRect(spot)
        shape = path.united(corner)
        painter.setPen(Qt.NoPen)
        if item.mine:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            gradient.setColorAt(0, qcolor(theme.gradient[0]))
            gradient.setColorAt(1, qcolor(theme.gradient[-1]))
            painter.setBrush(gradient)
            painter.drawPath(shape)
        else:
            painter.setBrush(theme.tint(20))
            painter.drawPath(shape)
            painter.setPen(QPen(theme.tint(26), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(shape)
            painter.setPen(Qt.NoPen)

        doc = self._shown_doc(item)
        actions = item.entry.get("actions")
        painter.save()
        painter.translate(rect.left() + PAD_X, rect.top() + PAD_Y)
        doc.drawContents(painter)
        painter.restore()

        if actions:
            self._paint_actions(painter, item)
        if item.has_meta:
            self._paint_meta(painter, item, now)
        painter.restore()

    def _paint_actions(self, painter: QPainter, item: Item) -> None:
        rect = item.bubble
        y = rect.bottom() - 34
        yes = QRectF(rect.left() + PAD_X, y, 74, 26)
        no = QRectF(yes.right() + 8, y, 56, 26)
        item.yes, item.no = yes, no
        hovered = self.hover[1] if self.hover and self.hover[0] is item else ""
        painter.setPen(Qt.NoPen)
        gradient = QLinearGradient(yes.topLeft(), yes.topRight())
        gradient.setColorAt(0, qcolor(self.theme.gradient[0]))
        gradient.setColorAt(1, qcolor(self.theme.gradient[-1]))
        painter.setBrush(gradient if hovered != "yes" else mix(qcolor(self.theme.accent), QColor("white"), 0.15))
        painter.drawRoundedRect(yes, 13, 13)
        painter.setBrush(self.theme.tint(36 if hovered == "no" else 20))
        painter.drawRoundedRect(no, 13, 13)
        painter.setFont(self.theme.qfont(9.5, 600))
        painter.setPen(qcolor(self.theme.on_accent))
        painter.drawText(yes, Qt.AlignCenter, "نفّذ")
        painter.setPen(qcolor(self.theme.text))
        painter.drawText(no, Qt.AlignCenter, "لأ")

    def _paint_meta(self, painter: QPainter, item: Item, now: float) -> None:
        label, colour_key = SOURCES[item.source]
        theme = self.theme
        rect = item.bubble
        y = rect.bottom() + 2
        colour = qcolor(getattr(theme, colour_key))
        painter.setFont(theme.qfont(8.0))
        metrics = painter.fontMetrics()
        x = rect.left() + 4
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        painter.drawEllipse(QPointF(x + 3, y + META_H / 2 - 1), 3, 3)
        text = label
        meta = item.entry.get("meta") or {}
        if item.source == "memory" and meta.get("kind") == "semantic":
            text = "فهمت المعنى من الذاكرة"
        painter.setPen(mix(qcolor(theme.muted), colour, 0.45))
        painter.drawText(QRectF(x + 11, y - 1, 170, META_H), Qt.AlignLeft | Qt.AlignVCenter, text)
        after = x + 11 + metrics.horizontalAdvance(text) + 8
        stamp = time.strftime("%H:%M", time.localtime(item.entry.get("ts", now)))
        painter.setPen(theme.tint(70))
        painter.drawText(QRectF(after, y - 1, 60, META_H), Qt.AlignLeft | Qt.AlignVCenter, stamp)

        hovering = self.hover is not None and self.hover[0] is item
        rated = item.entry.get("rated")
        show = hovering or rated or (now - item.copied_at < 1.2 and item.copied_at)
        item.thumb_up = item.thumb_down = item.copy = QRectF()
        if not show:
            return
        side = 14.0
        x = after + 52
        cy = y + META_H / 2 - 1

        def icon(kind: str, key: str, active: bool, spot_attr: str) -> None:
            nonlocal x
            spot = QRectF(x, cy - side / 2, side, side)
            setattr(item, spot_attr, spot.adjusted(-4, -4, 4, 4))
            is_hot = hovering and self.hover[1] == key
            tone = qcolor(theme.accent) if active else mix(qcolor(theme.muted), qcolor(theme.text), 0.7 if is_hot else 0.0)
            icons.draw(painter, kind, spot, tone, weight=1.5)
            x += side + 9

        if item.source in RATABLE and not item.entry.get("rated"):
            icon("thumb_up", "up", False, "thumb_up")
            icon("thumb_down", "down", False, "thumb_down")
        elif item.source in RATABLE:
            icon("thumb_up" if rated == "up" else "thumb_down", "rated", True, "thumb_up")
            item.thumb_up = QRectF()
        done = now - item.copied_at < 1.2 and item.copied_at
        icon("check" if done else "copy", "copy", bool(done), "copy")

    def _paint_typing(self, painter: QPainter, now: float) -> None:
        y = self._total - 12 - 34
        rect = QRectF(14, y, 58, 32)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(20))
        painter.drawRoundedRect(rect, 16, 16)
        for index in range(3):
            phase = (now * 2.6 - index * 0.22) % 1.0
            bounce = max(0.0, 1.0 - abs(phase * 2.0 - 0.5) * 2.0) if phase < 0.5 else 0.0
            colour = mix(qcolor(self.theme.muted), qcolor(self.theme.accent), bounce)
            painter.setBrush(colour)
            painter.drawEllipse(QPointF(rect.left() + 18 + index * 11, rect.center().y() - bounce * 4), 3.2, 3.2)

    def _paint_empty(self, painter: QPainter) -> None:
        theme = self.theme
        w, h = self.width(), self.height()
        painter.setPen(qcolor(theme.text))
        painter.setFont(theme.qfont(13 if not self.compact else 12, 700))
        painter.drawText(QRectF(0, h * 0.5 - 70, w, 28), Qt.AlignCenter, "أهلاً، أنا echo")
        painter.setPen(qcolor(theme.muted))
        painter.setFont(theme.qfont(9.5))
        painter.drawText(QRectF(0, h * 0.5 - 42, w, 22), Qt.AlignCenter, "اسألني، احكيلي، أو جرّب واحدة من دول")
        self._chips = []
        font = theme.qfont(9.5, 500)
        metrics = QFontMetrics(font)
        rows: list[list[tuple[str, float]]] = [[]]
        row_w = 0.0
        for text in SUGGESTIONS:
            width = metrics.horizontalAdvance(text) + 26
            if row_w + width > w - 40 and rows[-1]:
                rows.append([])
                row_w = 0.0
            rows[-1].append((text, width))
            row_w += width + 8
        y = h * 0.5 - 8
        painter.setFont(font)
        for row in rows:
            total = sum(width for _, width in row) + 8 * (len(row) - 1)
            x = (w - total) / 2
            for text, width in row:
                chip = QRectF(x, y, width, 28)
                hot = self.hover is not None and self.hover[1] == "chip:" + text
                painter.setPen(QPen(theme.tint(60 if hot else 34), 1))
                painter.setBrush(theme.tint(26 if hot else 12))
                painter.drawRoundedRect(chip, 14, 14)
                painter.setPen(qcolor(theme.text))
                painter.drawText(chip, Qt.AlignCenter, text)
                self._chips.append((chip, text))
                x += width + 8
            y += 36

    # -- mouse -----------------------------------------------------------------
    def _hit(self, pos: QPointF) -> tuple[Item, str] | None:
        if not self.items:
            for chip, text in self._chips:
                if chip.contains(pos):
                    return (None, "chip:" + text)          # type: ignore[return-value]
            return None
        y = pos.y() - self._offset
        point = QPointF(pos.x(), y)
        for item in self.items:
            if item.y - 4 <= y <= item.y + item.h:
                actions = item.entry.get("actions")
                if actions and item.yes.contains(point):
                    return item, "yes"
                if actions and item.no.contains(point):
                    return item, "no"
                if item.thumb_up.contains(point) and item.thumb_up.width() > 0:
                    return item, "up" if not item.entry.get("rated") else "rated"
                if item.thumb_down.contains(point) and item.thumb_down.width() > 0:
                    return item, "down"
                if item.copy.contains(point) and item.copy.width() > 0:
                    return item, "copy"
                return item, "bubble"
        return None

    def mouseMoveEvent(self, event) -> None:
        hit = self._hit(event.position())
        key = (id(hit[0]) if hit and hit[0] is not None else 0, hit[1] if hit else "")
        old = (id(self.hover[0]) if self.hover and self.hover[0] is not None else 0, self.hover[1] if self.hover else "")
        self.hover = hit
        clickable = hit is not None and hit[1] not in ("bubble", "rated")
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        if key != old:
            self.update()

    def leaveEvent(self, event) -> None:
        self.hover = None
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        hit = self._hit(event.position())
        if not hit:
            return
        item, what = hit
        if what.startswith("chip:"):
            self.suggestion.emit(what[5:])
        elif what == "up":
            self.rated.emit(item.entry, True)
        elif what == "down":
            self.rated.emit(item.entry, False)
        elif what == "yes":
            self.approved.emit(item.entry, True)
        elif what == "no":
            self.approved.emit(item.entry, False)
        elif what == "copy":
            QApplication.clipboard().setText(str(item.entry.get("text", "")))
            item.copied_at = time.time()
            self.copied.emit(str(item.entry.get("text", ""))[:40])
            self._wake()

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()


class ChatPanel(QWidget):
    """The canvas, an input row, and (in the full bubble) a small header."""

    def __init__(self, host, compact: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.host = host
        self.compact = compact
        self.theme = host.theme

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.canvas = ChatCanvas(self.theme, compact)
        self.scroll.setWidget(self.canvas)
        layout.addWidget(self.scroll, 1)

        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 2)
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setPlaceholderText("اكتب لـ echo…   ( /search للبحث )")
        self.input.setMinimumHeight(38)
        self.input.returnPressed.connect(self._send)
        self.input.textChanged.connect(self._direction)
        row.addWidget(self.input, 1)
        self.mic_button = IconButton("mic", self.theme, size=34, tip="اتكلم (بدون نت — Vosk)")
        self.mic_button.clicked.connect(host.toggle_listening)
        row.addWidget(self.mic_button)
        self.mute_button = IconButton("mic_off", self.theme, size=28, tip="كتم الميكروفون", parent=self)
        self.mute_button.clicked.connect(host.toggle_mute)
        self.mute_button.accent = bool(getattr(host, "mic_muted", False))
        row.addWidget(self.mute_button)
        self.send_button = IconButton("send", self.theme, size=38, accent=True, glyph=0.46, tip="إرسال")
        self.send_button.clicked.connect(self._send)
        row.addWidget(self.send_button)
        if compact:
            self.expand_button = IconButton("expand", self.theme, size=34, tip="افتح الشات في فقاعة (أو دبل كليك)")
            self.expand_button.clicked.connect(host.open_chat_bubble)
            row.addWidget(self.expand_button)
        else:
            self.clear_button = IconButton("trash", self.theme, size=34, tip="امسح المحادثة")
            self.clear_button.clicked.connect(self._clear)
            row.addWidget(self.clear_button)
        layout.addLayout(row)

        self.canvas.suggestion.connect(self._suggest)
        self.canvas.rated.connect(host.rate)
        self.canvas.approved.connect(host.approve)
        self.canvas.copied.connect(lambda text: host.notify("اتنسخ ✓", 1600))
        self.canvas.grew.connect(self._to_bottom)
        self.canvas.double_clicked.connect(self._double)

        host.log.subscribe(self._on_log)
        self._load()
        self._poll = QTimer(self)
        self._poll.setInterval(120)
        self._poll.timeout.connect(self._sync_typing)
        self._poll.start()
        self.set_theme(self.theme)

    # -- plumbing --------------------------------------------------------------
    def set_theme(self, theme) -> None:
        self.theme = theme
        self.canvas.set_theme(theme)
        self.send_button.set_theme(theme)
        for name in ("expand_button", "clear_button", "mic_button", "mute_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.set_theme(theme)
        self.input.setFont(theme.qfont(10.5 if not self.compact else 10))

    def set_listening(self, on: bool) -> None:
        self.mic_button.accent = on
        self.mic_button.update()
        self.input.setPlaceholderText("بسمعك… اتكلم" if on else "اكتب لـ echo…   ( /search للبحث )")

    def set_muted(self, muted: bool) -> None:
        self.mute_button.accent = muted
        self.mute_button.update()

    def set_partial(self, text: str) -> None:
        self.input.setText(text)

    def _load(self) -> None:
        self.canvas.set_entries(self.host.log.messages)
        QTimer.singleShot(0, self._to_bottom)

    def _on_log(self, entry: dict) -> None:
        known = any(item.entry is entry for item in self.canvas.items)
        if known:
            self.canvas.refresh_entry(entry)
        else:
            self.canvas.add_entry(entry, live=True)

    def _to_bottom(self) -> None:
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def _sync_typing(self) -> None:
        self.canvas.set_typing(self.host.waiting)

    def _direction(self, text: str) -> None:
        self.input.setLayoutDirection(Qt.RightToLeft if is_arabic(text) else Qt.LeftToRight)

    def _send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.host.send(text)

    def _suggest(self, text: str) -> None:
        self.host.send(text)

    def _clear(self) -> None:
        self.host.log.clear()
        self.canvas.clear()

    def _double(self) -> None:
        if self.compact:
            self.host.open_chat_bubble()

    def focus_input(self) -> None:
        self.input.setFocus(Qt.OtherFocusReason)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.canvas.relayout()
