"""The script page: editor, saved slots, file import and the chapter outline."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...core.settings import Settings
from ...storage import importers
from ...theme.tokens import SPACE, Palette
from ..widgets.basic import IconButton, busy, label
from ..widgets.dialogs import Button, ask, tell
from ..widgets.editor import ScriptEditor
from ..widgets.outline import ChapterOutline
from .base import Page

#: Wait this long after the last keystroke before re-wrapping the prompter.
TYPING_DEBOUNCE_MS = 220


class ScriptPage(Page):
    """Where the script is written, loaded and organised."""

    TITLE = "Script"
    ICON = "script"

    chapterRequested = Signal(int)
    exportRequested = Signal()

    def __init__(self, state, playback, parent: QWidget | None = None) -> None:
        super().__init__(state, playback, parent)

        # The editor wants the whole page, so this one skips the scroll area
        # padding used by the settings pages.
        self.content.setContentsMargins(SPACE.xl, SPACE.lg, SPACE.xl, SPACE.lg)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(TYPING_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._flush_text)

        #: The saved script being edited; empty for one that has no name yet.
        self._current_slot = ""

        self.content.addLayout(self._build_toolbar())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self.editor = ScriptEditor()
        self.editor.textChanged.connect(self._debounce.start)
        splitter.addWidget(self.editor)

        self.outline = ChapterOutline()
        self.outline.chapterActivated.connect(self.chapterRequested)
        outline_holder = QWidget()
        outline_layout = QVBoxLayout(outline_holder)
        outline_layout.setContentsMargins(SPACE.md, 0, 0, 0)
        outline_layout.addWidget(self.outline)
        outline_holder.setMinimumWidth(180)
        splitter.addWidget(outline_holder)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([560, 200])
        self.content.addWidget(splitter, 1)

        self._restore_text()
        state.scriptChanged.connect(lambda script: self.outline.set_script(script))
        state.slotsChanged.connect(self._refresh_slots)

    # ── Toolbar ───────────────────────────────────────────────────────────────
    def _build_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE.sm)

        row.addWidget(label("Saved script", "muted"))

        self._slots = QComboBox()
        self._slots.setMinimumWidth(180)
        self._slots.setAccessibleName("Saved scripts")
        self._slots.setToolTip("Pick a saved script, then press Open")
        row.addWidget(self._slots, 1)

        self._buttons: dict[str, IconButton] = {}
        actions = (
            ("open", "folder", "Open the selected saved script", self._open_slot),
            ("save", "save", "Save the current script under a name", self._save_slot),
            ("delete", "trash", "Delete the selected saved script", self._delete_slot),
        )
        for key, icon_name, tooltip, handler in actions:
            button = IconButton(icon_name, tooltip)
            button.clicked.connect(handler)
            row.addWidget(button)
            self._buttons[key] = button

        row.addSpacing(SPACE.md)

        for key, icon_name, tooltip, handler in (
            ("undo", "undo", "Undo  (Ctrl+Z)", lambda: self.editor.undo()),
            ("redo", "redo", "Redo  (Ctrl+Y)", lambda: self.editor.redo()),
        ):
            button = IconButton(icon_name, tooltip)
            button.clicked.connect(handler)
            row.addWidget(button)
            self._buttons[key] = button

        row.addSpacing(SPACE.md)

        for key, icon_name, tooltip, handler in (
            ("import", "download", "Import a .txt or .pdf file", self._import_file),
            ("export", "upload", "Export the script as a PDF", self.exportRequested.emit),
        ):
            button = IconButton(icon_name, tooltip)
            button.clicked.connect(handler)
            row.addWidget(button)
            self._buttons[key] = button

        self._refresh_slots()
        return row

    # ── Theming ───────────────────────────────────────────────────────────────
    def on_palette(self, palette: Palette, ui_font: str, mono_font: str) -> None:
        self.editor.apply_palette(palette, mono_font)
        self.outline.apply_palette(palette)
        for button in self._buttons.values():
            button.apply_palette(palette)

    # ── Text flow ─────────────────────────────────────────────────────────────
    def _restore_text(self) -> None:
        text = self.state.script_text
        if not text:
            self.outline.set_script(self.state.script)
            return
        with self.guard():
            self.editor.blockSignals(True)
            self.editor.setPlainText(text)
            self.editor.blockSignals(False)
        self.outline.set_script(self.state.script)

    def _flush_text(self) -> None:
        self.state.set_script_text(self.editor.toPlainText())

    def flush_now(self) -> None:
        """Force a sync — used before saving or exporting."""
        self._debounce.stop()
        self._flush_text()

    def load_script(self, text: str) -> None:
        """Put a different script in the editor and start it from the top."""
        self.playback.reset()
        self.editor.replace_text(text)
        self.flush_now()

    def _may_replace(self, incoming: str, action: str) -> bool:
        """Ask before text that is not empty and not the same gets replaced."""
        current = self.editor.toPlainText()
        if not current.strip() or current == incoming:
            return True
        text = f"{action} will replace what is in the editor."
        return ask(self, "Replace the current script?", text, Button.Open) == Button.Open

    def mark_reading_line(self, source_line: int) -> None:
        self.editor.mark_line(source_line)

    # ── Slots ─────────────────────────────────────────────────────────────────
    def _refresh_slots(self) -> None:
        current = self._slots.currentText()
        self._slots.blockSignals(True)
        self._slots.clear()
        self._slots.addItems(self.state.slot_names())
        if self._slots.count():
            # Set explicitly: with a placeholder, Qt would leave nothing selected.
            self._slots.setCurrentIndex(max(0, self._slots.findText(current)))
        self._slots.blockSignals(False)

        has_slots = self._slots.count() > 0
        self._buttons["open"].setEnabled(has_slots)
        self._buttons["delete"].setEnabled(has_slots)
        self._slots.setEnabled(has_slots)
        if not has_slots:
            self._slots.setPlaceholderText("No saved scripts yet")

    def _save_slot(self) -> None:
        self.flush_now()
        text = self.editor.toPlainText()
        name, accepted = QInputDialog.getText(
            self, "Save script", "Name this script:", text=self._current_slot or "Untitled script"
        )
        name = name.strip()
        if not accepted or not name:
            return
        existing = self.state.slot_text(name)
        if name != self._current_slot and existing is not None and existing != text:
            question = f"“{name}” already holds a different script. Saving will replace it."
            if ask(self, "Replace the saved script?", question, Button.Save) != Button.Save:
                return
        if self.state.save_slot(name, text):
            self._current_slot = name
            self._refresh_slots()
            index = self._slots.findText(name)
            if index >= 0:
                self._slots.setCurrentIndex(index)
            self.notify.emit(f"Saved as “{name}”.", "success")
        else:
            self.notify.emit(
                "That script could not be saved. It is too long, or there are too many saved scripts.",
                "error",
            )

    def _open_slot(self) -> None:
        name = self._slots.currentText()
        text = self.state.slot_text(name)
        if text is None:
            return
        if not self._may_replace(text, f"Opening “{name}”"):
            return
        self.load_script(text)
        self._current_slot = name
        self.notify.emit(f"Opened “{name}”.", "info")

    def _delete_slot(self) -> None:
        name = self._slots.currentText()
        if not name:
            return
        text = f"“{name}” will be removed. This cannot be undone."
        if ask(self, "Delete saved script?", text, Button.Yes) != Button.Yes:
            return
        if self.state.delete_slot(name):
            if name == self._current_slot:
                self._current_slot = ""
            self._refresh_slots()
            self.notify.emit(f"Deleted “{name}”.", "info")

    # ── Import ────────────────────────────────────────────────────────────────
    def _import_file(self) -> None:
        if importers.pdf_available():
            filters = (
                "Scripts (*.txt *.md *.pdf);;Text files (*.txt *.md);;"
                "PDF files (*.pdf);;All files (*)"
            )
        else:
            filters = "Text files (*.txt *.md);;All files (*)"

        path, _ = QFileDialog.getOpenFileName(self, "Import a script", "", filters)
        if not path:
            return

        with busy():
            result = importers.read_script_file(path)
        if not result.ok:
            tell(self, "This file could not be imported", result.error or "")
            return
        if not self._may_replace(result.text, "Importing this file"):
            return

        self.load_script(result.text)
        self._current_slot = ""
        self.state.remember_file(path)
        if result.warning:
            self.notify.emit(result.warning, "warning")
        else:
            self.notify.emit("Script imported.", "success")

    def sync(self, settings: Settings) -> None:
        return
