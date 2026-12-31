"""Status and notification widgets.

Modal dialogs interrupt. Almost everything the app has to say — a file loaded, a
save failed, the microphone disappeared — belongs in a toast that appears,
states the fact, and leaves. Only questions that genuinely block progress stay
modal.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ...core.timing import Pace, ReadingBand
from ...resources import icons
from ...theme.tokens import MOTION, SPACE, Palette
from ..motion import Tween
from .basic import label, use_tabular_figures

#: severity → (icon name, palette attribute holding the accent colour)
_SEVERITY: dict[str, tuple[str, str]] = {
    "info": ("info", "info"),
    "success": ("success", "success"),
    "warning": ("warning", "warning"),
    "error": ("error", "danger"),
}


class Toast(QWidget):
    """A single transient message."""

    TEXT_WIDTH = 300

    def __init__(
        self, text: str, severity: str, palette: Palette, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        # QWidget subclasses need this before they will paint a stylesheet
        # background at all.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("Toast")

        icon_name, colour_attr = _SEVERITY.get(severity, _SEVERITY["info"])
        accent = getattr(palette, colour_attr)

        row = QHBoxLayout(self)
        row.setContentsMargins(SPACE.lg, SPACE.md, SPACE.lg, SPACE.md)
        row.setSpacing(SPACE.md)

        glyph = QLabel()
        glyph.setPixmap(icons.icon_pixmap(icon_name, accent, 18))
        glyph.setFixedSize(18, 18)
        row.addWidget(glyph, 0, Qt.AlignmentFlag.AlignTop)

        # A wrapped label reports too small a height until it knows its width, so
        # the width is settled here: one line if it fits, a fixed column if not.
        message = label(text)
        natural = message.sizeHint().width()
        if natural > self.TEXT_WIDTH or "\n" in text:
            message.setWordWrap(True)
            message.setFixedWidth(self.TEXT_WIDTH)
            message.setMinimumHeight(message.heightForWidth(self.TEXT_WIDTH))
        row.addWidget(message, 1)

        self.setAccessibleName(f"{severity} notification")
        self.setAccessibleDescription(text)

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)
        self._fade = Tween(self, self._opacity.setOpacity, MOTION.base)

        # Owned by the toast, so it can never fire after the toast is gone.
        self.lifetime = QTimer(self)
        self.lifetime.setSingleShot(True)

    def appear(self) -> None:
        self._fade.to(1.0)

    def leave(self, on_done) -> None:
        self._fade.finished.connect(on_done)
        self._fade.to(0.0)
        if self._fade.state() == Tween.State.Stopped:  # reduced motion: no run to finish
            on_done()


class ToastHost(QWidget):
    """Stacks toasts in the bottom-right corner, clear of the transport bar."""

    MARGIN = SPACE.xl
    MAX_VISIBLE = 4

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._palette: Palette | None = None
        self._toasts: list[Toast] = []
        self._waiting: list[tuple[str, str, int]] = []
        self._floor = 0

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(SPACE.sm)
        self._layout.addStretch(1)

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        waiting, self._waiting = self._waiting, []
        for text, severity, duration in waiting:
            self.show_message(text, severity, duration)

    def show_message(self, text: str, severity: str = "info", duration: int = MOTION.toast) -> None:
        if not text:
            return
        if self._palette is None:
            # Problems found while starting up, before there are colours to draw with.
            self._waiting.append((text, severity, duration))
            return

        while len(self._toasts) >= self.MAX_VISIBLE:
            self._remove(self._toasts[0])

        toast = Toast(text, severity, self._palette, self)
        self._layout.addWidget(toast, 0, Qt.AlignmentFlag.AlignRight)
        self._toasts.append(toast)
        toast.show()
        toast.appear()
        toast.lifetime.timeout.connect(lambda: self._dismiss(toast))
        toast.lifetime.start(duration)
        self._reposition()

    def _dismiss(self, toast: Toast) -> None:
        if toast not in self._toasts:
            return
        toast.leave(lambda: self._remove(toast))

    def _remove(self, toast: Toast) -> None:
        if toast not in self._toasts:
            return
        self._toasts.remove(toast)
        self._layout.removeWidget(toast)
        toast.deleteLater()
        self._reposition()

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        width = min(400, parent.width() - 2 * self.MARGIN)
        self.setFixedWidth(max(200, width))
        # The layout only learns about a new toast on the next event-loop pass;
        # without this the stack is sized for the toasts it had before.
        self._layout.activate()
        self.resize(self.width(), self._layout.sizeHint().height())
        self.move(
            QPoint(
                parent.width() - self.width() - self.MARGIN,
                parent.height() - self._floor - self.height() - SPACE.lg,
            )
        )
        self.raise_()

    def set_floor(self, height: int) -> None:
        """Keep the bottom ``height`` pixels of the parent uncovered."""
        self._floor = height
        self._reposition()


class Readout(QWidget):
    """A figure with its unit beside it. Its width never follows the digits."""

    def __init__(
        self, caption: str, widest: str, unit: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACE.xs)

        self._caption = caption
        self._colour: str | None = None
        self._widest = widest
        self._value = label("—", "readout")
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._value)
        if unit:
            row.addWidget(label(unit, "muted"))
        self.setAccessibleName(caption)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # The stylesheet font is only known once the widget is polished.
        use_tabular_figures(self._value)
        self._value.setMinimumWidth(self._value.fontMetrics().horizontalAdvance(self._widest) + 2)

    def set_value(self, text: str, colour: str | None = None) -> None:
        if text != self._value.text():
            self._value.setText(text)
            self.setAccessibleDescription(f"{self._caption}: {text}")
        # Re-parsing a stylesheet eight times a second is not free.
        if colour != self._colour:
            self._colour = colour
            self._value.setStyleSheet(f"color: {colour};" if colour else "")


#: Pace → (label, icon, palette attribute). Colour is never the only cue.
_PACE_LOOK: dict[Pace, tuple[str, str, str]] = {
    Pace.AHEAD: ("Ahead of time", "chevron-down", "info"),
    Pace.ON_TRACK: ("On track", "check", "success"),
    Pace.BEHIND: ("Running late", "warning", "warning"),
    # The badge is only shown once a target exists, so "unknown" means the run
    # has not started rather than that nothing was set.
    Pace.UNKNOWN: ("Ready to start", "info", "text_subtle"),
}

#: Reading band → plain-language description shown next to the WPM figure.
BAND_TEXT: dict[ReadingBand, str] = {
    ReadingBand.SLOW: "Deliberate",
    ReadingBand.COMFORTABLE: "Comfortable",
    ReadingBand.FAST: "Brisk",
    ReadingBand.TOO_FAST: "Hard to follow",
}


class PaceBadge(QWidget):
    """Shows whether the run is on schedule, with an icon and words as well as colour."""

    HEIGHT = 28

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("PaceBadge")
        self.setFixedHeight(self.HEIGHT)
        self._palette: Palette | None = None
        self._pace = Pace.UNKNOWN

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, SPACE.md, 0)
        row.setSpacing(SPACE.sm)

        self._glyph = QLabel()
        self._glyph.setFixedSize(16, 16)
        self._text = label("No target set", "value")
        row.addWidget(self._glyph)
        row.addWidget(self._text)

        self.setAccessibleName("Pace")

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._show()

    def set_pace(self, pace: Pace) -> None:
        # Arrives several times a second while playing and almost never differs.
        if pace is not self._pace:
            self._pace = pace
            self._show()

    def _show(self) -> None:
        if self._palette is None:
            return
        pace = self._pace
        text, icon_name, colour_attr = _PACE_LOOK[pace]
        colour = getattr(self._palette, colour_attr)
        self._glyph.setPixmap(icons.icon_pixmap(icon_name, colour, 16))
        self._text.setText(text)
        self._text.setStyleSheet(f"color: {colour};")
        self.setAccessibleDescription(text)
