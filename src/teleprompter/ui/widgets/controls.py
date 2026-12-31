"""Input controls.

These replace the stock combo boxes and check boxes on the settings pages. A
segmented control shows every option at once, which is what you want when a
choice has to be made quickly under studio lights, and a switch reads as a state
rather than a form field.

Everything here is keyboard reachable and animates with the shared motion tokens.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QColorDialog,
    QHBoxLayout,
    QPushButton,
    QSlider,
    QWidget,
)

from ...core.settings import Range
from ...theme.tokens import MIN_HIT_TARGET, MOTION, RADIUS, SPACE, TYPE, Palette
from ..motion import Tween
from .basic import label, use_tabular_figures


class ToggleSwitch(QAbstractButton):
    """An animated on/off switch."""

    TRACK_WIDTH = 42
    TRACK_HEIGHT = 24
    #: Room around the track for the focus ring.
    INSET = 3

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.sizeHint())
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._palette: Palette | None = None
        self._slide = Tween(self, lambda _v: self.update(), MOTION.fast)
        self.toggled.connect(self._animate)

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def _animate(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if self.isVisible():
            self._slide.to(target)
        else:
            self._slide.jump(target)

    def sizeHint(self) -> QSize:
        return QSize(self.TRACK_WIDTH + 2 * self.INSET, self.TRACK_HEIGHT + 2 * self.INSET)

    def paintEvent(self, _event) -> None:
        palette = self._palette
        if palette is None:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        position = self._slide.value
        track = _blend(QColor(palette.border_strong), QColor(palette.accent), position)
        if not self.isEnabled():
            track = QColor(palette.border)
        elif self.underMouse():
            track = _blend(track, QColor(palette.text), 0.12)

        area = QRectF(self.INSET, self.INSET, self.TRACK_WIDTH, self.TRACK_HEIGHT)
        radius = self.TRACK_HEIGHT / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(area, radius, radius)

        if self.hasFocus():
            # Outside the track: a ring in the accent colour cannot be seen on a
            # track that is filled with it.
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(palette.text_muted), 1.5))
            grow = self.INSET - 1
            painter.drawRoundedRect(
                area.adjusted(-grow, -grow, grow, grow), radius + grow, radius + grow
            )

        knob_size = self.TRACK_HEIGHT - 6
        travel = self.TRACK_WIDTH - knob_size - 6
        painter.setPen(Qt.PenStyle.NoPen)
        off, on = QColor(palette.text), QColor(palette.on_accent)
        if not palette.is_dark:
            off = QColor(palette.surface_raised)
        knob = _blend(off, on, position)
        painter.setBrush(knob if self.isEnabled() else QColor(palette.text_disabled))
        painter.drawEllipse(
            QRectF(area.x() + 3 + travel * position, area.y() + 3, knob_size, knob_size)
        )

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.update()
        return super().event(event)


def _blend(start: QColor, end: QColor, amount: float) -> QColor:
    amount = max(0.0, min(1.0, amount))
    return QColor(
        int(start.red() + (end.red() - start.red()) * amount),
        int(start.green() + (end.green() - start.green()) * amount),
        int(start.blue() + (end.blue() - start.blue()) * amount),
    )


class SegmentedControl(QWidget):
    """A row of mutually exclusive options with an animated selection pill.

    Real buttons underneath, so Tab and Space work and a screen reader reads the
    option names — the pill is decoration painted behind them.
    """

    currentChanged = Signal(int)

    def __init__(self, options: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette: Palette | None = None
        self._pill = Tween(self, lambda _v: self.update(), MOTION.base)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(0)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QPushButton] = []

        for index, text in enumerate(options):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFlat(True)
            button.setMinimumHeight(MIN_HIT_TARGET - 6)
            button.installEventFilter(self)
            self._group.addButton(button, index)
            layout.addWidget(button, 1)
            self._buttons.append(button)

        self._group.idClicked.connect(self._on_clicked)
        self.setFixedHeight(MIN_HIT_TARGET + 4)

        if self._buttons:
            self._buttons[0].setChecked(True)

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._restyle()

    def _restyle(self) -> None:
        palette = self._palette
        if palette is None:
            return
        for button in self._buttons:
            colour = palette.accent if button.isChecked() else palette.text_muted
            weight = TYPE.weight_semibold if button.isChecked() else TYPE.weight_medium
            button.setStyleSheet(
                f"background: transparent; border: none; color: {colour};"
                f" font-weight: {weight}; padding: 0 {SPACE.sm}px;"
            )
        self.update()

    def eventFilter(self, watched, event) -> bool:
        # The buttons draw no border of their own, so focus is painted here.
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.update()
        return super().eventFilter(watched, event)

    def set_current_index(self, index: int, *, animate: bool = True) -> None:
        if not (0 <= index < len(self._buttons)):
            return
        if self._group.checkedId() == index:
            # Clicking an option echoes back through the settings; re-applying it
            # would cut the pill's animation short.
            return
        self._buttons[index].setChecked(True)
        self._restyle()
        self._move_pill(index, animate=animate)

    def _on_clicked(self, index: int) -> None:
        self._restyle()
        self._move_pill(index)
        self.currentChanged.emit(index)

    def _move_pill(self, index: int, *, animate: bool = True) -> None:
        # Tracked as an option number, not pixels, so a resize needs no re-aiming.
        if animate and self.isVisible():
            self._pill.to(float(index))
        else:
            self._pill.jump(float(index))

    def _pill_rect(self) -> QRectF:
        low = int(self._pill.value)
        high = min(low + 1, len(self._buttons) - 1)
        part = self._pill.value - low
        first, second = self._buttons[low].geometry(), self._buttons[high].geometry()
        x = first.x() + (second.x() - first.x()) * part
        width = first.width() + (second.width() - first.width()) * part
        return QRectF(x, 3, width, self.height() - 6)

    def paintEvent(self, _event) -> None:
        palette = self._palette
        if palette is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.setPen(QColor(palette.border_strong))
        painter.setBrush(QColor(palette.surface_raised))
        painter.drawRoundedRect(
            QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), RADIUS.md, RADIUS.md
        )

        if not self._buttons:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_soft(palette.accent, 0.18 if palette.is_dark else 0.13))
        painter.drawRoundedRect(self._pill_rect(), RADIUS.sm + 1, RADIUS.sm + 1)

        for button in self._buttons:
            if button.hasFocus():
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(palette.accent), 1.5))
                area = QRectF(button.geometry()).adjusted(1, 1, -1, -1)
                painter.drawRoundedRect(area, RADIUS.sm, RADIUS.sm)


def _soft(hex_colour: str, alpha: float) -> QColor:
    colour = QColor(hex_colour)
    colour.setAlphaF(alpha)
    return colour


class LabeledSlider(QWidget):
    """A slider bound to a :class:`Range`, with a live value chip."""

    valueChanged = Signal(float)
    #: Emitted once the user lets go — expensive work can wait for this.
    editingFinished = Signal(float)

    #: Any shorter and a drag of one pixel skips several values.
    MIN_TRACK = 96

    def __init__(
        self,
        value_range: Range,
        *,
        suffix: str = "",
        decimals: int = 1,
        formatter=None,
        value_width: int = 58,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._range = value_range
        self._suffix = suffix
        self._decimals = decimals
        self._formatter = formatter

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(value_range.slider_minimum, value_range.slider_maximum)
        self.slider.setMinimumWidth(self.MIN_TRACK)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(
            max(1, (value_range.slider_maximum - value_range.slider_minimum) // 10)
        )
        self.slider.valueChanged.connect(self._on_slider)
        self.slider.sliderReleased.connect(lambda: self.editingFinished.emit(self.value()))

        self._chip = label("", "value")
        self._chip.setMinimumWidth(value_width)
        use_tabular_figures(self._chip)
        self._chip.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        layout.addWidget(self.slider, 1)
        layout.addWidget(self._chip)

        self.set_value(value_range.default)

    def value(self) -> float:
        return self._range.from_slider(self.slider.value())

    def set_value(self, value: float, *, notify: bool = False) -> None:
        ticks = self._range.to_slider(value)
        if not notify:
            self.slider.blockSignals(True)
        self.slider.setValue(ticks)
        if not notify:
            self.slider.blockSignals(False)
        self._update_chip()

    def setAccessibleName(self, name: str) -> None:
        super().setAccessibleName(name)
        self.slider.setAccessibleName(name)

    def _on_slider(self, _ticks: int) -> None:
        self._update_chip()
        self.valueChanged.emit(self.value())

    def _update_chip(self) -> None:
        value = self.value()
        if self._formatter is not None:
            self._chip.setText(self._formatter(value))
        elif self._decimals == 0:
            self._chip.setText(f"{round(value)}{self._suffix}")
        else:
            self._chip.setText(f"{value:.{self._decimals}f}{self._suffix}")


class ColorSwatchButton(QPushButton):
    """Opens a colour picker; shows the current colour as a filled chip."""

    colorPicked = Signal(str)

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._color = "#ffffff"
        self._palette: Palette | None = None
        self.setMinimumHeight(MIN_HIT_TARGET)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self.setProperty("variant", "swatch")
        self.clicked.connect(self._pick)

    def color(self) -> str:
        return self._color

    def set_color(self, value: str) -> None:
        self._color = value
        self.setText(value.upper())
        self.setToolTip(f"{self._title} — {value.upper()}. Click to change.")
        self.update()

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self, self._title)
        if chosen.isValid():
            self.set_color(chosen.name())
            self.colorPicked.emit(chosen.name())

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        size = 16
        rect = QRectF(SPACE.md + 1, (self.height() - size) / 2, size, size)
        path = QPainterPath()
        path.addRoundedRect(rect, 4, 4)

        border = QColor(self._palette.border_strong) if self._palette else QColor("#555555")
        painter.setPen(border)
        painter.setBrush(QColor(self._color))
        painter.drawPath(path)
