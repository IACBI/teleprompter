"""The page list down the left of the control panel."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QButtonGroup, QPushButton, QVBoxLayout, QWidget

from ..resources import icons
from ..theme.tokens import MIN_HIT_TARGET, MOTION, RADIUS, SPACE, Palette
from .motion import Tween
from .widgets.basic import label

NAV_WIDTH = 188
ICON_SIZE = 18

SHORTCUTS = (("Play or pause", "Ctrl+Enter"), ("Back to start", "Ctrl+R"), ("Full screen", "F11"))


class NavRail(QWidget):
    """Exclusive page buttons with a selection pill that slides between them."""

    pageRequested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("NavRail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(NAV_WIDTH)
        self._palette: Palette | None = None
        self._icons: list[str] = []
        self.buttons: list[QPushButton] = []

        self._pill = Tween(self, lambda _v: self.update(), MOTION.base)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idClicked.connect(self.pageRequested)

        column = QVBoxLayout(self)
        column.setContentsMargins(SPACE.md, SPACE.xl, SPACE.md, SPACE.lg)
        column.setSpacing(SPACE.xs)

        brand = label("TelePrompter", "title")
        brand.setContentsMargins(SPACE.md, 0, 0, SPACE.lg)
        column.addWidget(brand)

        self._pages = QVBoxLayout()
        self._pages.setSpacing(SPACE.xs)
        column.addLayout(self._pages)
        column.addStretch(1)

        for action, keys in SHORTCUTS:
            hint = label(f"{keys}\n{action}", "caption")
            hint.setContentsMargins(SPACE.md, 0, 0, SPACE.xs)
            column.addWidget(hint)

    def add_page(self, title: str, icon_name: str) -> None:
        index = len(self.buttons)
        button = QPushButton(f"  {title}")
        button.setCheckable(True)
        button.setMinimumHeight(MIN_HIT_TARGET + 6)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAccessibleName(title)
        button.setToolTip(f"{title}   (Ctrl+{index + 1})")
        button.setIconSize(icons.icon_size(ICON_SIZE))
        self._group.addButton(button, index)
        self._pages.addWidget(button)
        self.buttons.append(button)
        self._icons.append(icon_name)

    def select(self, index: int, *, animate: bool = True) -> None:
        self.buttons[index].setChecked(True)
        if animate and self.isVisible():
            self._pill.to(float(index))
        else:
            self._pill.jump(float(index))
        self._tint_icons()

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._tint_icons()
        self.update()

    def _tint_icons(self) -> None:
        if self._palette is None:
            return
        for button, name in zip(self.buttons, self._icons, strict=True):
            colour = self._palette.accent if button.isChecked() else self._palette.text_muted
            button.setIcon(icons.icon(name, colour, ICON_SIZE))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._palette is None or not self.buttons:
            return
        low = int(self._pill.value)
        high = min(low + 1, len(self.buttons) - 1)
        first, second = self.buttons[low].geometry(), self.buttons[high].geometry()
        y = first.y() + (second.y() - first.y()) * (self._pill.value - low)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        fill = QColor(self._palette.accent)
        fill.setAlphaF(0.15 if self._palette.is_dark else 0.11)
        painter.setBrush(fill)
        painter.drawRoundedRect(
            QRectF(first.x(), y, first.width(), first.height()), RADIUS.md, RADIUS.md
        )
