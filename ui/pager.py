"""Slides between the notch's sections: the new one glides in, the old one glides out."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget


class Pager(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.pages: list[QWidget] = []
        self.index = 0
        self._anim: QVariantAnimation | None = None
        self._leaving: QWidget | None = None

    def add(self, page: QWidget) -> int:
        page.setParent(self)
        page.hide()
        self.pages.append(page)
        if len(self.pages) == 1:
            page.setGeometry(self.rect())
            page.show()
        return len(self.pages) - 1

    def current(self) -> QWidget:
        return self.pages[self.index]

    def resizeEvent(self, event) -> None:
        if self._anim is None and self.pages:
            self.pages[self.index].setGeometry(self.rect())

    def _finish(self) -> None:
        if self._leaving is not None:
            self._leaving.hide()
            self._leaving.setGraphicsEffect(None)
        self._leaving = None
        current = self.pages[self.index]
        current.setGraphicsEffect(None)
        current.setGeometry(self.rect())
        self._anim = None

    def set_index(self, index: int, animate: bool = True) -> None:
        index = max(0, min(len(self.pages) - 1, index))
        if index == self.index and self._anim is None:
            self.pages[index].setGeometry(self.rect())
            self.pages[index].show()
            return
        if self._anim is not None:
            self._anim.stop()
            self._finish()
        old, new = self.pages[self.index], self.pages[index]
        direction = 1 if index > self.index else -1
        self.index = index
        if not animate or not self.isVisible() or self.width() < 50:
            old.hide()
            new.setGeometry(self.rect())
            new.show()
            return
        width = self.width()
        shift = int(width * 0.30)
        self._leaving = old
        for page in (old, new):
            effect = QGraphicsOpacityEffect(page)
            page.setGraphicsEffect(effect)
        new.setGeometry(direction * shift, 0, width, self.height())
        new.show()
        new.raise_()

        anim = QVariantAnimation(self)
        anim.setDuration(300)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)

        def step(t: float) -> None:
            new.move(int(direction * shift * (1.0 - t)), 0)
            old.move(int(-direction * shift * t), 0)
            new.graphicsEffect().setOpacity(t)
            old.graphicsEffect().setOpacity(1.0 - t)

        anim.valueChanged.connect(step)
        anim.finished.connect(self._finish)
        self._anim = anim
        anim.start()
