"""
Settings: a right-to-left window with a sidebar. Every control applies live and
saves itself a moment later, so there is no "Save" button to forget.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)
from PySide6.QtCore import QPointF

from core import config as config_module
from core import vectors
from ui import icons
from ui import shape as shape_module
from core import i18n
from ui.bubble import Bubble
from ui.controls import Animated, GlassSlider, IconButton, Pill, Toggle
from ui.motion import clamp
from ui.theme import mix, qcolor

PAGES = (
    ("look", "palette", "المظهر"),
    ("notch", "expand", "النوتش"),
    ("ai", "sparkle", "الذكاء"),
    ("learn", "pulse", "التعلّم"),
    ("skills", "shield", "المهارات"),
    ("search", "globe", "البحث"),
    ("voice", "mic", "الصوت"),
    ("camera", "sensor", "الكاميرا"),
    ("update", "globe", "التحديث"),
    ("data", "cloud", "البيانات"),
    ("about", "info", "عن echo"),
)


# -- small building blocks ---------------------------------------------------------
class Heading(QLabel):
    def __init__(self, text: str, theme) -> None:
        super().__init__(text)
        self.theme = theme
        self.set_theme(theme)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.setFont(theme.qfont(15, 700))
        self.setStyleSheet(f"color:{theme.text}; background:transparent; padding:4px 2px 8px 2px;")


class Row(QWidget):
    """label + hint on the right, a control on the left."""

    def __init__(self, title: str, hint: str, control: QWidget, theme) -> None:
        super().__init__()
        self.title_label, self.hint_label = QLabel(title), QLabel(hint)
        self.hint_label.setWordWrap(True)
        self.hint_label.setVisible(bool(hint))
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(self.title_label)
        text.addWidget(self.hint_label)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(14)
        layout.addLayout(text, 1)
        layout.addWidget(control)
        self.control = control
        self.set_theme(theme)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.title_label.setFont(theme.qfont(10, 500))
        self.title_label.setStyleSheet(f"color:{theme.text}; background:transparent;")
        self.hint_label.setFont(theme.qfont(8.5))
        self.hint_label.setStyleSheet(f"color:{theme.muted}; background:transparent;")
        if hasattr(self.control, "set_theme"):
            self.control.set_theme(theme)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(12))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0, 1, 0, -1), 14, 14)
        painter.end()


class Card(QAbstractButton, Animated):
    """A selectable card with a painted preview: used for themes and shapes."""

    def __init__(self, theme, label: str, paint_preview, parent=None) -> None:
        super().__init__(parent)
        self._init_anim()
        self.theme, self.label, self.paint_preview = theme, label, paint_preview
        self.selected = False
        self.setCheckable(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(132, 92)
        self.go("sel", 0.0, snap=True)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def select(self, on: bool) -> None:
        self.selected = on
        self.go("sel", 1.0 if on else 0.0)

    def enterEvent(self, event) -> None:
        self.go("hover", 1.0)

    def leaveEvent(self, event) -> None:
        self.go("hover", 0.0)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        sel, hover = clamp(self.val("sel")), clamp(self.val("hover"))
        box = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(int(12 + 10 * hover)))
        painter.drawRoundedRect(box, 14, 14)
        preview = QRectF(box.left() + 8, box.top() + 8, box.width() - 16, box.height() - 34)
        painter.save()
        painter.setClipPath(self._rounded(preview, 9))
        self.paint_preview(painter, preview)
        painter.restore()
        painter.setPen(qcolor(self.theme.text))
        painter.setFont(self.theme.qfont(9, 500))
        painter.drawText(QRectF(box.left(), box.bottom() - 24, box.width(), 22), Qt.AlignCenter, self.label)
        if sel > 0.01:
            painter.setPen(QPen(self.theme.q("accent", int(255 * sel)), 2.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box, 14, 14)
        painter.end()

    @staticmethod
    def _rounded(rect: QRectF, radius: float) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        return path


class Radar(QWidget):
    """The 24 dimensions of a sentence as a polygon: what echo 'felt' when it read it."""

    def __init__(self, theme) -> None:
        super().__init__()
        self.theme = theme
        self.values: list[float] = [0.0] * vectors.SIZE
        self.setMinimumSize(250, 250)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_vector(self, values) -> None:
        self.values = list(values) if values else [0.0] * vectors.SIZE
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        count = vectors.SIZE
        c = QPointF(self.width() / 2, self.height() / 2)
        radius = min(self.width(), self.height()) / 2 - 34
        for ring in (0.33, 0.66, 1.0):
            painter.setPen(QPen(self.theme.tint(26), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(c, radius * ring, radius * ring)
        points = []
        for i, name in enumerate(vectors.NAMES):
            angle = -math.pi / 2 + 2 * math.pi * i / count
            ux, uy = math.cos(angle), math.sin(angle)
            painter.setPen(QPen(self.theme.tint(16), 1))
            painter.drawLine(c, QPointF(c.x() + ux * radius, c.y() + uy * radius))
            value = clamp(abs(self.values[i]))
            points.append(QPointF(c.x() + ux * radius * value, c.y() + uy * radius * value))
            strong = value > 0.25
            painter.setPen(qcolor(self.theme.text if strong else self.theme.muted))
            painter.setFont(self.theme.qfont(7.5, 600 if strong else 400))
            lx, ly = c.x() + ux * (radius + 18), c.y() + uy * (radius + 12)
            painter.drawText(QRectF(lx - 24, ly - 8, 48, 16), Qt.AlignCenter, vectors.LABELS[name])
        polygon = QPolygonF(points)
        painter.setBrush(self.theme.q("accent", 70))
        painter.setPen(QPen(self.theme.q("accent"), 1.6))
        painter.drawPolygon(polygon)
        painter.end()


class GrowthChart(QWidget):
    """Last two weeks: how many answers echo gave alone vs. how many needed the provider."""

    def __init__(self, theme) -> None:
        super().__init__()
        self.theme = theme
        self.data: list[dict] = []
        self.setMinimumHeight(110)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_data(self, data: list[dict]) -> None:
        self.data = data
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(4, 6, -4, -18)
        if not self.data:
            painter.setPen(qcolor(self.theme.muted))
            painter.setFont(self.theme.qfont(9))
            painter.drawText(self.rect(), Qt.AlignCenter, "لسه مفيش بيانات، ابدأ الكلام")
            painter.end()
            return
        peak = max(1, max(d["local"] + d["provider"] for d in self.data))
        slot = rect.width() / max(1, len(self.data))
        bar = min(26.0, slot * 0.6)
        for i, day in enumerate(self.data):
            x = rect.left() + slot * i + (slot - bar) / 2
            local_h = rect.height() * day["local"] / peak
            provider_h = rect.height() * day["provider"] / peak
            painter.setPen(Qt.NoPen)
            painter.setBrush(self.theme.q("accent"))
            painter.drawRoundedRect(QRectF(x, rect.bottom() - local_h, bar, max(2.0, local_h)), 4, 4)
            painter.setBrush(self.theme.tint(50))
            painter.drawRoundedRect(QRectF(x, rect.bottom() - local_h - provider_h - 2, bar, max(0.0, provider_h)), 4, 4)
            painter.setPen(qcolor(self.theme.muted))
            painter.setFont(self.theme.qfont(7))
            painter.drawText(QRectF(x - 6, rect.bottom() + 3, bar + 12, 12), Qt.AlignCenter, str(day["day"])[8:10])
        painter.end()


class Ring(QWidget):
    def __init__(self, theme) -> None:
        super().__init__()
        self.theme, self.value = theme, 0.0
        self.setFixedSize(96, 96)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_value(self, value: float) -> None:
        self.value = clamp(value)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(9, 9, -9, -9)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(self.theme.tint(30), 9, Qt.SolidLine, Qt.RoundCap))
        painter.drawEllipse(rect)
        painter.setPen(QPen(self.theme.q("accent"), 9, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(rect, 90 * 16, int(-360 * 16 * self.value))
        painter.setPen(qcolor(self.theme.text))
        painter.setFont(self.theme.qfont(15, 700))
        painter.drawText(self.rect(), Qt.AlignCenter, f"{round(self.value * 100)}%")
        painter.end()


class Stat(QWidget):
    def __init__(self, label: str, theme) -> None:
        super().__init__()
        self.label, self.number, self.theme = label, "0", theme
        self.setMinimumHeight(62)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_number(self, number) -> None:
        self.number = str(number)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(14))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)
        painter.setPen(qcolor(self.theme.text))
        painter.setFont(self.theme.qfont(17, 700))
        painter.drawText(QRectF(0, 6, self.width(), 32), Qt.AlignCenter, self.number)
        painter.setPen(qcolor(self.theme.muted))
        painter.setFont(self.theme.qfont(8.5))
        painter.drawText(QRectF(0, 36, self.width(), 20), Qt.AlignCenter, self.label)
        painter.end()


class SideButton(QAbstractButton, Animated):
    def __init__(self, kind: str, label: str, theme) -> None:
        super().__init__()
        self._init_anim()
        self.kind, self.label, self.theme, self.active = kind, label, theme, False
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self.go("on", 0.0, snap=True)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_active(self, on: bool) -> None:
        self.active = on
        self.go("on", 1.0 if on else 0.0)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        on = clamp(self.val("on"))
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(mix(QColor(0, 0, 0, 0), self.theme.q("accent", 46), on))
        painter.drawRoundedRect(rect, 12, 12)
        colour = mix(qcolor(self.theme.muted), qcolor(self.theme.accent), on)
        icons.draw(painter, self.kind, QRectF(rect.right() - 32, rect.center().y() - 9, 18, 18), colour, weight=1.5)
        painter.setPen(mix(qcolor(self.theme.muted), qcolor(self.theme.text), on))
        painter.setFont(self.theme.qfont(10, 600 if self.active else 500))
        painter.drawText(QRectF(rect.left() + 10, rect.top(), rect.width() - 46, rect.height()),
                         Qt.AlignVCenter | Qt.AlignRight, self.label)
        painter.end()


# -- the window ----------------------------------------------------------------------
class SettingsWindow(Bubble):
    def __init__(self, host) -> None:
        super().__init__(host.theme, "الإعدادات", (860, 600))
        self.host = host
        self.settings = host.settings
        self.setMinimumSize(760, 520)
        self.setLayoutDirection(Qt.RightToLeft)
        self._themed: list = []
        self._probes = {"voice": self._probe_voice, "camera": self._probe_camera}
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(lambda: config_module.save(self.settings))
        self._refresh = QTimer(self)
        self._refresh.setInterval(3000)
        self._refresh.timeout.connect(self._refresh_learning)

        shell = QWidget()
        row = QHBoxLayout(shell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        side = QVBoxLayout()
        side.setSpacing(3)
        self.side_buttons: dict[str, SideButton] = {}
        self.stack = QStackedWidget()
        for index, (key, icon, label) in enumerate(PAGES):
            button = SideButton(icon, i18n.tr(label), self.theme)
            button.setFixedWidth(168)
            button.clicked.connect(lambda _=False, i=index: self.show_page(i))
            side.addWidget(button)
            self.side_buttons[key] = button
            self._themed.append(button)
        side.addStretch(1)
        row.addLayout(side)
        row.addWidget(self.stack, 1)
        self.set_content(shell)

        builders = (self._page_look, self._page_notch, self._page_ai, self._page_learn,
                    self._page_skills, self._page_search, self._page_voice, self._page_camera,
                    self._page_update, self._page_data, self._page_about)
        self._builders = builders
        for build in builders:
            self.stack.addWidget(self._scroll(build()))
        self.show_page(0)
        self.set_theme(self.theme)

    def _rebuild_pages(self) -> None:
        """Build every page again from the settings dict: a restored backup changed them."""
        while self.stack.count():
            page = self.stack.widget(0)
            self.stack.removeWidget(page)
            page.deleteLater()
        self.theme_cards, self.shape_cards = {}, {}
        self._probes = {"voice": self._probe_voice, "camera": self._probe_camera}
        for build in self._builders:
            self.stack.addWidget(self._scroll(build()))
        self.set_theme(self.host.theme)
        self.show_page(0)

    # -- plumbing ----------------------------------------------------------------
    def _scroll(self, page: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(page)
        return area

    def _page(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 0, 10, 12)
        layout.setSpacing(8)
        heading = Heading(title, self.theme)
        self._themed.append(heading)
        layout.addWidget(heading)
        return page, layout

    def _row(self, layout: QVBoxLayout, title: str, hint: str, control: QWidget) -> Row:
        row = Row(title, hint, control, self.theme)
        self._themed.append(row)
        layout.addWidget(row)
        return row

    def _get(self, path: str, default=None):
        node = self.settings
        for key in path.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    def _set(self, path: str, value, apply: bool = True) -> None:
        keys = path.split(".")
        node = self.settings
        for key in keys[:-1]:
            node = node.setdefault(key, {})
        node[keys[-1]] = value
        self._save_timer.start()
        if apply:
            self.host.apply_settings()

    def _toggle(self, path: str, default: bool = False, apply: bool = True) -> Toggle:
        toggle = Toggle(self.theme, bool(self._get(path, default)))
        toggle.toggled.connect(lambda on: self._set(path, bool(on), apply))
        return toggle

    def _combo(self, path: str, items, default, apply: bool = False, width: int = 190) -> QComboBox:
        """A drop-down over (value, label) pairs bound to a setting."""
        box = QComboBox()
        box.setFixedWidth(width)
        for value, label in items:
            box.addItem(i18n.tr(label), value)
        index = box.findData(self._get(path, default))
        box.setCurrentIndex(max(0, index))
        box.currentIndexChanged.connect(lambda i: self._set(path, box.itemData(i), apply))
        return box

    def _label(self, layout: QVBoxLayout, text: str = "") -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(label)
        return label

    def _line(self, path: str, width: int = 190, apply: bool = False, ltr: bool = True) -> QLineEdit:
        edit = QLineEdit(str(self._get(path, "") or ""))
        edit.setFixedWidth(width)
        if ltr:
            edit.setLayoutDirection(Qt.LeftToRight)
        edit.editingFinished.connect(lambda: self._set(path, edit.text().strip(), apply))
        return edit

    def _slider(self, path: str, low: int, high: int, default: int, suffix: str = "") -> QWidget:
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        slider = GlassSlider(self.theme, height=26)
        slider.setFixedWidth(180)
        value = int(self._get(path, default))
        slider.set_value((value - low) / (high - low), animate=False)
        label = QLabel(f"{value}{suffix}")
        label.setMinimumWidth(52)
        label.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        holder.label = label
        slider.moved.connect(lambda v: label.setText(f"{round(low + v * (high - low))}{suffix}"))
        slider.released.connect(lambda v: self._set(path, round(low + v * (high - low))))
        layout.addWidget(slider)
        layout.addWidget(label)
        holder.slider = slider
        holder.set_theme = lambda theme: (slider.set_theme(theme),
                                          label.setStyleSheet(f"color:{theme.muted}; background:transparent;"))
        return holder

    def show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        probe = self._probes.pop(PAGES[index][0], None)      # slow lookups run once, in the background
        if probe is not None:
            probe()
        for i, (key, _, _) in enumerate(PAGES):
            self.side_buttons[key].set_active(i == index)
        key = PAGES[index][0]
        if key == "learn":
            self._refresh_learning()
            self._refresh.start()
        else:
            self._refresh.stop()
        if hasattr(self, "preview_timer"):
            self.preview_timer.start() if key == "camera" else self.preview_timer.stop()

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        alive = []
        for part in getattr(self, "_themed", []):
            try:
                if hasattr(part, "set_theme"):
                    part.set_theme(theme)
                alive.append(part)
            except RuntimeError:              # the page it lived on was rebuilt or closed
                continue
        self._themed = alive
        for name in ("theme_cards", "shape_cards"):
            for card in getattr(self, name, {}).values():
                try:
                    card.set_theme(theme)
                except RuntimeError:
                    continue

    def show_centered(self, source=None) -> None:
        super().show_centered(source)
        self._refresh_learning()

    def closeEvent(self, event) -> None:
        self._refresh.stop()
        super().closeEvent(event)

    def close_bubble(self) -> None:
        self._refresh.stop()
        if hasattr(self, "preview_timer"):
            self.preview_timer.stop()
        config_module.save(self.settings)
        super().close_bubble()

    # -- pages -------------------------------------------------------------------
    def _page_look(self) -> QWidget:
        page, layout = self._page("المظهر")
        self.theme_cards: dict[str, Card] = {}
        self.theme_grid = QWidget()
        self.theme_flow = QVBoxLayout(self.theme_grid)
        self.theme_flow.setContentsMargins(0, 0, 0, 0)
        self.theme_flow.setSpacing(10)
        layout.addWidget(self.theme_grid)
        self._fill_themes()
        add = Pill("استورد ثيم (JSON)", self.theme, kind="plus", height=34)
        add.clicked.connect(self._import_theme)
        self._themed.append(add)
        self._row(layout, "ثيم جديد", "حط ملف JSON في فولدر themes وهيظهر هنا لوحده.", add)

        layout.addSpacing(6)
        shapes = QWidget()
        shape_row = QHBoxLayout(shapes)
        shape_row.setContentsMargins(0, 0, 0, 0)
        self.shape_cards: dict[str, Card] = {}
        for mode, label in ((shape_module.ATTACHED, "ملزوق في الحافة"), (shape_module.FLOATING, "عايم زي الآيفون")):
            card = Card(self.theme, label, self._shape_preview(mode))
            card.clicked.connect(lambda _=False, m=mode: self._pick_shape(m))
            shape_row.addWidget(card)
            self.shape_cards[mode] = card
        shape_row.addStretch(1)
        layout.addWidget(shapes)
        self._mark_shape()
        layout.addStretch(1)
        return page

    def _fill_themes(self) -> None:
        while self.theme_flow.count():
            item = self.theme_flow.takeAt(0)
            if item.layout() is not None:
                while item.layout().count():
                    w = item.layout().takeAt(0).widget()
                    if w is not None:
                        w.deleteLater()
        self.theme_cards.clear()
        ids = self.host.themes.ids()
        for start in range(0, len(ids), 4):
            line = QHBoxLayout()
            line.setSpacing(10)
            for theme_id in ids[start:start + 4]:
                theme = self.host.themes.get(theme_id)
                card = Card(self.theme, self.host.themes.label(theme_id), self._theme_preview(theme))
                card.clicked.connect(lambda _=False, t=theme_id: self._pick_theme(t))
                line.addWidget(card)
                self.theme_cards[theme_id] = card
            line.addStretch(1)
            self.theme_flow.addLayout(line)
        self._mark_theme()

    @staticmethod
    def _theme_preview(theme):
        def paint(painter, rect):
            painter.fillRect(rect, qcolor(theme.panel))
            pill = QRectF(rect.center().x() - 30, rect.top() + 8, 60, 16)
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(theme.surface))
            painter.drawRoundedRect(pill, 8, 8)
            painter.setBrush(qcolor(theme.accent))
            painter.drawEllipse(QRectF(pill.left() + 14, pill.center().y() - 2.5, 5, 5))
            painter.drawEllipse(QRectF(pill.left() + 25, pill.center().y() - 2.5, 5, 5))
            painter.setBrush(qcolor(theme.accent2))
            painter.drawRoundedRect(QRectF(rect.left() + 10, rect.bottom() - 18, rect.width() * 0.45, 7), 3.5, 3.5)
            painter.setBrush(qcolor(theme.muted, 120))
            painter.drawRoundedRect(QRectF(rect.left() + 10, rect.bottom() - 30, rect.width() * 0.7, 6), 3, 3)
        return paint

    def _shape_preview(self, mode: str):
        def paint(painter, rect):
            painter.fillRect(rect, self.theme.tint(10))
            top = rect.top() + (0 if mode == shape_module.ATTACHED else 9)
            path = shape_module.island_path(70, 22, 11, mode)
            painter.save()
            painter.translate(rect.center().x() - 35, top)
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(self.theme.surface))
            painter.drawPath(path)
            painter.setPen(QPen(self.theme.q("accent", 120), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
            painter.restore()
        return paint

    def _mark_theme(self) -> None:
        current = self._get("ui.theme", "midnight")
        for key, card in self.theme_cards.items():
            card.select(key == current)

    def _mark_shape(self) -> None:
        current = self._get("ui.shape", shape_module.ATTACHED)
        for key, card in self.shape_cards.items():
            card.select(key == current)

    def _pick_theme(self, theme_id: str) -> None:
        self._set("ui.theme", theme_id)
        self.set_theme(self.host.theme)
        self._mark_theme()

    def _pick_shape(self, mode: str) -> None:
        self._set("ui.shape", mode)
        self._mark_shape()

    def _import_theme(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "اختار ملف ثيم", "", "Theme (*.json)")
        if not name:
            return
        ok, message = self.transfer().import_file("theme", Path(name))
        self.host.notify(message, 3200)
        if ok:
            self._fill_themes()

    def _page_notch(self) -> QWidget:
        page, layout = self._page("النوتش")
        lang = QComboBox()
        lang.addItem(i18n.tr("لغة النظام"), "system")
        for code, name in i18n.available().items():
            lang.addItem(name, code)
        current = self._get("ui.language", "ar")
        lang.setCurrentIndex(max(0, lang.findData(current)))
        lang.currentIndexChanged.connect(lambda i: self._set("ui.language", lang.itemData(i)))
        self._row(layout, "لغة الواجهة", "اللغة تتغير بعد إعادة تشغيل echo.", lang)
        self._row(layout, "echo فوق كل النوافذ", "النوتش يفضل ظاهر فوق التطبيقات.", self._toggle("app.always_on_top", True))
        self._row(layout, "أحتفل لما حاجة تخلص", "كونفيتي صغير في النوتش من غير صوت.", self._toggle("ui.celebrate", True))
        self._row(layout, "المزاج يتغير مع الوقت", "رايق الصبح، هادي بالليل، وبيتأثر بطريقة استخدامك.", self._toggle("ui.mood_clock", True))
        self._row(layout, "عرض النوتش المفتوح", "", self._slider("ui.open.width", 480, 900, 600, "px"))
        self._row(layout, "ارتفاعه", "", self._slider("ui.open.height", 300, 640, 372, "px"))
        self._row(layout, "استدارة النوتش المفتوح", "", self._slider("ui.open.radius", 16, 40, 26, "px"))
        self._row(layout, "عرضه وهو مقفول", "", self._slider("ui.closed.width", 90, 220, 120, "px"))
        self._row(layout, "ارتفاعه وهو مقفول", "", self._slider("ui.closed.height", 28, 64, 36, "px"))
        self._row(layout, "استدارة النوتش المقفول", "", self._slider("ui.closed.radius", 10, 32, 18, "px"))
        self._row(layout, "عرض حالة الانتباه", "", self._slider("ui.attention.width", 140, 240, 168, "px"))
        self._row(layout, "ارتفاع حالة الانتباه", "", self._slider("ui.attention.height", 32, 64, 40, "px"))
        self._row(layout, "استدارة حالة الانتباه", "", self._slider("ui.attention.radius", 12, 32, 20, "px"))
        view = QComboBox()
        self._closed_views = (("eyes", "العيون"), ("clock", "الساعة"), ("date", "التاريخ"),
                              ("battery", "البطارية"), ("stats", "اللي echo اتعلمه"))
        for key, label in self._closed_views:
            view.addItem(label, key)
        view.setCurrentIndex(max(0, [k for k, _ in self._closed_views].index(self._get("ui.closed_view", "eyes"))
                                 if self._get("ui.closed_view", "eyes") in dict(self._closed_views) else 0))
        view.currentIndexChanged.connect(lambda i: self._set("ui.closed_view", view.itemData(i)))
        self._row(layout, "النوتش وهو مقفول بيعرض", "الإشعارات والميديا بتظهر فوق أي اختيار.", view)
        self._row(layout, "العيون تتحول لموجات لما الميديا تشتغل", "وبيظهر اسم التطبيق اللي شغّال.", self._toggle("ui.media_takeover", True))
        self._row(layout, "اسم الأغنية في النوتش المقفول", "بيبدّل اسم التطبيق باسم الأغنية الحالية.", self._toggle("ui.media.show_title", False))
        self._row(layout, "موجات الميديا وهي ساكنة", "تظهر موجة خفيفة حتى من غير ما يكون فيه ميديا.", self._toggle("ui.media.waveform_when_idle", True))
        self._row(layout, "سرعة تحديث الميديا", "قيمة أقل أسرع لكن بتستهلك موارد أكتر.", self._slider("ui.media.poll_ms", 500, 5000, 2000, "ms"))
        self._row(layout, "الإشعارات في النوتش", "إشعارات echo وأي حاجة تتبعت بـ /notify.", self._toggle("notifications.enabled", True))
        self._row(layout, "إشعارات ويندوز", "بتحتاج إذن من ويندوز، وبتشتغل فوراً من غير إعادة تشغيل.", self._toggle("notifications.windows", False))
        self._row(layout, "غلاف الألبوم في الميديا", "بيعرض صورة الأغنية الحقيقية لو التطبيق بيدّيها.", self._toggle("ui.media.album_art", True))
        self._row(layout, "نص الإشعار", "لو اتقفل بيظهر اسم التطبيق بس من غير المحتوى.", self._toggle("notifications.show_body", True))
        self._row(layout, "ممنوع الإزعاج", "الإشعارات بتتخزن في اللوحة من غير ما تظهر.", self._toggle("notifications.dnd", False))
        self._row(layout, "ممنوع الإزعاج بجدول", "بيشتغل لوحده كل يوم بين الوقتين اللي تحت.", self._toggle("notifications.dnd_schedule", False))
        self._row(layout, "من الساعة", "بصيغة 23:00", self._line("notifications.dnd_from", 90, True))
        self._row(layout, "لحد الساعة", "بصيغة 07:00", self._line("notifications.dnd_to", 90, True))
        self._row(layout, "تطبيقات مكتومة", "أسماء التطبيقات مفصولة بفاصلة — إشعاراتها بتتسجّل من غير ما تظهر.", self._muted_apps_edit())
        self._row(layout, "مدة الإشعار في النوتش", "", self._slider("notifications.duration_ms", 2000, 12000, 4200, "ms"))
        self._row(layout, "يقفل لما تدوس بره", "زي الدايناميك آيلاند.", self._toggle("ui.close_on_blur", True))
        self._row(layout, "نص صغير بيطلع فوق", "اسم الأغنية، ردود echo، وكلام عن اللي اتعلمه.", self._toggle("ui.peek.enabled", True))
        self._row(layout, "مدة النص الطالع", "", self._slider("ui.peek.duration_ms", 1000, 8000, 3200, "ms"))
        self._row(layout, "العيون تتابع الماوس", "", self._toggle("ui.eyes.follow_cursor", True))
        self._row(layout, "العيون تتأثر بمشاعرك", "بتفرح وتزعل مع كلامك.", self._toggle("ui.eyes.show_mood", True))
        self._row(layout, "أيقونة جنب الساعة", "علشان تقدر تقفل echo من هناك (بعد إعادة التشغيل).", self._toggle("ui.tray", True, apply=False))

        hotkey = QLineEdit(str(self._get("ui.hotkey", "ctrl+alt+e")))
        hotkey.setFixedWidth(160)
        hotkey.setLayoutDirection(Qt.LeftToRight)
        hotkey.editingFinished.connect(lambda: self._set("ui.hotkey", hotkey.text().strip().lower(), apply=False))
        self._row(layout, "اختصار فتح echo", "بيشتغل بعد إعادة التشغيل (ويندوز فقط).", hotkey)

        screens = QComboBox()
        from PySide6.QtWidgets import QApplication
        for i, screen in enumerate(QApplication.screens()):
            screens.addItem(f"شاشة {i + 1} — {screen.size().width()}×{screen.size().height()}")
        screens.setCurrentIndex(min(int(self._get("ui.screen", 0)), max(0, screens.count() - 1)))
        screens.currentIndexChanged.connect(lambda i: self._set("ui.screen", i))
        self._row(layout, "الشاشة", "", screens)
        layout.addStretch(1)
        return page

    def _muted_apps_edit(self) -> QLineEdit:
        edit = QLineEdit(", ".join(self._get("notifications.muted_apps", []) or []))
        edit.setFixedWidth(220)
        edit.setLayoutDirection(Qt.LeftToRight)
        edit.editingFinished.connect(lambda: self._set(
            "notifications.muted_apps", [a.strip() for a in edit.text().split(",") if a.strip()]))
        return edit

    def _selftune_summary(self) -> str:
        try:
            from core import selftune
            log = selftune._read(self.host.root / "data" / "selftune.json").get("applied") or []
        except Exception:
            log = []
        if not log:
            return i18n.tr("لسه ما عدّلتش حاجة.")
        return "؛ ".join(f"{c['path']}: {c['old']}→{c['new']}" for c in log[-3:])

    def _selftune_revert(self) -> None:
        from core import selftune
        count = selftune.revert(self.settings, self.host.root / "data" / "selftune.json")
        self.settings.setdefault("selftune", {})["auto"] = False      # undone by hand: do not redo it behind their back
        self._save_timer.start()
        self.host.apply_settings()
        self.host.notify(i18n.tr("اترجّع") + f" {count}", 2400)

    def _page_ai(self) -> QWidget:
        page, layout = self._page("الذكاء")
        self._row(layout, "اسمح لـ mock يسأل الذكاء الخارجي", "من غيره echo هيعتمد على اللي اتعلمه بس.", self._toggle("ai.enabled", True, apply=False))
        providers = QComboBox()
        names = self.host.rt.providers.names()
        providers.addItems(names)
        current = self._get("ai.provider", "")
        if current in names:
            providers.setCurrentText(current)
        providers.currentTextChanged.connect(lambda name: self._set("ai.provider", name, apply=False))
        self._row(layout, "المزوّد", "مفاتيح الـ API بتتحط في config/settings.json.", providers)
        self.test_label = QLabel("")
        self.test_label.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        test = Pill("جرّب الاتصال", self.theme, kind="pulse", height=34)
        test.clicked.connect(self._test_provider)
        self._themed.append(test)
        self._row(layout, "اختبار", "", test)
        layout.addWidget(self.test_label)
        self._row(layout, "mock يكبّر القاموس لوحده", "كل شوية يسأل عن مرادفات وأضداد وجمل جديدة.", self._toggle("learning.auto_grow", False, apply=False))
        self._row(layout, "أزرار 👍/👎 في الشات", "تعلّم echo إيه اللي عجبك.", self._toggle("learning.feedback", True, apply=False))
        layout.addStretch(1)
        return page

    def _test_provider(self) -> None:
        self.test_label.setText("بجرّب…")

        def work() -> None:
            ok, text, error = self.host.rt.providers.ask_sync("قول مرحبا بكلمة واحدة")
            message = f"شغال ✓  «{text[:40]}»" if ok else f"مش شغال: {error[:80]}"
            self.host.bridge.call.emit(lambda: self.test_label.setText(message))
        threading.Thread(target=work, daemon=True).start()

    def _page_learn(self) -> QWidget:
        page, layout = self._page("التعلّم")
        top = QHBoxLayout()
        top.setSpacing(10)
        self.ring = Ring(self.theme)
        self._themed.append(self.ring)
        top.addWidget(self.ring)
        self.stats: dict[str, Stat] = {}
        for key, label in (("words", "كلمات"), ("parts", "أجزاء جمل"), ("lines", "جمل مولّدة"),
                           ("prompts", "حاجات محفوظة"), ("pending", "كلمات مستنية")):
            stat = Stat(label, self.theme)
            self.stats[key] = stat
            self._themed.append(stat)
            top.addWidget(stat, 1)
        layout.addLayout(top)
        caption = QLabel("الدايرة = نسبة اللي echo رد عليه لوحده من غير ما يسأل مزوّد خارجي")
        caption.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        caption.setFont(self.theme.qfont(8.5))
        layout.addWidget(caption)
        self.chart = GrowthChart(self.theme)
        self._themed.append(self.chart)
        layout.addWidget(self.chart)

        actions = QHBoxLayout()
        grow = Pill("كبّر القاموس دلوقتي", self.theme, kind="sparkle", primary=True, height=36)
        grow.clicked.connect(self._grow)
        generate = Pill("ولّد جمل جديدة", self.theme, kind="shuffle", height=36)
        generate.clicked.connect(self._generate)
        for pill in (grow, generate):
            self._themed.append(pill)
            actions.addWidget(pill)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.learn_note = QLabel("")
        self.learn_note.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(self.learn_note)
        self._row(layout, "echo يظبط أداءه حسب استخدامك", "بيغيّر سرعة تحديث الميديا والنظام حسب الأقسام اللي بتفتحها (محلي بالكامل).",
                  self._toggle("selftune.auto", True, apply=False))
        undo = Pill("رجّع التعديلات التلقائية", self.theme, height=34)
        undo.clicked.connect(self._selftune_revert)
        self._themed.append(undo)
        self._row(layout, "التعديلات التلقائية", self._selftune_summary(), undo)

        layout.addSpacing(8)
        playground = QHBoxLayout()
        left = QVBoxLayout()
        title = QLabel("جرّب جملة وشوف echo حسّ بإيه")
        title.setFont(self.theme.qfont(11, 600))
        title.setStyleSheet(f"color:{self.theme.text}; background:transparent;")
        left.addWidget(title)
        self.play_input = QLineEdit()
        self.play_input.setPlaceholderText("مثلاً: أنا مضغوط من الشغل ومش قادر أنام")
        self.play_input.textChanged.connect(self._play)
        left.addWidget(self.play_input)
        self.play_text = QLabel("")
        self.play_text.setWordWrap(True)
        self.play_text.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        left.addWidget(self.play_text)
        left.addStretch(1)
        playground.addLayout(left, 1)
        self.radar = Radar(self.theme)
        self._themed.append(self.radar)
        playground.addWidget(self.radar)
        layout.addLayout(playground)
        layout.addStretch(1)
        return page

    def _refresh_learning(self) -> None:
        if not hasattr(self, "ring"):
            return
        snap = self.host.rt.snapshot()
        self.ring.set_value(snap["local_rate"])
        lex, dic = snap["lexicon"], snap["dictionary"]
        self.stats["words"].set_number(lex["words"] + lex["expressions"])
        self.stats["parts"].set_number(lex["parts"])
        self.stats["lines"].set_number(dic["lines"])
        self.stats["prompts"].set_number(snap["memory"]["prompts"])
        self.stats["pending"].set_number(snap["pending"])
        self.chart.set_data(snap["growth"])

    def _grow(self) -> None:
        self.learn_note.setText("بسأل الذكاء الخارجي عن كلمات جديدة…")

        def work() -> None:
            report = self.host.rt.grow_once()
            errors = report.get("errors") or []
            note = (f"اتضاف {report['total']} حاجة ✨" if report.get("total")
                    else ("مفيش جديد: " + str(errors[0])[:70] if errors else "مفيش جديد دلوقتي"))
            self.host.bridge.call.emit(lambda: (self.learn_note.setText(note), self._refresh_learning()))
        threading.Thread(target=work, daemon=True).start()

    def _generate(self) -> None:
        def work() -> None:
            added = self.host.rt.generator.generate_all()
            count = sum(added.values()) if isinstance(added, dict) else int(added or 0)
            self.host.bridge.call.emit(lambda: (self.learn_note.setText(f"اتولّد {count} جملة جديدة"),
                                                self._refresh_learning()))
        threading.Thread(target=work, daemon=True).start()

    def _play(self, text: str) -> None:
        if not text.strip():
            self.radar.set_vector(None)
            self.play_text.setText("")
            return
        reading = self.host.rt.inference.read(text)
        self.radar.set_vector(reading["vector"])
        if reading["coverage"] <= 0:
            self.play_text.setText("echo لسه ما يعرفش الكلمات دي — هتتحط في قايمة التعلّم.")
            return
        tops = " · ".join(f"{vectors.LABELS[name]} {value:.0%}" for name, value in reading["tops"])
        need = reading.get("need") or "—"
        self.play_text.setText(f"حسّيت بـ: {tops}\nمحتاج: {need}   (فهمت {reading['coverage']:.0%} من الكلام)")

    def _page_skills(self) -> QWidget:
        page, layout = self._page("المهارات")
        note = QLabel("اختار إيه اللي echo ينفّذه لوحده، وإيه اللي يسألك قبله.")
        note.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(note)
        self.skills_box = QWidget()
        self.skills_flow = QVBoxLayout(self.skills_box)
        self.skills_flow.setContentsMargins(0, 0, 0, 0)
        self.skills_flow.setSpacing(8)
        layout.addWidget(self.skills_box)
        self._skill_rows: list = []
        self._fill_skills()
        add = Pill("استيراد مهارة (PY)", self.theme, kind="plus", height=34)
        add.clicked.connect(lambda: self._import_file("skill"))
        self._themed.append(add)
        self._row(layout, "مهارة جديدة", "ملف .py فيه NAME و DESCRIPTION و ARGS و run. بيتحمّل على طول.", add)
        layout.addStretch(1)
        return page

    def _fill_skills(self) -> None:
        """One row per skill. Called again when a skill file is imported, so it appears at once."""
        for row in getattr(self, "_skill_rows", []):
            self.skills_flow.removeWidget(row)
            if row in self._themed:
                self._themed.remove(row)
            row.deleteLater()
        self._skill_rows = []
        skills = self.host.rt.skills
        for name in skills.names():
            toggle = Toggle(self.theme, name in skills.auto and name not in skills.ask)
            toggle.toggled.connect(lambda on, n=name: self._policy(n, on))
            row = self._row(self.skills_flow, name, skills.describe(name), toggle)
            self._skill_rows.append(row)

    def _policy(self, name: str, auto: bool) -> None:
        skills = self.host.rt.skills
        (skills.auto.add if auto else skills.auto.discard)(name)
        (skills.ask.discard if auto else skills.ask.add)(name)
        policy = self.settings.setdefault("skills", {})
        policy["auto_approve"] = sorted(skills.auto)
        policy["ask_before"] = sorted(skills.ask)
        self._save_timer.start()

    # -- search -----------------------------------------------------------------
    def _page_search(self) -> QWidget:
        page, layout = self._page("البحث على الإنترنت")
        self._label(layout, "اكتب /search كلمة في الشات، أو قول «دور على …». ولو سألت عن حاجة بتتغير زي الأسعار والطقس echo هيدوّر لوحده.")
        self._row(layout, "تفعيل البحث", "بيشتغل من غير مفتاح ولا حساب.", self._toggle("search.enabled", True, apply=False))
        self._row(layout, "echo يقرر يدوّر لوحده", "للأسئلة اللي إجابتها بتتغير (أخبار، أسعار، طقس).", self._toggle("search.auto", True, apply=False))
        self._row(layout, "عدد النتايج", "", self._slider("search.limit", 3, 15, 8))
        self._row(layout, "مهلة البحث", "لو محرك بطيء، بيتسابوه ويكملوا الباقي.", self._slider("search.timeout", 3, 20, 8, "s"))
        engines = self._get("search.engines", ["ddg", "bing", "wikipedia", "instant"]) or []
        for key, title, hint in (("ddg", "DuckDuckGo", "النتايج الأساسية."),
                                 ("bing", "Bing", "بيكمّل لو DuckDuckGo اتحجب."),
                                 ("wikipedia", "ويكيبيديا", "إجابة مختصرة عن الأشخاص والأماكن والمفاهيم."),
                                 ("instant", "إجابة فورية", "تعريفات سريعة من DuckDuckGo.")):
            toggle = Toggle(self.theme, key in engines)
            toggle.toggled.connect(lambda on, k=key: self._set_engine(k, bool(on)))
            self._row(layout, f"محرك: {i18n.tr(title)}", hint, toggle)
        self._row(layout, "ملخص بالذكاء", "يلخّص النتايج في جملتين عن طريق المزوّد اللي مختاره.", self._toggle("search.ai_summary", False, apply=False))
        self._row(layout, "سجل البحث", "بيظهر آخر عمليات البحث في نافذة النتايج.", self._toggle("search.history", True, apply=False))
        clear = Pill("مسح السجل", self.theme, height=34)
        clear.clicked.connect(self._clear_search_history)
        self._themed.append(clear)
        self._row(layout, "مسح سجل البحث", "", clear)
        layout.addStretch(1)
        return page

    def _set_engine(self, key: str, on: bool) -> None:
        engines = list(self._get("search.engines", ["ddg", "bing", "wikipedia", "instant"]) or [])
        if on and key not in engines:
            engines.append(key)
        if not on and key in engines and len(engines) > 1:        # at least one engine must stay on
            engines.remove(key)
        self._set("search.engines", engines, apply=False)

    def _clear_search_history(self) -> None:
        history = getattr(self.host.rt, "search_history", None)
        if history is not None:
            history.clear()
        self.host.notify(i18n.tr("اتمسح سجل البحث."), 2400)

    # -- voice ------------------------------------------------------------------
    def _page_voice(self) -> QWidget:
        page, layout = self._page("الصوت")
        self._label(layout, "كل حاجة بتشتغل على جهازك بس: مفيش صوت بيتسجل أو بيتبعت لأي حد.")
        from senses import stt as stt_module, voicemodels
        self.mic_status = QLabel("")
        self.mic_status.setWordWrap(True)
        self.mic_status.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        self._row(layout, "الميكروفون — تحويل الكلام لنص (Vosk)", "بيظهر زرار ميكروفون في الشات.",
                  self._toggle("sensors.microphone.enabled", False, apply=False))
        layout.addWidget(self.mic_status)
        self._row(layout, "لغة الكلام", "echo بيستخدم الموديل المختار للغة دي.",
                  self._combo("sensors.microphone.language", [(c, n) for c, n in voicemodels.LANGUAGES.items()], "ar"))
        self._row(layout, "جهاز الميكروفون", "", self._mic_device_combo())
        self._row(layout, "يبعت الجملة أول ما تخلّص كلام", "", self._toggle("sensors.microphone.auto_send", True, apply=False))
        self._row(layout, "كلمة التنبيه «ايكو»", "النوتش يصحى ويسمعك لما تنادي عليه (بعد إعادة التشغيل).", self._toggle("sensors.microphone.wake_word", False, apply=False))
        self._row(layout, "محادثة صوتية متصلة", "بعد ما يرد عليك بصوته بيفضل يسمع من غير ما تنادي تاني.", self._toggle("sensors.microphone.conversation", True, apply=False))
        self._row(layout, "echo يرد بصوت عالي", "دايماً، مش بس لما تكلمه بصوتك (من أصوات الجهاز نفسه).", self._toggle("sensors.speech.speak_replies", False, apply=False))
        self._row(layout, "كتم الميكروفون", "بيوقف السمع تماماً لحد ما تفتحه.", self._mute_toggle())

        heading = QLabel(i18n.tr("موديلات الصوت"))
        heading.setFont(self.theme.qfont(11, 600))
        heading.setStyleSheet(f"color:{self.theme.text}; background:transparent; padding-top:10px;")
        layout.addWidget(heading)
        self.voice_model_status = self._label(layout, "")
        self.voice_list = QVBoxLayout()
        self.voice_list.setSpacing(6)
        layout.addLayout(self.voice_list)
        import_voice = Pill("استيراد موديل صوت ZIP", self.theme, primary=True)
        import_voice.clicked.connect(self._import_voice_model)
        self._themed.append(import_voice)
        self._voice_import_button = import_voice
        self._row(layout, "موديل مخصص", "اختار ZIP من موديل Vosk، ويتحوّل للموديل الحالي.", import_voice)
        self._refill_voice_models()
        layout.addStretch(1)
        return page

    def _mic_device_combo(self) -> QComboBox:
        """Only "default" at first; the real devices arrive from `_probe_voice` when the page is first shown."""
        box = QComboBox()
        box.setFixedWidth(240)
        box.addItem(i18n.tr("الافتراضي"), None)
        self.mic_devices = box
        box.currentIndexChanged.connect(lambda i: self._set("sensors.microphone.device", box.itemData(i), apply=False)
                                        if not getattr(self, "_filling", False) else None)
        return box

    def _probe_voice(self) -> None:
        """Ask the audio stack what exists, off the UI thread (importing it and listing devices can take seconds)."""
        def work() -> None:
            from senses import stt as stt_module
            try:
                ok, why = stt_module.availability(self.host.root, self.settings)
            except Exception as error:
                ok, why = False, str(error)
            devices = []
            try:
                import sounddevice
                for index, device in enumerate(sounddevice.query_devices()):
                    if int(device.get("max_input_channels", 0)) > 0:
                        devices.append((index, str(device.get("name", index))[:34]))
            except Exception:
                pass                                                   # no audio stack: only "default" is offered

            def done() -> None:
                self.mic_status.setText("جاهز ✓ (Vosk)" if ok else why)
                self._filling = True
                try:
                    for index, name in devices:
                        self.mic_devices.addItem(name, index)
                    self.mic_devices.setCurrentIndex(max(0, self.mic_devices.findData(self._get("sensors.microphone.device", None))))
                finally:
                    self._filling = False
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True, name="echo-probe-voice").start()

    def _refill_voice_models(self) -> None:
        from senses import voicemodels
        while self.voice_list.count():
            item = self.voice_list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        have = {m["id"]: m for m in voicemodels.installed(self.host.root)}
        current = voicemodels.active(self.settings)
        lang = str(self._get("sensors.microphone.language", "ar"))
        rows = [(m_id, voicemodels.LANGUAGES.get(code, code), label, mb)
                for m_id, code, label, mb in voicemodels.CATALOGUE]
        known = {r[0] for r in rows}
        for m_id, info in have.items():
            if m_id not in known:
                rows.append((m_id, "", m_id if m_id != "vosk" else i18n.tr("الموديل الأساسي"), 0))
        for m_id, _lang, label, mb in rows:
            path = f"models/vosk/{m_id}" if m_id != "vosk" else "models/vosk"
            installed_here = m_id in have
            card = QWidget()
            row = QHBoxLayout(card)
            row.setContentsMargins(12, 6, 12, 6)
            text = QLabel(f"{i18n.tr(label)}" + (f"  ·  {mb} MB" if mb else "") + ("  ✓" if installed_here else ""))
            active = installed_here and current.rstrip("/") == path
            text.setStyleSheet(f"color:{self.theme.text if active else self.theme.muted}; background:transparent;")
            row.addWidget(text, 1)
            if installed_here:
                use = Pill(i18n.tr("مستخدم") if active else i18n.tr("استخدم"), self.theme, primary=not active, height=30)
                use.setEnabled(not active)
                use.clicked.connect(lambda _=False, p=path, l=lang: self._use_voice_model(p, l))
                row.addWidget(use)
                if m_id not in ("vosk",) and not active:
                    drop = Pill(i18n.tr("مسح"), self.theme, height=30)
                    drop.clicked.connect(lambda _=False, i=m_id: self._delete_voice_model(i))
                    row.addWidget(drop)
            else:
                get = Pill(i18n.tr("تحميل"), self.theme, primary=True, height=30)
                get.clicked.connect(lambda _=False, i=m_id, b=get: self._download_voice_model(i, b))
                row.addWidget(get)
            card.setStyleSheet(f"background:{self.theme.surface}; border-radius:12px;")
            self.voice_list.addWidget(card)

    def _use_voice_model(self, path: str, lang: str) -> None:
        from senses import voicemodels
        voicemodels.activate(self.settings, path, lang)
        self._save_timer.start()
        self.voice_model_status.setText(i18n.tr("الموديل الحالي:") + f" {path}")
        self._refill_voice_models()

    def _delete_voice_model(self, model_id: str) -> None:
        from senses import voicemodels
        ok, message = voicemodels.remove(self.host.root, model_id)
        self.voice_model_status.setText(i18n.tr("اتمسح الموديل.") if ok else message)
        self._refill_voice_models()

    def _download_voice_model(self, model_id: str, button) -> None:
        from senses import voicemodels
        button.setEnabled(False)
        self.voice_model_status.setText(i18n.tr("جارى تحميل الموديل…"))

        def progress(done: int, total: int) -> None:
            if total:
                percent = int(done * 100 / total)
                self.host.bridge.call.emit(lambda: self.voice_model_status.setText(f"{i18n.tr('جارى تحميل الموديل…')} {percent}%"))

        def work() -> None:
            ok, message = voicemodels.download(self.host.root, model_id, on_progress=progress)

            def done() -> None:
                self.voice_model_status.setText(i18n.tr("تم تحميل الموديل.") if ok else f"{i18n.tr('فشل تحميل الموديل:')} {message}")
                self._refill_voice_models()
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True, name="echo-voice-dl").start()

    def _import_voice_model(self) -> None:
        archive, _ = QFileDialog.getOpenFileName(self, "اختار موديل Vosk ZIP", "", "ZIP (*.zip)")
        if not archive:
            return
        self.voice_model_status.setText(i18n.tr("جارى استيراد موديل الصوت..."))
        import_voice = self._voice_import_button
        import_voice.setEnabled(False)

        def work() -> None:
            from senses import stt
            ok, message, target = stt.import_vosk_zip(self.host.root, Path(archive))

            def done() -> None:
                import_voice.setEnabled(True)
                if ok and target is not None:
                    self._use_voice_model("models/vosk/custom", str(self._get("sensors.microphone.language", "ar")))
                    self.voice_model_status.setText(f"{i18n.tr('تم استيراد الموديل:')} {target}")
                else:
                    self.voice_model_status.setText(f"{i18n.tr('فشل استيراد الموديل:')} {message}")
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True).start()

    # -- camera -----------------------------------------------------------------
    def _page_camera(self) -> QWidget:
        page, layout = self._page("الكاميرا")
        self._label(layout, "مقفولة افتراضياً. الصورة بتتحلل على جهازك وما بتتسجلش ولا بتتبعت لأي حد.")
        from senses import camera as camera_module
        cam_ok, cam_why = camera_module.available()
        camera_toggle = Toggle(self.theme, bool(self._get("sensors.camera.enabled", False)))
        camera_toggle.toggled.connect(self._camera_toggled)
        self.camera_toggle = camera_toggle
        self._row(layout, "الكاميرا — echo يشوفك (OpenCV)", "نقطة خضرا بتفضل ظاهرة في النوتش طول ما الكاميرا شغالة.", camera_toggle)
        self.camera_status = self._label(layout, "" if cam_ok else cam_why)

        # opening cameras to see which exist is slow (seconds on Windows), so the list starts as the
        # one in use and `_probe_camera` fills in the rest in the background when the page is shown
        current = int(self._get("sensors.camera.index", 0))
        picker = QComboBox()
        picker.setFixedWidth(190)
        picker.addItem(f"{i18n.tr('كاميرا')} {current}", current)
        self.camera_picker = picker
        picker.currentIndexChanged.connect(lambda i: self._camera_setting("sensors.camera.index", picker.itemData(i))
                                           if not getattr(self, "_filling", False) else None)
        self._row(layout, "الكاميرا المستخدمة", "", picker)

        def combo(path, items, default):
            box = self._combo(path, items, default)
            box.currentIndexChanged.connect(lambda _i: self._camera_restart())
            return box
        self._row(layout, "طريقة فتح الكاميرا", "DirectShow أسرع في الفتح على ويندوز. جرّب Media Foundation لو مش شغالة.",
                  combo("sensors.camera.backend", [("auto", "تلقائي"), ("dshow", "DirectShow"), ("msmf", "Media Foundation")], "auto"))
        self._row(layout, "الدقة", "دقة أقل = أخف على الجهاز.",
                  self._resolution_combo())
        self._row(layout, "معدل الإطارات", "الأعلى أنعم في تتبع العيون وأتقل على المعالج.",
                  self._slider("sensors.camera.fps", 4, 30, 8, " fps"))
        self._row(layout, "نوع التتبع", "الوضع التلقائي يستخدم تقليد الوش لو mediapipe والموديل موجودين.",
                  combo("sensors.camera.tracker", [("auto", "تلقائي"), ("position", "مكان الوش بس (أخف)")], "auto"))
        self._row(layout, "المعاينة كمراية", "بتقلب صورة المعاينة زي المراية.", self._toggle("sensors.camera.mirror", True, apply=False))
        self._row(layout, "اعتبرني مش موجود بعد", "الوقت اللي بعده echo يعتبر إنك مشيت.", self._slider("sensors.camera.absent_after_s", 2, 30, 4, "s"))
        download_camera = Pill("تحميل موديل الكاميرا", self.theme, primary=True)
        download_camera.clicked.connect(self._download_camera_model)
        self._themed.append(download_camera)
        self._camera_download_button = download_camera
        self._row(layout, "موديل الكاميرا — تتبع الوش", "تحميل face_landmarker.task تلقائياً للمزايا المتقدمة.", download_camera)
        self.camera_model_status = self._label(layout, "")
        self._row(layout, "العيون تبص عليك", "بتتبع مكان وشك قدام الكاميرا.", self._toggle("sensors.camera.look_at_user", True, apply=False))
        self._row(layout, "العيون تقلّد وشك", "تغمز، تكشّر، تبتسم وتميل معاك (محتاج mediapipe وملف النموذج).", self._toggle("sensors.camera.mimic", True, apply=False))
        self._row(layout, "يسلّم عليك لما ترجع", "", self._toggle("sensors.camera.greet", True, apply=False))
        self.preview = QLabel("")
        self.preview.setFixedHeight(190)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(f"background:{self.theme.surface}; border-radius:14px; color:{self.theme.muted};")
        self.preview.setText(i18n.tr("المعاينة هتظهر هنا لما تشغّل الكاميرا"))
        layout.addWidget(self.preview)
        self.preview_timer = QTimer(self)
        self.preview_timer.setInterval(120)
        self.preview_timer.timeout.connect(self._update_preview)
        self._row(layout, "بصمة / Windows Hello", "لسه ما اتنفّذتش.", self._toggle("sensors.biometric.enabled", False, apply=False))
        layout.addStretch(1)
        return page

    def _probe_camera(self) -> None:
        """Find the cameras and the model file off the UI thread, then fill the page in."""
        def work() -> None:
            from senses import camera as camera_module
            try:
                ok, _why = camera_module.available()
                devices = camera_module.list_devices(4, str(self._get("sensors.camera.backend", "auto"))) if ok else []
            except Exception:
                devices = []
            text = self._camera_model_text()

            def done() -> None:
                current = int(self._get("sensors.camera.index", 0))
                self._filling = True
                try:
                    self.camera_picker.clear()
                    for index in sorted(set(devices) | {current}):
                        self.camera_picker.addItem(f"{i18n.tr('كاميرا')} {index}", index)
                    self.camera_picker.setCurrentIndex(max(0, self.camera_picker.findData(current)))
                finally:
                    self._filling = False
                self.camera_model_status.setText(text)
                if not devices:
                    self.camera_status.setText(i18n.tr("ما لقيتش كاميرا دلوقتي."))
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True, name="echo-probe-camera").start()

    def _camera_model_text(self) -> str:
        try:
            from senses import face
            ok, why = face.available(self.host.root)
            return i18n.tr("الموديل جاهز ✓") if ok else why
        except Exception:
            return ""

    def _resolution_combo(self) -> QComboBox:
        box = QComboBox()
        box.setFixedWidth(190)
        for w, h in ((320, 240), (640, 480), (1280, 720)):
            box.addItem(f"{w}×{h}", (w, h))
        pair = (int(self._get("sensors.camera.width", 640)), int(self._get("sensors.camera.height", 480)))
        box.setCurrentIndex(max(0, box.findData(pair)))
        def changed(i: int) -> None:
            w, h = box.itemData(i)
            self._set("sensors.camera.width", w, apply=False)
            self._set("sensors.camera.height", h, apply=False)
            self._camera_restart()
        box.currentIndexChanged.connect(changed)
        return box

    def _camera_setting(self, path: str, value) -> None:
        self._set(path, value, apply=False)
        self._camera_restart()

    def _camera_restart(self) -> None:
        """New device/backend/resolution only matter while the camera runs: reopen it off the UI thread."""
        camera = self.host.camera
        if not getattr(camera, "running", False):
            return
        def work() -> None:
            ok = camera.restart()
            self.host.bridge.call.emit(lambda: self.camera_status.setText("" if ok else (camera.last_error or "")))
        threading.Thread(target=work, daemon=True, name="echo-camera-restart").start()

    def _download_camera_model(self) -> None:
        self.camera_model_status.setText(i18n.tr("جارى تحميل موديل الكاميرا..."))
        self._camera_download_button.setEnabled(False)

        def work() -> None:
            from senses import face
            ok, message = face.download_model(self.host.root)

            def done() -> None:
                self._camera_download_button.setEnabled(True)
                self.camera_model_status.setText(
                    f"{i18n.tr('تم تحميل الموديل:')} {message}" if ok else f"{i18n.tr('فشل تحميل الموديل:')} {message}")
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True).start()

    # -- update -----------------------------------------------------------------
    def _page_update(self) -> QWidget:
        from core import updater
        page, layout = self._page("التحديث")
        self._update_state: dict = {}
        self.update_version = self._label(layout, f"{i18n.tr('الإصدار الحالي:')} {updater.version(self.host.root)}")
        self.update_status = self._label(layout, "")
        self.update_notes = self._label(layout, "")
        self.update_notes.setVisible(False)
        self.update_check_button = Pill("افحص دلوقتي", self.theme, primary=True)
        self.update_check_button.clicked.connect(self._update_check)
        self.update_install_button = Pill("نزّل وثبّت", self.theme)
        self.update_install_button.clicked.connect(self._update_install)
        self.update_install_button.setEnabled(False)
        self.update_skip_button = Pill("تخطّى الإصدار ده", self.theme)
        self.update_skip_button.clicked.connect(self._update_skip)
        self.update_skip_button.setEnabled(False)
        for button in (self.update_check_button, self.update_install_button, self.update_skip_button):
            self._themed.append(button)
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        for button in (self.update_check_button, self.update_install_button, self.update_skip_button):
            row.addWidget(button)
        layout.addWidget(holder)
        self._row(layout, "التحديث مفعّل", "من غيره echo مش بيسأل GitHub خالص.", self._toggle("updates.enabled", True, apply=False))
        self._row(layout, "قناة التحديث", "التجريبية بتشمل إصدارات قبل الإطلاق.",
                  self._combo("updates.channel", [("stable", "مستقرة"), ("beta", "تجريبية")], "stable"))
        self._row(layout, "افحص عند التشغيل", "فحص واحد هادي، ولو فيه جديد بيظهر إشعار.", self._toggle("updates.check_on_start", False, apply=False))
        self._row(layout, "افحص كل", "0 يعني من غير فحص دوري.", self._slider("updates.interval_hours", 0, 72, 0, " h"))
        self._row(layout, "نسخة احتياطية قبل التثبيت", "بيحفظ data وmemory وconfig والموديلات وبيرجّعها بعد التثبيت.",
                  self._toggle("updates.backup_before", True, apply=False))
        self._row(layout, "الريبو", "owner/name على GitHub.", self._line("updates.repo", 220))
        skipped = str(self._get("updates.skip_version", "") or "")
        self.update_skipped = self._label(layout, f"{i18n.tr('إصدار متخطّى:')} {skipped}" if skipped else "")
        layout.addStretch(1)
        return page

    def _update_check(self) -> None:
        from core import updater
        self.update_status.setText(i18n.tr("بسأل GitHub…"))
        self.update_check_button.setEnabled(False)

        def work() -> None:
            state = updater.check(self.host.root, self.settings, force=True)

            def done() -> None:
                self._update_state = state
                self.update_check_button.setEnabled(True)
                self.update_status.setText(i18n.tr_text(updater.describe(state)))
                newer = bool(state.get("ok") and state.get("newer"))
                self.update_install_button.setEnabled(newer)
                self.update_skip_button.setEnabled(newer)
                notes = str(state.get("notes") or "").strip()
                self.update_notes.setVisible(newer and bool(notes))
                self.update_notes.setText(notes[:900] + ("…" if len(notes) > 900 else ""))
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True, name="echo-update-check").start()

    def _update_install(self) -> None:
        from core import updater
        state = dict(self._update_state)
        self.update_install_button.setEnabled(False)
        self.update_status.setText(i18n.tr("بنزّل التحديث…"))

        def progress(done: int, total) -> None:
            if total:
                percent = int(done * 100 / total)
                self.host.bridge.call.emit(lambda: self.update_status.setText(f"{i18n.tr('بنزّل التحديث…')} {percent}%"))

        def work() -> None:
            result = updater.apply(state, self.host.root, on_progress=progress)
            self.host.bridge.call.emit(lambda: (self.update_status.setText(i18n.tr_text(updater.describe_install(result))),
                                                self.update_install_button.setEnabled(not result.get("ok"))))
        threading.Thread(target=work, daemon=True, name="echo-update-install").start()

    def _update_skip(self) -> None:
        latest = str(self._update_state.get("latest") or "")
        if latest:
            self._set("updates.skip_version", latest, apply=False)
            self.update_skipped.setText(f"{i18n.tr('إصدار متخطّى:')} {latest}")
            self.update_skip_button.setEnabled(False)
            self.update_install_button.setEnabled(False)

    def _mute_toggle(self) -> Toggle:
        toggle = Toggle(self.theme, bool(self.host.mic_muted))
        toggle.toggled.connect(lambda on: on != self.host.mic_muted and self.host.toggle_mute())
        return toggle

    def _camera_toggled(self, on: bool) -> None:
        self._set("sensors.camera.enabled", bool(on), apply=False)
        ok = self.host.set_camera(bool(on))
        if on and not ok:
            self.camera_toggle.setChecked(False)
            self.camera_status.setText(self.host.camera.last_error)
        elif not on:
            self.preview.clear()
            self.preview.setText("الكاميرا مقفولة")

    def _update_preview(self) -> None:
        frame = self.host.camera.latest_frame()
        if frame is None:
            return
        from PySide6.QtGui import QImage, QPixmap
        import cv2
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
        self.preview.setPixmap(QPixmap.fromImage(image).scaledToHeight(190, Qt.SmoothTransformation))

    # -- data -------------------------------------------------------------------
    def _page_data(self) -> QWidget:
        """One place for everything that comes in or goes out, in the same shape."""
        page, layout = self._page("البيانات")
        self._label(layout, "كل استيراد بيتأكد من الملف الأول، ومفيش حاجة بتتكتب لو الملف مش مظبوط. "
                            "واللي بيتضاف بيشتغل على طول من غير إعادة تشغيل.")
        for kind, title, hint in (
            ("theme", "استيراد ثيم", "ملف JSON فيه ألوان. بيظهر في لستة الثيمات على طول."),
            ("skill", "استيراد مهارة", "ملف .py فيه NAME و DESCRIPTION و ARGS و run. بتشتغل من غير إعادة تشغيل."),
            ("memory", "استيراد ذاكرة", "ملف JSON فيه أسئلة وردود echo حفظها. بيتضاف للي عنده بالفعل."),
            ("model", "استيراد موديل", "موديل صوت Vosk (ZIP) أو موديل تتبّع وجه (.task)."),
        ):
            pill = Pill("اختار ملف", self.theme, kind="plus", height=34)
            pill.clicked.connect(lambda _=False, k=kind: self._import_file(k))
            self._themed.append(pill)
            self._row(layout, title, hint, pill)

        layout.addSpacing(8)
        learning = self._pill_pair(lambda: self._export_archive("learning"),
                                   lambda: self._import_archive("learning"),
                                   "تصدير", "استيراد")
        self._row(layout, "بيانات التعلّم", "القاموس والذاكرة والجمل المولّدة وسجل التعلّم والاستخدام، في ملف واحد. "
                                             "ينفع تحطه على جهاز تاني.", learning)
        everything = self._pill_pair(lambda: self._export_archive("everything"),
                                     lambda: self._import_archive("everything"),
                                     "تصدير الكل", "استيراد نسخة")
        self._row(layout, "كل بيانات المستخدم", "الإعدادات والثيمات والمهارات والذاكرة وبيانات التعلّم وقائمة الموديلات "
                                                   "والمحادثة، كلها في أرشيف واحد.", everything)
        self.data_note = QLabel("")
        self.data_note.setWordWrap(True)
        self.data_note.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(self.data_note)
        where = QLabel(f"<div dir='ltr'>{self.host.root}</div>")
        where.setTextFormat(Qt.RichText)
        where.setWordWrap(True)
        where.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        where.setFont(self.theme.qfont(8.5))
        layout.addWidget(where)
        layout.addStretch(1)
        return page

    def _pill_pair(self, first, second, first_text: str, second_text: str) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for handler, text, primary in ((first, first_text, True), (second, second_text, False)):
            pill = Pill(text, self.theme, height=34, primary=primary)
            pill.clicked.connect(lambda _=False, h=handler: h())
            self._themed.append(pill)
            row.addWidget(pill)
        return holder

    def transfer(self):
        """The import/export helper for this window, made once."""
        from core.transfer import Transfer
        if getattr(self, "_transfer", None) is None:
            self._transfer = Transfer(self.host.rt, themes=self.host.themes,
                                      chat_log=getattr(self.host, "log", None))
        return self._transfer

    def _data_note(self, message: str, ok: bool = True) -> None:
        if hasattr(self, "data_note"):
            self.data_note.setText(message)
        self.host.notify(message, 3600 if ok else 4200)

    def _import_file(self, kind: str) -> None:
        from core.transfer import FILTERS
        name, _ = QFileDialog.getOpenFileName(self, "اختار ملف", "", FILTERS.get(kind, ""))
        if not name:
            return
        ok, message = self.transfer().import_file(kind, Path(name))
        self._data_note(message, ok)
        if not ok:
            return
        if kind == "theme":
            self._fill_themes()
            self.set_theme(self.host.theme)
        elif kind == "skill":
            self._fill_skills()
        elif kind == "memory":
            self._refresh_learning()

    def _export_archive(self, kind: str) -> None:
        suggested = Path.home() / "Downloads"
        if not suggested.is_dir():
            suggested = Path.home()
        default = str(suggested / f"echo-{'learning' if kind == 'learning' else 'backup'}.zip")
        name, _ = QFileDialog.getSaveFileName(self, "حفظ الأرشيف", default, "ZIP (*.zip)")
        if not name:
            return
        target = Path(name)
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")
        ok, message, path = (self.transfer().export_learning(target) if kind == "learning"
                             else self.transfer().export_everything(target))
        if ok and path is not None:
            message = f"{message} في {path}"
        self._data_note(message, ok)

    def _import_archive(self, kind: str) -> None:
        from core.transfer import FILTERS
        name, _ = QFileDialog.getOpenFileName(self, "اختار أرشيف", "", FILTERS.get(kind, "ZIP (*.zip)"))
        if not name:
            return
        ok, message = self.transfer().import_file(kind, Path(name))
        self._data_note(message, ok)
        if not ok:
            return
        self._fill_themes()
        self._refresh_learning()
        if kind == "everything":
            self.host.apply_settings()          # the restored settings take effect now
            self._rebuild_pages()               # and every page shows the restored values

    def _page_about(self) -> QWidget:
        page, layout = self._page("عن echo")
        text = QLabel(
            "<div dir='rtl'>echo نوتش بيعيش فوق الشاشة: بيتكلم، بيتحكم في الميديا والنظام، وبيتعلم منك.<br><br>"
            "• Esc يقفل، و Ctrl+1/2/3/4 للتنقل بين الأقسام، ودبل كليك على الشات يفتحه كبير.<br>"
            "• /search كلمة: بحث على النت، و /notify نص: إشعار تجريبي.<br>"
            "• الثيمات ملفات JSON في فولدر themes وبتظهر فوراً.<br>"
            "• ذاكرة echo في فولدر memory.</div>")
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        text.setFont(self.theme.qfont(10))
        layout.addWidget(text)
        startup_toggle = Toggle(self.theme, bool(self._get("app.startup", False)))
        startup_toggle.toggled.connect(self._startup_toggled)
        self._row(layout, "فتح echo عند بدء ويندوز", "بيشغّل echo تلقائياً بعد تسجيل الدخول.", startup_toggle)
        self.startup_status = QLabel("")
        self.startup_status.setWordWrap(True)
        self.startup_status.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(self.startup_status)
        layout.addStretch(1)
        return page

    def _startup_toggled(self, on: bool) -> None:
        from core import startup
        self._set("app.startup", bool(on), apply=False)
        ok, message = startup.set_enabled(bool(on), self.host.root)
        if not ok:
            self.startup_status.setText(message)
            sender = self.sender()
            if isinstance(sender, Toggle):
                sender.blockSignals(True)
                sender.setChecked(False)
                sender.blockSignals(False)
            self._set("app.startup", False, apply=False)
        else:
            self.startup_status.setText("تم تحديث التشغيل التلقائي.")
