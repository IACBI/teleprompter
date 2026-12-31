"""Pre-rendered script lines.

At prompter sizes Qt fills every glyph as a vector outline, and a line with its
shadow is three such passes. Repeating that for every visible line on every frame
is what stops scrolling from being smooth. A line looks the same from one frame to
the next, so it is drawn once and then copied.

Copies land on whole device pixels, which on its own would make slow scrolling
tick. Each line is therefore kept at a few vertical offsets, fractions of a pixel
apart, and the nearest one is used.
"""

from __future__ import annotations

from collections.abc import Callable
from math import ceil, floor

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap

#: Transparent border, in logical pixels, for shadows and overhanging glyphs.
PAD = 8

#: Draws one line with its top-left corner at the origin.
Render = Callable[[QPainter], None]


class LineCache:
    """Keeps rendered lines for the part of the script that is on screen."""

    def __init__(self) -> None:
        self._pictures: dict[tuple[int, str, int], QPixmap] = {}
        self._look: tuple = ()
        self._ratio = 1.0
        self._phases = 4
        self._flip_x = False
        self._flip_y = False

    def __len__(self) -> int:
        return len(self._pictures)

    def clear(self) -> None:
        self._pictures.clear()

    def prepare(
        self, look: tuple, ratio: float, device_height: float, flip_x: bool, flip_y: bool
    ) -> None:
        """Start a frame. Anything that changes how a line looks belongs in ``look``."""
        key = (look, ratio, flip_x, flip_y)
        if key != self._look:
            self.clear()
            self._look = key
        self._ratio = ratio
        self._flip_x, self._flip_y = flip_x, flip_y
        # Half a pixel on a 4K panel is as fine as a quarter on an HD one, and
        # the pictures are four times the size.
        self._phases = 4 if device_height <= 1600 else 2

    def keep(self, first: int, last: int) -> None:
        """Forget lines outside ``first`` to ``last``."""
        stale = [key for key in self._pictures if not first <= key[0] < last]
        for key in stale:
            del self._pictures[key]

    def draw(
        self,
        painter: QPainter,
        index: int,
        kind: str,
        area: QRectF,
        opacity: float,
        render: Render,
        part: tuple[float, float] | None = None,
    ) -> None:
        """Draw line ``index`` into ``area``, given in window coordinates.

        ``part`` limits drawing to a horizontal span of the line, measured from
        its left edge before any mirroring.
        """
        ratio = self._ratio
        x, y = (area.x() - PAD) * ratio, (area.y() - PAD) * ratio
        left, top = floor(x), floor(y)
        phase = round((y - top) * self._phases)
        if phase == self._phases:
            top, phase = top + 1, 0

        picture = self._pictures.get((index, kind, phase))
        if picture is None:
            picture = self._render(area, x - left, phase / self._phases, render)
            self._pictures[(index, kind, phase)] = picture

        painter.setOpacity(opacity)
        if part is None:
            painter.drawPixmap(QPointF(left / ratio, top / ratio), picture)
            return

        start, end = part
        if self._flip_x:
            start, end = area.width() - end, area.width() - start
        source_left = max(0, floor((start + PAD) * ratio))
        source_right = min(picture.width(), ceil((end + PAD) * ratio))
        source = QRectF(source_left, 0, source_right - source_left, picture.height())
        painter.drawPixmap(QPointF((left + source_left) / ratio, top / ratio), picture, source)

    def _render(self, area: QRectF, shift_x: float, shift_y: float, render: Render) -> QPixmap:
        ratio = self._ratio
        picture = QPixmap(
            ceil((area.width() + 2 * PAD) * ratio) + 1, ceil((area.height() + 2 * PAD) * ratio) + 1
        )
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.translate(PAD + shift_x / ratio, PAD + shift_y / ratio)
        if self._flip_x:
            painter.translate(area.width(), 0)
            painter.scale(-1, 1)
        if self._flip_y:
            painter.translate(0, area.height())
            painter.scale(1, -1)
        render(painter)
        painter.end()
        return picture
