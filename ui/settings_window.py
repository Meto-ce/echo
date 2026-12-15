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
    ("sensors", "sensor", "الصوت والكاميرا"),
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
                    self._page_skills, self._page_search, self._page_sensors, self._page_about)
        for build in builders:
            self.stack.addWidget(self._scroll(build()))
        self.show_page(0)
        self.set_theme(self.theme)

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
        for i, (key, _, _) in enumerate(PAGES):
            self.side_buttons[key].set_active(i == index)
        key = PAGES[index][0]
        if key == "learn":
            self._refresh_learning()
            self._refresh.start()
        else:
            self._refresh.stop()
        if hasattr(self, "preview_timer"):
            self.preview_timer.start() if key == "sensors" else self.preview_timer.stop()

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        for part in getattr(self, "_themed", []):
            if hasattr(part, "set_theme"):
                part.set_theme(theme)
        for name in ("theme_cards", "shape_cards"):
            for card in getattr(self, name, {}).values():
                card.set_theme(theme)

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
        ok, message = self.host.themes.import_file(Path(name))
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
        self._row(layout, "إشعارات ويندوز", "بتحتاج إذن من ويندوز وإعادة تشغيل (تجريبي).", self._toggle("notifications.windows", False, apply=False))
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
        skills = self.host.rt.skills
        for name in skills.names():
            toggle = Toggle(self.theme, name in skills.auto and name not in skills.ask)
            toggle.toggled.connect(lambda on, n=name: self._policy(n, on))
            self._row(layout, name, skills.describe(name), toggle)
        layout.addStretch(1)
        return page

    def _policy(self, name: str, auto: bool) -> None:
        skills = self.host.rt.skills
        (skills.auto.add if auto else skills.auto.discard)(name)
        (skills.ask.discard if auto else skills.ask.add)(name)
        policy = self.settings.setdefault("skills", {})
        policy["auto_approve"] = sorted(skills.auto)
        policy["ask_before"] = sorted(skills.ask)
        self._save_timer.start()

    def _page_search(self) -> QWidget:
        page, layout = self._page("البحث على الإنترنت")
        note = QLabel("اكتب /search كلمة في الشات، أو قول «دور على …». ولو سألت عن حاجة بتتغير زي الأسعار والطقس echo هيدوّر لوحده.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(note)
        self._row(layout, "تفعيل البحث", "بيستخدم DuckDuckGo من غير مفتاح.", self._toggle("search.enabled", True, apply=False))
        self._row(layout, "echo يقرر يدوّر لوحده", "للأسئلة اللي إجابتها بتتغير (أخبار، أسعار، طقس).", self._toggle("search.auto", True, apply=False))
        self._row(layout, "عدد النتايج", "", self._slider("search.limit", 3, 15, 8))
        layout.addStretch(1)
        return page

    def _page_sensors(self) -> QWidget:
        page, layout = self._page("الصوت والكاميرا")
        note = QLabel("كلها مقفولة افتراضياً، وبتشتغل على جهازك بس: مفيش صوت ولا صورة بتتسجل أو بتتبعت لأي حد.\n"
                      "المزايا دي لسه ما اتجرّبتش على ويندوز حقيقي.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(note)

        from senses import camera as camera_module, stt as stt_module
        ok, why = stt_module.availability(self.host.root, self.settings)
        self.mic_status = QLabel("جاهز ✓ (Vosk)" if ok else why)
        self.mic_status.setWordWrap(True)
        self.mic_status.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        self._row(layout, "الميكروفون — تحويل الكلام لنص (Vosk)", "بيظهر زرار ميكروفون في الشات. الموديل في models/vosk.",
                  self._toggle("sensors.microphone.enabled", False, apply=False))
        layout.addWidget(self.mic_status)
        model_path = self._get("sensors.microphone.model", "models/vosk")
        self.voice_model_status = QLabel(f"الموديل الحالي: {model_path}")
        self.voice_model_status.setWordWrap(True)
        self.voice_model_status.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(self.voice_model_status)
        import_voice = Pill("استيراد موديل صوت ZIP", self.theme, primary=True)
        import_voice.clicked.connect(self._import_voice_model)
        self._themed.append(import_voice)
        self._voice_import_button = import_voice
        self._row(layout, "موديل الصوت المخصص", "اختار ZIP من موديل Vosk واحد، ويتحوّل تلقائياً للموديل الحالي.", import_voice)
        self._row(layout, "يبعت الجملة أول ما تخلّص كلام", "", self._toggle("sensors.microphone.auto_send", True, apply=False))
        self._row(layout, "كلمة التنبيه «ايكو»", "النوتش يصحى ويسمعك لما تنادي عليه (بعد إعادة التشغيل).", self._toggle("sensors.microphone.wake_word", False, apply=False))
        self._row(layout, "محادثة صوتية متصلة", "بعد ما يرد عليك بصوته بيفضل يسمع من غير ما تنادي تاني.", self._toggle("sensors.microphone.conversation", True, apply=False))
        self._row(layout, "echo يرد بصوت عالي", "دايماً، مش بس لما تكلمه بصوتك (من أصوات الجهاز نفسه).", self._toggle("sensors.speech.speak_replies", False, apply=False))
        self._row(layout, "كتم الميكروفون", "بيوقف السمع تماماً لحد ما تفتحه.", self._mute_toggle())

        cam_ok, cam_why = camera_module.available()
        camera_toggle = Toggle(self.theme, bool(self._get("sensors.camera.enabled", False)))
        camera_toggle.toggled.connect(self._camera_toggled)
        self.camera_toggle = camera_toggle
        self._row(layout, "الكاميرا — echo يشوفك (OpenCV)", "نقطة خضرا بتفضل ظاهرة في النوتش طول ما الكاميرا شغالة.", camera_toggle)
        self.camera_status = QLabel("" if cam_ok else cam_why)
        self.camera_status.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(self.camera_status)
        download_camera = Pill("تحميل موديل الكاميرا", self.theme, primary=True)
        download_camera.clicked.connect(self._download_camera_model)
        self._themed.append(download_camera)
        self._camera_download_button = download_camera
        self._row(layout, "موديل الكاميرا — تتبع الوش", "تحميل face_landmarker.task تلقائياً للمزايا المتقدمة.", download_camera)
        self.camera_model_status = QLabel("")
        self.camera_model_status.setWordWrap(True)
        self.camera_model_status.setStyleSheet(f"color:{self.theme.muted}; background:transparent;")
        layout.addWidget(self.camera_model_status)
        self._row(layout, "العيون تبص عليك", "بتتبع مكان وشك قدام الكاميرا.", self._toggle("sensors.camera.look_at_user", True, apply=False))
        self._row(layout, "العيون تقلّد وشك", "تغمز، تكشّر، تبتسم وتميل معاك (محتاج mediapipe وملف النموذج: py main.py --fetch-models).", self._toggle("sensors.camera.mimic", True, apply=False))
        self._row(layout, "يسلّم عليك لما ترجع", "", self._toggle("sensors.camera.greet", True, apply=False))
        self.preview = QLabel("")
        self.preview.setFixedHeight(190)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(f"background:{self.theme.surface}; border-radius:14px; color:{self.theme.muted};")
        self.preview.setText("المعاينة هتظهر هنا لما تشغّل الكاميرا")
        layout.addWidget(self.preview)
        self.preview_timer = QTimer(self)
        self.preview_timer.setInterval(120)
        self.preview_timer.timeout.connect(self._update_preview)
        self._row(layout, "بصمة / Windows Hello", "لسه ما اتنفّذتش.", self._toggle("sensors.biometric.enabled", False, apply=False))
        layout.addStretch(1)
        return page

    def _import_voice_model(self) -> None:
        archive, _ = QFileDialog.getOpenFileName(self, "اختار موديل Vosk ZIP", "", "ZIP (*.zip)")
        if not archive:
            return
        self.voice_model_status.setText("جارى استيراد موديل الصوت...")
        import_voice = self._voice_import_button
        import_voice.setEnabled(False)

        def work() -> None:
            from senses import stt
            ok, message, target = stt.import_vosk_zip(self.host.root, Path(archive))
            def done() -> None:
                import_voice.setEnabled(True)
                if ok and target is not None:
                    self._set("sensors.microphone.model", "models/vosk/custom", apply=False)
                    self.voice_model_status.setText(f"تم استيراد الموديل: {target}")
                else:
                    self.voice_model_status.setText(f"فشل استيراد الموديل: {message}")
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True).start()

    def _download_camera_model(self) -> None:
        self.camera_model_status.setText("جارى تحميل موديل الكاميرا...")
        self._camera_download_button.setEnabled(False)

        def work() -> None:
            from senses import face
            ok, message = face.download_model(self.host.root)
            def done() -> None:
                self._camera_download_button.setEnabled(True)
                self.camera_model_status.setText(
                    f"تم تحميل الموديل: {message}" if ok else f"فشل تحميل الموديل: {message}")
            self.host.bridge.call.emit(done)
        threading.Thread(target=work, daemon=True).start()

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
