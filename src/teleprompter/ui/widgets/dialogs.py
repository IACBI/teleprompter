"""Message boxes that show names and file contents literally.

``QMessageBox`` renders anything resembling markup, and a saved script may well
be called ``<b>Final</b>``. These boxes always use plain text.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QWidget

Button = QMessageBox.StandardButton


def _box(parent: QWidget | None, icon: QMessageBox.Icon, title: str, text: str) -> QMessageBox:
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    return box


def ask(
    parent: QWidget | None,
    title: str,
    text: str,
    *choices: Button,
    icon: QMessageBox.Icon = QMessageBox.Icon.Question,
) -> Button:
    """Offer ``choices`` next to Cancel, which is also the default."""
    box = _box(parent, icon, title, text)
    for choice in (*choices, Button.Cancel):
        box.addButton(choice)
    box.setDefaultButton(Button.Cancel)
    return Button(box.exec())


def tell(parent: QWidget | None, title: str, text: str) -> None:
    """Report a problem that needs no decision."""
    box = _box(parent, QMessageBox.Icon.Warning, title, text)
    box.addButton(Button.Ok)
    box.exec()
