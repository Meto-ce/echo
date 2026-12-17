"""
Control centre: radios, volume, brightness, battery and a few quick actions.

Tiles flip the moment you click (the change is applied in the background and
confirmed by the next poll), so the panel never feels like it is waiting on
Windows.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from senses.system import battery_state
from ui import icons
from ui.controls import GlassSlider, IconButton, Pill, Tile
from ui.theme import mix, qcolor


class BatteryCard(QWidget):
    def __init__(self, theme, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.state: dict | None = None
        self.setMinimumHeight(64)

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_state(self, state: dict | None) -> None:
        self.state = state
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(16))
        painter.drawRoundedRect(rect, 16, 16)
        if not self.state:
            painter.setPen(qcolor(self.theme.muted))
            painter.setFont(self.theme.qfont(9))
            painter.drawText(rect, Qt.AlignCenter, "مفيش بطارية")
            painter.end()
            return
        percent, plugged = self.state["percent"], self.state["plugged"]
        low = percent <= 20 and not plugged
        colour = qcolor(self.theme.bad if low else self.theme.good if plugged else self.theme.accent)
        pad = 14.0
        painter.setPen(qcolor(self.theme.text))
        painter.setFont(self.theme.qfont(20, 700))
        painter.drawText(QRectF(rect.left() + pad, rect.top() + 10, rect.width() - 2 * pad, 32),
                         Qt.AlignLeft | Qt.AlignVCenter, f"{percent}%")
        painter.setPen(qcolor(self.theme.muted))
        painter.setFont(self.theme.qfont(8.5))
        painter.drawText(QRectF(rect.left() + pad, rect.top() + 40, rect.width() - 2 * pad, 18),
                         Qt.AlignLeft | Qt.AlignVCenter, "بيشحن" if plugged else "على البطارية")
        bar = QRectF(rect.left() + pad, rect.bottom() - 18, rect.width() - 2 * pad, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.theme.tint(30))
        painter.drawRoundedRect(bar, 3, 3)
        painter.setBrush(colour)
        painter.drawRoundedRect(QRectF(bar.left(), bar.top(), max(6.0, bar.width() * percent / 100.0), bar.height()), 3, 3)
        icons.draw(painter, "bolt" if plugged else "battery",
                   QRectF(rect.right() - pad - 18, rect.top() + 14, 18, 18), colour, weight=1.6)
        painter.end()

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(150, 104)


class SystemPanel(QWidget):
    def __init__(self, host, parent=None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.last: dict = {}
        self.brightness_known = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 2, 6, 4)
        root.setSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.wifi = Tile("wifi", "الواي فاي", self.theme)
        self.bluetooth = Tile("bluetooth", "البلوتوث", self.theme)
        self.battery = BatteryCard(self.theme)
        self.mute_tile = Tile("mute", "كتم الصوت", self.theme)
        grid.addWidget(self.wifi, 0, 0)
        grid.addWidget(self.bluetooth, 0, 1)
        grid.addWidget(self.battery, 0, 2)
        grid.addWidget(self.mute_tile, 0, 2)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        root.addLayout(grid)

        volume_row = QHBoxLayout()
        volume_row.setSpacing(10)
        self.volume = GlassSlider(self.theme, icon="volume", height=32)
        self.volume.moved.connect(self._volume_live)
        volume_row.addWidget(self.volume, 1)
        self.volume_down = Pill("وطّي", self.theme, kind="volume", height=32)
        self.volume_up = Pill("علّي", self.theme, kind="volume", height=32)
        self.volume_down.clicked.connect(lambda: self._key("down"))
        self.volume_up.clicked.connect(lambda: self._key("up"))
        volume_row.addWidget(self.volume_down)
        volume_row.addWidget(self.volume_up)
        root.addLayout(volume_row)

        self.brightness = GlassSlider(self.theme, icon="brightness", height=32)
        self.brightness.released.connect(self._set_brightness)
        self.brightness.moved.connect(self._brightness_live)
        self._brightness_pending: float | None = None
        self._brightness_timer = QTimer(self)                  # trailing throttle: at most one write per 220 ms
        self._brightness_timer.setSingleShot(True)
        self._brightness_timer.setInterval(220)
        self._brightness_timer.timeout.connect(self._flush_brightness)
        root.addWidget(self.brightness)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.actions: list[Pill] = []
        for label, kind, handler in (
            ("قفل الشاشة", "lock", self._lock),
            ("لقطة شاشة", "screenshot", lambda: self._open("snip")),
            ("إعدادات ويندوز", "settings", lambda: self._open("settings")),
            ("مدير المهام", "pulse", lambda: self._open("task manager")),
        ):
            pill = Pill(label, self.theme, kind=kind, height=34)
            pill.clicked.connect(handler)
            actions.addWidget(pill)
            self.actions.append(pill)
        root.addLayout(actions)
        root.addStretch(1)

        self.wifi.clicked.connect(lambda: self._toggle("wifi"))
        self.bluetooth.clicked.connect(lambda: self._toggle("bluetooth"))
        self.mute_tile.clicked.connect(lambda: self._key("mute"))
        self._volume_mode(False)
        self.brightness.setVisible(False)

        self._battery_timer = QTimer(self)
        self._battery_timer.setInterval(30000)
        self._battery_timer.timeout.connect(self._read_battery)
        self._battery_timer.start()
        self._read_battery()

        host.bridge.system.connect(self.on_system)
        self.set_theme(self.theme)

    def set_theme(self, theme) -> None:
        self.theme = theme
        for part in (self.wifi, self.bluetooth, self.mute_tile, self.battery, self.volume, self.brightness,
                     self.volume_down, self.volume_up, *self.actions):
            part.set_theme(theme)

    # -- reading ---------------------------------------------------------------
    def _read_battery(self) -> None:
        state = battery_state() if self.host.sense.windows else None
        self.battery.set_state(state)
        self.battery.setVisible(state is not None)
        self.mute_tile.setVisible(state is None)    # share the third cell

    def _volume_mode(self, slider: bool) -> None:
        self.volume.setVisible(slider)
        self.volume_down.setVisible(not slider)
        self.volume_up.setVisible(not slider)

    def on_system(self, payload: dict) -> None:
        self.last = {**self.last, **{k: v for k, v in payload.items() if v is not None}}
        for tile, key in ((self.wifi, "wifi"), (self.bluetooth, "bluetooth")):
            state = payload.get(key)
            if state is None:
                continue
            tile.set_busy(False)
            tile.set_state(bool(state.get("on")), str(state.get("detail", "")), bool(state.get("available", True)))
        volume = payload.get("volume")
        if volume is not None:
            self._volume_mode(True)
            self.volume.set_value(float(volume))
        muted = payload.get("muted")
        if muted is not None:
            self.mute_tile.set_state(bool(muted), "مكتوم" if muted else "شغال")
        elif payload.get("volume") is None and "volume" in payload:
            self.mute_tile.set_state(False, "اضغط للكتم")
        brightness = payload.get("brightness")
        if brightness is not None:
            self.brightness_known = True
            self.brightness.setVisible(True)
            self.brightness.set_value(float(brightness) / 100.0)

    # -- doing -----------------------------------------------------------------
    def _toggle(self, which: str) -> None:
        tile = self.wifi if which == "wifi" else self.bluetooth
        if not tile.available:
            return
        want = not tile.on
        tile.set_state(want, "…", True)                     # flip first, confirm on the next poll
        tile.set_busy(True)
        sense = self.host.sense

        def work() -> str:
            return sense.toggle_wifi(want) if which == "wifi" else sense.toggle_bluetooth(want)

        self.host.run_async(work, then=self.host.poll_system, notify=True)

    def _key(self, action: str) -> None:
        self.host.run_async(lambda: self.host.sense.volume(action, steps=3), then=self.host.poll_system)

    def _volume_live(self, value: float) -> None:
        self.host.sense.set_volume(value)                       # returns at once; the newest value wins

    def _brightness_live(self, value: float) -> None:
        self._brightness_pending = value
        if not self._brightness_timer.isActive():
            self._brightness_timer.start()

    def _flush_brightness(self) -> None:
        value, self._brightness_pending = self._brightness_pending, None
        if value is not None:
            self.host.run_async(lambda: self.host.sense.set_brightness(int(round(value * 100))))

    def _set_brightness(self, value: float) -> None:
        self._brightness_timer.stop()
        self._brightness_pending = None
        self.host.run_async(lambda: self.host.sense.set_brightness(int(round(value * 100))), notify=True)

    def _lock(self) -> None:
        def work() -> str:
            ok, text = self.host.rt.skills.run("lock_screen", {}, approved=True)
            return text
        self.host.run_async(work)

    def _open(self, app: str) -> None:
        def work() -> str:
            ok, text = self.host.rt.skills.run("open_app", {"app": app}, approved=True)
            return text
        self.host.run_async(work)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._read_battery()
        self.host.system_sensor.set_active(True)
        self.host.poll_system()

    def hideEvent(self, event) -> None:
        self.host.system_sensor.set_active(False)
        super().hideEvent(event)
