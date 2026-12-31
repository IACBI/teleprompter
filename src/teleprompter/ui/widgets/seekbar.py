"""The progress scrubber.

Doubles as chapter navigation: every ``[CHAPTER]`` marker becomes a tick, so the
shape of the script is visible at a glance and any point in it is one click away.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ...theme.tokens import MOTION, Palette
from ..motion import Tween

TRACK_HEIGHT = 6
HOVER_HEIGHT = 10
#: Room either side of the track for the playhead and the focus ring.
MARK_WIDTH = 3
INSET = 8


class SeekBar(QWidget):
    """A click-to-seek progress bar with chapter ticks."""

    seeked = Signal(float)  # 0.0 – 1.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette: Palette | None = None
        self._progress = 0.0
        self._hover = False
        self._shown = Tween(self, lambda _v: self.update(), MOTION.base)
        self._swell = Tween(self, lambda _v: self.update(), MOTION.fast)
        self._hover_fraction = 0.0
        self._marks: tuple[float, ...] = ()

        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(24)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Script progress")
        self.setToolTip("Click anywhere to jump to that point in the script")

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def set_progress(self, value: float) -> None:
        value = max(0.0, min(1.0, value))
        if abs(value - self._progress) < 0.0005:
            return
        # Playback reports a few times a second. On a short script each report is
        # several pixels, so anything visible as a step is glided over instead.
        visible_step = abs(value - self._progress) * self.width() > 1.0
        if int(value * 100) != int(self._progress * 100):
            self.setAccessibleDescription(f"{int(value * 100)} per cent through the script")
        self._progress = value
        if self.isVisible() and (visible_step or self._shown.state() == Tween.State.Running):
            self._shown.to(value)
        else:
            self._shown.jump(value)

    def set_chapter_marks(self, fractions: tuple[float, ...]) -> None:
        if fractions != self._marks:
            self._marks = fractions
            self.update()

    # ── Interaction ───────────────────────────────────────────────────────────
    def _fraction_at(self, x: float) -> float:
        return max(0.0, min(1.0, (x - INSET) / max(1, self.width() - 2 * INSET)))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.seeked.emit(self._fraction_at(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._hover_fraction = self._fraction_at(event.position().x())
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.seeked.emit(self._hover_fraction)
        self.update()
        super().mouseMoveEvent(event)

    def enterEvent(self, event) -> None:
        self._hover = True
        self._sync_swell()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._sync_swell()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._sync_swell()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._sync_swell()

    def _sync_swell(self) -> None:
        self._swell.to(1.0 if self._hover or self.hasFocus() else 0.0)
        self.update()

    def keyPressEvent(self, event) -> None:
        step = 0.05 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.01
        if event.key() == Qt.Key.Key_Left:
            self.seeked.emit(max(0.0, self._progress - step))
        elif event.key() == Qt.Key.Key_Right:
            self.seeked.emit(min(1.0, self._progress + step))
        elif event.key() == Qt.Key.Key_Home:
            self.seeked.emit(0.0)
        elif event.key() == Qt.Key.Key_End:
            self.seeked.emit(1.0)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    # ── Painting ──────────────────────────────────────────────────────────────
    def paintEvent(self, _event) -> None:
        palette = self._palette
        if palette is None:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        swell = self._swell.value
        height = TRACK_HEIGHT + (HOVER_HEIGHT - TRACK_HEIGHT) * swell
        middle = self.height() / 2
        top = middle - height / 2
        radius = height / 2
        width = self.width() - 2 * INSET
        played = width * self._shown.value

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.border_strong if swell > 0.5 else palette.border))
        painter.drawRoundedRect(QRectF(INSET, top, width, height), radius, radius)

        if played > 0:
            painter.setBrush(QColor(palette.accent))
            painter.drawRoundedRect(QRectF(INSET, top, max(height, played), height), radius, radius)

        # Notches cut through the bar, so they show on both halves of it.
        painter.setBrush(QColor(palette.surface))
        last = 0.0
        for fraction in self._marks:
            x = width * fraction
            if x - last >= MARK_WIDTH:  # closer than that and it is one notch anyway
                painter.drawRect(
                    QRectF(INSET + x - MARK_WIDTH / 2, top - 1, MARK_WIDTH, height + 2)
                )
                last = x

        if self._hover:
            marker = QColor(palette.text)
            marker.setAlphaF(0.55 * swell)
            painter.setBrush(marker)
            x = INSET + width * self._hover_fraction
            painter.drawRoundedRect(QRectF(x - 1, top - 3, 2, height + 6), 1, 1)

        head = 6.0 + 1.5 * swell
        painter.setBrush(QColor(palette.accent))
        painter.setPen(QPen(QColor(palette.text if self.hasFocus() else palette.surface), 2.0))
        painter.drawEllipse(QPointF(INSET + played, middle), head, head)
