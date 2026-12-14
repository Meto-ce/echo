"""Puts the interface language on Qt widgets.

Arabic strings in the code are the keys (core.i18n). Two hooks cover everything:
  * install() wraps the setters (setText, setToolTip, setPlaceholderText, setWindowTitle), so any text set
    later is translated on its way in;
  * apply(widget) walks a window once and translates what was passed to constructors or combo boxes,
    
Nothing happens while the interface language is Arabic.
"""
from __future__ import annotations

from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QWidget

from core import i18n

_installed = False


def _wrap(cls, name: str) -> None:
    original = getattr(cls, name)

    def patched(self, text, *args, **kwargs):
        if isinstance(text, str) and i18n.language() != "ar":
            text = i18n.tr(text)
        return original(self, text, *args, **kwargs)

    patched.__name__ = name
    setattr(cls, name, patched)


def install() -> None:
    global _installed
    if _installed:
        return
    _installed = True
    for cls, name in ((QLabel, "setText"), (QAbstractButton, "setText"), (QLineEdit, "setPlaceholderText"),
                      (QWidget, "setToolTip"), (QWidget, "setWindowTitle")):
        _wrap(cls, name)


def apply(root: QWidget) -> None:
    """Translate what is already on `root` (the layout itself stays left-to-right, as the app always did)."""
    if root is None:
        return
    if i18n.language() == "ar":
        return
    widgets = [root] + root.findChildren(QWidget)
    for widget in widgets:
        if isinstance(widget, (QLabel, QAbstractButton)):
            text = widget.text()
            new = i18n.tr(text)
            if new != text:
                widget.setText(new)
        elif isinstance(widget, QLineEdit):
            new = i18n.tr(widget.placeholderText())
            if new != widget.placeholderText():
                widget.setPlaceholderText(new)
        elif isinstance(widget, QComboBox):
            for index in range(widget.count()):
                text = widget.itemText(index)
                new = i18n.tr(text)
                if new != text:
                    widget.setItemText(index, new)
        tip = widget.toolTip()
        if tip and i18n.tr(tip) != tip:
            widget.setToolTip(tip)
    title = root.windowTitle()
    if title and i18n.tr(title) != title:
        root.setWindowTitle(title)
