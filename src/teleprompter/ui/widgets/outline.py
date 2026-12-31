"""Chapter outline.

Long scripts are unreadable as one wall of text. ``[CHAPTER Title]`` markers
turn into this list, which doubles as navigation: clicking a chapter jumps the
prompter there, and the chapter currently being read stays highlighted.
"""

from __future__ import annotations

from bisect import bisect_right

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ...core.script import Script
from ...theme.tokens import SPACE, Palette
from .basic import label, plain_tooltip

EMPTY_HINT = "Put [CHAPTER Title] on its own line and it appears here as a place to jump to."


class ChapterOutline(QWidget):
    """Lists a script's chapters and emits the block index to jump to."""

    chapterActivated = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._blocks: list[int] = []
        self._titles: list[str] | None = None
        self._palette: Palette | None = None

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SPACE.sm)

        column.addWidget(label("Chapters", "section"))

        self._list = QListWidget()
        self._list.setAccessibleName("Chapter outline")
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.itemActivated.connect(self._activate)
        self._list.itemClicked.connect(self._activate)
        column.addWidget(self._list, 1)

        self._empty = label(EMPTY_HINT, "caption", wrap=True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self._empty, 1)

        self.set_script(None)

    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette

    def set_script(self, script: Script | None) -> None:
        chapters = script.chapters if script else ()
        self._blocks = [chapter.block_index for chapter in chapters]
        titles = [chapter.title for chapter in chapters]
        if titles == self._titles:
            return
        self._titles = titles

        self._list.clear()
        for index, chapter in enumerate(chapters, start=1):
            item = QListWidgetItem(f"{index}.  {chapter.title}")
            item.setToolTip(plain_tooltip(f"Jump to “{chapter.title}”"))
            self._list.addItem(item)

        has_chapters = bool(chapters)
        self._list.setVisible(has_chapters)
        self._empty.setVisible(not has_chapters)

    def highlight_block(self, block_index: int) -> None:
        """Select the chapter that contains ``block_index``, if it is in one."""
        current = bisect_right(self._blocks, block_index) - 1
        if self._list.currentRow() != current:
            self._list.setCurrentRow(current)

    def _activate(self, item: QListWidgetItem) -> None:
        row = self._list.row(item)
        if 0 <= row < len(self._blocks):
            self.chapterActivated.emit(self._blocks[row])
