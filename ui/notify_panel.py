"""The Notifications tab: newest first, grouped by app, swipe or × to dismiss, do-not-disturb on top."""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from core import config as config_module
from core.i18n import tr, tr_text
from ui.badge import draw_badge
from ui.controls import Pill
from ui.theme import qcolor

CARD_H = 74
PROBLEM_STATES = ("denied", "asking", "missing", "failed", "quiet")     # "quiet" = allowed, nothing arrived


def _discard(widget: QWidget) -> None:
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


def ago(then: float) -> str:
    seconds = max(0, int(time.time() - then))
    if seconds < 60:
        return tr("دلوقتي")
    if seconds < 3600:
        return tr("من {n} د").format(n=seconds // 60)
    if seconds < 86400:
        return tr("من {n} س").format(n=seconds // 3600)
    return tr("من {n} يوم").format(n=seconds // 86400)


def wrap_lines(text: str, metrics: QFontMetrics, width: int, lines: int) -> list[str]:
    """Greedy word wrap into at most `lines` lines; the last one is elided. Works for Arabic and Latin."""
    words, out, current = (text or "").split(), [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if metrics.horizontalAdvance(trial) <= width or not current:
            current = trial
        else:
            out.append(current)
            current = word
        if len(out) == lines:
            break
    if len(out) < lines and current:
        out.append(current)
    if len(out) == lines and len(" ".join(words)) > len(" ".join(out)):
        out[-1] = metrics.elidedText(out[-1] + " …", Qt.ElideRight, width)
    return [metrics.elidedText(line, Qt.ElideRight, width) for line in out]


class NoteCard(QWidget):
    dismissed = Signal(int)
    opened = Signal(int)

    def __init__(self, item: dict, theme) -> None:
        super().__init__()
        self.item, self.theme = item, theme
        self.setFixedHeight(CARD_H)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr("اسحبها يمين أو شمال عشان تمسحها"))
        self.offset, self._press, self._hover = 0.0, None, False

    def _close_rect(self) -> QRectF:
        return QRectF(self.width() - 30, 8, 20, 20)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press = event.position().x()

    def mouseMoveEvent(self, event) -> None:
        if self._press is not None:
            self.offset = event.position().x() - self._press
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or self._press is None:
            return
        far = abs(self.offset) > self.width() * 0.28
        on_close = self._close_rect().contains(event.position()) and abs(self.offset) < 4
        self._press, self.offset = None, 0.0
        if far or on_close:
            self.dismissed.emit(int(self.item.get("id", 0)))
        else:
            self.opened.emit(int(self.item.get("id", 0)))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 2, -1, -2).translated(self.offset, 0)
        painter.setOpacity(max(0.25, 1.0 - abs(self.offset) / max(1.0, self.width())))
        unread = not self.item.get("read")
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint((34 if self._hover else 28) if unread else (20 if self._hover else 14)))
        painter.drawRoundedRect(rect, 14, 14)
        draw_badge(painter, QRectF(rect.left() + 10, rect.top() + 10, 36, 36), self.item.get("app", "?"),
                   self.theme.qfont(12, 700))
        if unread:                                              # the small accent dot: not yet seen
            painter.setBrush(self.theme.q("accent", 255))
            painter.drawEllipse(QRectF(rect.left() + 8, rect.top() + 8, 8, 8))

        left = rect.left() + 56
        width = int(rect.width() - 56 - 14)
        painter.setPen(qcolor(self.theme.text))
        painter.setFont(self.theme.qfont(10, 600 if unread else 500))
        meta_w = 120
        title = painter.fontMetrics().elidedText(self.item.get("title", ""), Qt.ElideRight, width - meta_w - 22)
        painter.drawText(QRectF(left, rect.top() + 6, width - meta_w - 22, 20), Qt.AlignVCenter | Qt.AlignLeft, title)
        painter.setPen(qcolor(self.theme.muted))
        painter.setFont(self.theme.qfont(8))
        stamp = f"{self.item.get('app', '')} · {ago(self.item.get('time', 0))}"
        painter.drawText(QRectF(rect.right() - meta_w - 26, rect.top() + 6, meta_w, 20), Qt.AlignVCenter | Qt.AlignRight,
                         painter.fontMetrics().elidedText(stamp, Qt.ElideLeft, meta_w))
        painter.setFont(self.theme.qfont(9))
        painter.setPen(qcolor(self.theme.text, 200 if unread else 150))
        body = self.item.get("body", "") or ""
        for index, line in enumerate(wrap_lines(body, painter.fontMetrics(), width, 2)):
            painter.drawText(QRectF(left, rect.top() + 27 + index * 16, width, 16), Qt.AlignVCenter | Qt.AlignLeft, line)

        if self._hover:                                         # the × (also the old left-edge tap target)
            box = self._close_rect().translated(self.offset, 0)
            painter.setPen(QPen(qcolor(self.theme.muted), 1.4))
            c = box.center()
            painter.drawLine(c.x() - 4, c.y() - 4, c.x() + 4, c.y() + 4)
            painter.drawLine(c.x() - 4, c.y() + 4, c.x() + 4, c.y() - 4)
        painter.end()


class NotifyPanel(QWidget):
    def __init__(self, host, parent=None) -> None:
        super().__init__(parent)
        self.host, self.theme = host, host.theme
        self.filter_app = ""
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 0, 4, 2)
        root.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.caption = QLabel("")
        top.addWidget(self.caption, 1)
        self.fix_button = Pill("تحقق تاني", self.theme, kind="refresh", height=30)
        self.fix_button.clicked.connect(self._retry)
        self.settings_button = Pill("إذن ويندوز", self.theme, kind="settings", height=30)
        self.settings_button.clicked.connect(self._open_windows_settings)
        self.dnd_button = Pill("", self.theme, kind="bell", height=30)
        self.dnd_button.clicked.connect(self._toggle_dnd)
        self.test_button = Pill("جرّب إشعار", self.theme, kind="bell", height=30)
        self.test_button.clicked.connect(
            lambda: host.rt.notifications.post("echo", tr("إشعار تجريبي"), tr("كده هتشوف الإشعارات في النوتش")))
        self.clear_button = Pill("امسح الكل", self.theme, kind="trash", height=30)
        self.clear_button.clicked.connect(self._clear)
        for widget in (self.fix_button, self.settings_button, self.dnd_button, self.test_button, self.clear_button):
            top.addWidget(widget)
        root.addLayout(top)

        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(6)
        self.chips_holder = QWidget()
        self.chips_holder.setLayout(self.chips_row)
        self.chips_holder.setFixedHeight(30)
        root.addWidget(self.chips_holder)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.rows = QVBoxLayout(self.holder)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(4)
        self.scroll.setWidget(self.holder)
        root.addWidget(self.scroll, 1)
        self.set_theme(self.theme)

    # -- theme -----------------------------------------------------------------------
    def set_theme(self, theme) -> None:
        self.theme = theme
        self.caption.setFont(theme.qfont(9.5))
        self.caption.setStyleSheet(f"color:{theme.muted}; background:transparent;")
        self.holder.setStyleSheet("background:transparent;")
        self.chips_holder.setStyleSheet("background:transparent;")
        for pill in (self.fix_button, self.settings_button, self.dnd_button, self.test_button, self.clear_button):
            pill.set_theme(theme)
        self.refresh()

    # -- state -----------------------------------------------------------------------
    def _center(self):
        return self.host.rt.notifications

    def _dnd_on(self) -> bool:
        return bool((self.host.settings.get("notifications", {}) or {}).get("dnd", False))

    def _listener_state(self) -> str:
        notes = getattr(self.host, "win_notes", None)
        return getattr(notes, "state", "") if notes is not None else ""

    def refresh(self) -> None:
        # drop the old cards first and rebuild; the list is capped at 40 so this stays cheap
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                _discard(item.widget())
        items = self._center().recent(40)
        if self.filter_app and not any(i.get("app") == self.filter_app for i in items):
            self.filter_app = ""
        shown = [i for i in items if not self.filter_app or i.get("app") == self.filter_app]

        state = self._listener_state()
        notes = getattr(self.host, "win_notes", None)
        problem = state in PROBLEM_STATES and notes is not None
        if problem:
            self.caption.setText(tr_text(notes.status_line()))       # why nothing from Windows is arriving
        elif self._dnd_on():
            self.caption.setText(tr_text("عدم الإزعاج شغّال: الإشعارات بتتحفظ من غير ما تظهر"))
        else:
            self.caption.setText(tr_text(f"{len(items)} إشعار") if items else tr("مفيش إشعارات"))
        self.fix_button.setVisible(state in ("denied", "asking", "failed", "quiet"))
        self.settings_button.setVisible(state in ("denied", "asking"))
        self.dnd_button.setText(tr("عدم الإزعاج: شغّال") if self._dnd_on() else tr("عدم الإزعاج"))
        self.dnd_button.setToolTip(tr("بيخبّي الإشعارات من النوتش وبيحفظها هنا"))
        self.clear_button.setEnabled(bool(items))

        self._fill_chips()
        for entry in shown:
            card = NoteCard(entry, self.theme)
            card.dismissed.connect(self._dismiss)
            card.opened.connect(self._opened)
            self.rows.addWidget(card)
        if not shown:
            empty = QLabel(tr("كل حاجة هادية 🌙"))
            empty.setAlignment(Qt.AlignCenter)
            empty.setFont(self.theme.qfont(11))
            empty.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
            self.rows.addWidget(empty)
        self.rows.addStretch(1)

    def _fill_chips(self) -> None:
        while self.chips_row.count():
            item = self.chips_row.takeAt(0)
            if item.widget() is not None:
                _discard(item.widget())
        apps = self._center().apps()[:5]
        self.chips_holder.setVisible(len(apps) > 1)
        if len(apps) <= 1:
            return
        for name in ("",) + tuple(a for a, _ in apps):
            label = tr("الكل") if not name else name[:14]
            chip = Pill(label, self.theme, primary=(name == self.filter_app), height=26)
            chip.clicked.connect(lambda _=False, n=name: self._set_filter(n))
            self.chips_row.addWidget(chip)
        self.chips_row.addStretch(1)

    # -- actions ---------------------------------------------------------------------
    def _set_filter(self, name: str) -> None:
        self.filter_app = name
        self.refresh()

    def _toggle_dnd(self) -> None:
        cfg = self.host.settings.setdefault("notifications", {})
        cfg["dnd"] = not bool(cfg.get("dnd", False))
        config_module.save(self.host.settings)
        self._center().configure(self.host.settings)
        self.host.notify(tr("عدم الإزعاج شغّال") if cfg["dnd"] else tr("عدم الإزعاج اتقفل"), 1800)
        self.refresh()

    def _retry(self) -> None:
        self.host.retry_windows_notifications()
        self.host.notify(tr("بحاول أسمع إشعارات ويندوز تاني…"), 2200)

    def _open_windows_settings(self) -> None:
        from senses.notifications import WindowsNotifications
        if not WindowsNotifications.open_windows_settings():
            self.host.notify(tr("افتح: إعدادات ويندوز ← الخصوصية ← الإشعارات"), 4200)

    def _opened(self, item_id: int) -> None:
        self._center().mark_read(item_id)
        self.refresh()

    def _dismiss(self, item_id: int) -> None:
        self._center().dismiss(item_id)
        self.refresh()

    def _clear(self) -> None:
        self._center().clear()
        self.filter_app = ""
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._center().mark_read()
        self.refresh()
