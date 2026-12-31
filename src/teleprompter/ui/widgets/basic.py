"""Layout primitives and the icon button."""

from __future__ import annotations

import html
from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...resources import icons
from ...theme.stylesheet import repolish
from ...theme.tokens import MIN_HIT_TARGET, SPACE, Palette


def set_variant(widget: QWidget, variant: str) -> None:
    """Set the ``variant`` style property and repolish so it takes effect."""
    widget.setProperty("variant", variant)
    repolish(widget)


def label(
    text: str, role: str = "", *, wrap: bool = False, align: Qt.AlignmentFlag | None = None
) -> QLabel:
    """A QLabel that renders user content literally.

    ``QLabel`` auto-detects rich text, so a script note containing markup would
    otherwise be interpreted as HTML. Everything here is plain text unless a
    caller deliberately says otherwise.
    """
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    if wrap:
        widget.setWordWrap(True)
    if align is not None:
        widget.setAlignment(align)
    return widget


@contextmanager
def busy() -> Iterator[None]:
    """Show the wait cursor while something blocks the window."""
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QGuiApplication.restoreOverrideCursor()


def plain_tooltip(text: str) -> str:
    """Tooltip markup that shows ``text`` literally.

    Tooltips have no plain text mode, and rendering a script's own words as HTML
    would let an imported file point Qt at an image on someone else's server.
    """
    return f"<qt>{html.escape(text)}</qt>"


def use_tabular_figures(widget: QWidget) -> None:
    """Give every digit the same width, so a running clock does not wobble."""
    font = widget.font()
    # Added in Qt 6.7; the older Qt this package still accepts goes without.
    if hasattr(QFont, "setFeature"):
        font.setFeature(QFont.Tag("tnum"), 1)
        widget.setFont(font)


class Separator(QWidget):
    """A one-pixel rule."""

    def __init__(self, horizontal: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Separator")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        if horizontal:
            self.setFixedHeight(1)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        else:
            self.setFixedWidth(1)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)


class Card(QWidget):
    """A titled container. Pages are built from these instead of group boxes."""

    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        # A QWidget subclass ignores its stylesheet background unless it is told
        # to paint one — without this the cards are invisible.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SPACE.xl, 20, SPACE.xl, SPACE.xl)
        outer.setSpacing(SPACE.lg)

        if title:
            header = QVBoxLayout()
            header.setSpacing(SPACE.xxs)
            header.addWidget(label(title, "title"))
            if subtitle:
                header.addWidget(label(subtitle, "caption", wrap=True))
            outer.addLayout(header)

        self.body = QVBoxLayout()
        self.body.setSpacing(SPACE.lg)
        outer.addLayout(self.body)

    def add(self, widget: QWidget) -> QWidget:
        self.body.addWidget(widget)
        return widget

    def add_layout(self, layout) -> None:
        self.body.addLayout(layout)

    def add_row(
        self, text: str, widget: QWidget, hint: str = "", *, expand: bool = True
    ) -> QWidget:
        """Add a labelled row. Set ``expand=False`` for badges and chips that
        should hug their content instead of filling the column."""
        self.body.addWidget(FieldRow(text, widget, hint, expand=expand))
        return widget

    def add_switch(self, text: str, switch: QWidget, hint: str = "") -> QWidget:
        """Add an on/off setting: description on the left, switch on the right."""
        self.body.addWidget(SwitchRow(text, switch, hint))
        return switch


class FieldRow(QWidget):
    """A labelled control: caption on the left, control on the right."""

    LABEL_WIDTH = 148

    def __init__(
        self,
        text: str,
        control: QWidget,
        hint: str = "",
        parent: QWidget | None = None,
        *,
        expand: bool = True,
    ) -> None:
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SPACE.xxs)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACE.md)

        caption = label(text, "field")
        caption.setFixedWidth(self.LABEL_WIDTH)
        caption.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        caption.setBuddy(control)
        row.addWidget(caption)
        if expand:
            row.addWidget(control, 1)
        else:
            row.addWidget(control, 0)
            row.addStretch(1)
        column.addLayout(row)

        if hint:
            note = label(hint, "caption", wrap=True)
            note.setContentsMargins(self.LABEL_WIDTH + SPACE.md, 0, 0, 0)
            column.addWidget(note)

        if not control.accessibleName():
            control.setAccessibleName(text.rstrip(":"))


class SwitchRow(QWidget):
    """An on/off setting.

    The text gets the full width, so a long description never has to squeeze
    into the caption column, and clicking it works the switch.
    """

    def __init__(
        self, text: str, switch: QWidget, hint: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._switch = switch
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACE.xl)

        words = QVBoxLayout()
        words.setSpacing(SPACE.xxs)
        words.addWidget(label(text, "field", wrap=True))
        if hint:
            words.addWidget(label(hint, "caption", wrap=True))
        row.addLayout(words, 1)
        row.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)

        if not switch.accessibleName():
            switch.setAccessibleName(text)
        if hint:
            switch.setAccessibleDescription(hint)

    def mouseReleaseEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._switch.isEnabled()
            and self.rect().contains(event.position().toPoint())
        ):
            self._switch.click()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mousePressEvent(self, event) -> None:
        # Accepting the press is what makes Qt deliver the release here.
        event.accept()


class IconButton(QPushButton):
    """A button whose face is a vector icon but whose name is real text."""

    def __init__(
        self,
        icon_name: str,
        tooltip: str,
        *,
        size: int = MIN_HIT_TARGET,
        icon_size: int = 18,
        variant: str = "ghost",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._icon_size = icon_size
        # Tells the application sheet to stop imposing padding and a minimum
        # height, so the square geometry below is what actually renders.
        self.setProperty("shape", "fixed")
        self.setFixedSize(QSize(size, size))
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        set_variant(self, variant)

    def apply_palette(self, palette: Palette, color: str | None = None) -> None:
        """Retint the icon when the theme changes."""
        tint = color or (
            palette.text_muted if self.property("variant") == "ghost" else palette.text
        )
        self.setIcon(
            icons.icon(self._icon_name, tint, self._icon_size, disabled=palette.text_disabled)
        )
        self.setIconSize(QSize(self._icon_size, self._icon_size))
