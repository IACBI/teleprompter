"""Visual pickers for the interface theme and the prompter colours.

A name such as "Moss" says little on its own, so each choice is shown as a small
picture of itself. The tiles are ordinary checkable buttons: Tab reaches the
group, the arrow keys move through it, and a screen reader reads the names.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGridLayout, QSizePolicy, QWidget

from ...core.settings import PROMPTER_THEMES
from ...theme.tokens import DARK, LIGHT, RADIUS, SPACE, THEMES, TYPE, Palette

COLUMNS = 4


class _Tile(QAbstractButton):
    """One choice: a preview with its name underneath."""

    PREVIEW_HEIGHT = 58
    CAPTION_HEIGHT = 24
    #: Room for the selection ring around the preview.
    INSET = 4

    def __init__(self, key: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self._palette: Palette | None = None
        self.setText(text)
        self.setCheckable(True)
        self.setAccessibleName(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.sizeHint().height())

    def sizeHint(self) -> QSize:
        return QSize(120, self.PREVIEW_HEIGHT + 2 * self.INSET + self.CAPTION_HEIGHT)

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def paint_preview(self, painter: QPainter, area: QRectF) -> None:
        raise NotImplementedError

    def paintEvent(self, _event) -> None:
        palette = self._palette
        if palette is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        inset = self.INSET
        area = QRectF(inset, inset, self.width() - 2 * inset, self.PREVIEW_HEIGHT)
        clip = QPainterPath()
        clip.addRoundedRect(area, RADIUS.sm, RADIUS.sm)
        painter.save()
        painter.setClipPath(clip)
        self.paint_preview(painter, area)
        painter.restore()

        painter.setBrush(Qt.BrushStyle.NoBrush)
        edge = palette.text_subtle if self.underMouse() else palette.border_strong
        painter.setPen(QPen(QColor(edge), 1.0))
        painter.drawRoundedRect(area, RADIUS.sm, RADIUS.sm)

        if self.isChecked() or self.hasFocus():
            ring = palette.accent if self.isChecked() else palette.text_muted
            style = Qt.PenStyle.DotLine if self.hasFocus() else Qt.PenStyle.SolidLine
            painter.setPen(QPen(QColor(ring), 2.0, style))
            painter.drawRoundedRect(area.adjusted(-3, -3, 3, 3), RADIUS.sm + 3, RADIUS.sm + 3)

        font = QFont(self.font())
        font.setPixelSize(TYPE.small)
        weight = QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Normal
        font.setWeight(weight)
        painter.setFont(font)
        painter.setPen(QColor(palette.accent if self.isChecked() else palette.text_muted))
        caption = QRectF(0, area.bottom() + inset, self.width(), self.CAPTION_HEIGHT)
        painter.drawText(caption, Qt.AlignmentFlag.AlignCenter, self.text())


class _TileGrid(QWidget):
    """An exclusive grid of tiles. Emits the key of the one the user picks."""

    picked = Signal(str)

    def __init__(self, tiles: Sequence[_Tile], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SPACE.sm)
        grid.setVerticalSpacing(SPACE.sm)

        self._group = QButtonGroup(self)
        self.tiles = {tile.key: tile for tile in tiles}
        for index, tile in enumerate(tiles):
            self._group.addButton(tile, index)
            grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
        for column in range(COLUMNS):
            grid.setColumnStretch(column, 1)
        self._group.buttonClicked.connect(lambda tile: self.picked.emit(tile.key))

    def apply_palette(self, palette: Palette) -> None:
        for tile in self.tiles.values():
            tile.apply_palette(palette)

    def current(self) -> str | None:
        tile = self._group.checkedButton()
        return tile.key if isinstance(tile, _Tile) else None

    def set_current(self, key: str | None) -> None:
        """Select ``key``, or nothing at all when it is None or unknown."""
        tile = self.tiles.get(key) if key is not None else None
        if tile is not None:
            tile.setChecked(True)
            return
        checked = self._group.checkedButton()
        if checked is not None:
            # An exclusive group refuses to end up with nothing selected.
            self._group.setExclusive(False)
            checked.setChecked(False)
            self._group.setExclusive(True)


def _paint_panel(painter: QPainter, area: QRectF, theme: Palette) -> None:
    """A miniature control panel: rail, a few lines of script, a play button."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.fillRect(area, QColor(theme.bg))
    rail = QRectF(area.x(), area.y(), area.width() * 0.24, area.height())
    painter.fillRect(rail, QColor(theme.surface))

    def bar(x: float, y: float, width: float, colour: str, height: float = 4.0) -> None:
        painter.setBrush(QColor(colour))
        painter.drawRoundedRect(QRectF(x, y, width, height), height / 2, height / 2)

    left, top = rail.x() + 7, area.y() + 12
    bar(left, top, rail.width() - 14, theme.accent)
    bar(left, top + 11, rail.width() - 16, theme.text_subtle)
    bar(left, top + 22, rail.width() - 19, theme.text_subtle)

    left = rail.right() + 10
    room = area.right() - left - 10
    bar(left, top, room * 0.55, theme.accent)
    bar(left, top + 11, room, theme.text)
    bar(left, top + 22, room * 0.78, theme.text_muted)
    bar(left, area.bottom() - 13, room * 0.34, theme.accent, 7.0)


class _ThemeTile(_Tile):
    def paint_preview(self, painter: QPainter, area: QRectF) -> None:
        if self.key != "system":
            _paint_panel(painter, area, THEMES[self.key])
            return
        # "System" is whichever of the two the desktop asks for: show both.
        _paint_panel(painter, area, DARK)
        corner = QPainterPath()
        corner.moveTo(area.topRight())
        corner.lineTo(area.bottomRight())
        corner.lineTo(area.bottomLeft())
        corner.closeSubpath()
        painter.setClipPath(corner, Qt.ClipOperation.IntersectClip)
        _paint_panel(painter, area, LIGHT)


class ThemePicker(_TileGrid):
    """Chooses the control panel's colours."""

    def __init__(self, parent: QWidget | None = None) -> None:
        tiles: list[_Tile] = [_ThemeTile(name, theme.label) for name, theme in THEMES.items()]
        tiles.append(_ThemeTile("system", "Match system"))
        super().__init__(tiles, parent)


class _PresetTile(_Tile):
    def paint_preview(self, painter: QPainter, area: QRectF) -> None:
        preset = PROMPTER_THEMES[self.key]
        painter.fillRect(area, QColor(preset["bg_color"]))
        font = QFont(self.font())
        font.setPixelSize(TYPE.heading)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(preset["text_color"]))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "Read me")


class PresetPicker(_TileGrid):
    """Chooses the colours the script is read in."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__([_PresetTile(name, name) for name in PROMPTER_THEMES], parent)
