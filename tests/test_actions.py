"""What happens to the user's work when they press things.

Opening, importing, saving and closing must never lose a script, and playback
must do the expected thing at the edges: an empty script, the first and last
chapter, a key held down, a microphone pulled out.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6", reason="the GUI layer needs PySide6")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog

from teleprompter import app as bootstrap
from teleprompter.core.transport import PlayState
from teleprompter.services import audio
from teleprompter.state import AppState, PlaybackController
from teleprompter.storage import store
from teleprompter.storage.store import AppData
from teleprompter.theme import DARK, build_stylesheet
from teleprompter.ui import main_window as main_window_module
from teleprompter.ui.main_window import MainWindow
from teleprompter.ui.pages import script_page as script_page_module
from teleprompter.ui.widgets.dialogs import Button

pytestmark = pytest.mark.gui

SCRIPT = "\n".join(
    ["Before any chapter. [[breathe]]", ""]
    + [f"[CHAPTER Part {n}]\n" + f"Words of part {n}.\n" * 12 for n in (1, 2, 3)]
)


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    application.setStyle("Fusion")
    yield application


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("teleprompter.storage.paths.config_dir", lambda: tmp_path / "config")
    data = AppData()
    data.last_text = SCRIPT
    data.settings = data.settings.evolve(
        onboarding_done=True, countdown_secs=0, speed_mode="instant"
    )
    state = AppState(data)
    panel = MainWindow(state, PlaybackController(state))
    qapp.setStyleSheet(build_stylesheet(DARK, "Arial", "Courier New"))
    panel.apply_palette(DARK, "Arial", "Courier New")
    for shown in (panel, panel.prompter):
        shown.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        shown.show()
    panel.prompter.refresh_layout()

    yield panel

    panel.shutdown()
    panel.deleteLater()


@pytest.fixture
def answers(monkeypatch):
    """Answer every question with ``answers.reply`` and remember what was asked."""

    class Answers:
        reply = Button.Cancel
        asked: list[str]

        def __call__(self, _parent, title, text, *_choices, **_options):
            self.asked.append(text)
            return self.reply

    fake = Answers()
    fake.asked = []
    monkeypatch.setattr(script_page_module, "ask", fake)
    monkeypatch.setattr(main_window_module, "ask", fake)
    return fake


@pytest.fixture
def toasts(window, monkeypatch):
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(
        window.toasts, "show_message", lambda text, kind="info": shown.append((kind, text))
    )
    return shown


def press(widget, key, *, held: bool = False) -> None:
    event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, "", held)
    QApplication.sendEvent(widget, event)


def go_to_line(window, line: int) -> None:
    window._playback.seek_to_line(line)


# ── Replacing the script ──────────────────────────────────────────────────────
def choose_file(monkeypatch, path) -> None:
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), ""))


def test_importing_asks_before_replacing_a_script(window, answers, monkeypatch, tmp_path):
    (tmp_path / "other.txt").write_text("Another script", encoding="utf-8")
    choose_file(monkeypatch, tmp_path / "other.txt")

    window.script_page._import_file()
    assert answers.asked
    assert window._state.script_text == SCRIPT

    answers.reply = Button.Open
    window.script_page._import_file()
    assert window._state.script_text == "Another script"


def test_an_import_can_be_undone(window, answers, monkeypatch, tmp_path):
    (tmp_path / "other.txt").write_text("Another script", encoding="utf-8")
    choose_file(monkeypatch, tmp_path / "other.txt")
    answers.reply = Button.Open
    window.script_page._import_file()

    window.script_page.editor.undo()
    assert window.script_page.editor.toPlainText() == SCRIPT


def test_another_script_starts_from_its_top(window, answers):
    window._state.save_slot("Other", "Something else.\n" * 60)
    go_to_line(window, 20)
    answers.reply = Button.Open
    window.script_page._open_slot()
    window.prompter.refresh_layout()
    assert window._playback.scroll_y == 0.0
    assert window._playback.state is PlayState.IDLE


def test_typing_does_not_move_the_line_being_read(window):
    go_to_line(window, 10)
    block = window.prompter.current_block_index()
    window._state.set_script_text(SCRIPT + "\nAnd one more line." * 50)
    window.prompter.refresh_layout()
    assert window.prompter.current_block_index() == block


# ── Saving ────────────────────────────────────────────────────────────────────
def name_it(monkeypatch, name: str) -> list[str]:
    suggested: list[str] = []

    def get_text(*_args, text="", **_kwargs):
        suggested.append(text)
        return name, True

    monkeypatch.setattr(QInputDialog, "getText", get_text)
    return suggested


def test_saving_never_replaces_another_script_unasked(window, answers, monkeypatch):
    window._state.save_slot("Annual speech", "precious")
    suggested = name_it(monkeypatch, "Annual speech")

    window.script_page._save_slot()
    assert suggested == ["Untitled script"]
    assert answers.asked
    assert window._state.slot_text("Annual speech") == "precious"


def test_saving_an_opened_script_again_needs_no_question(window, answers, monkeypatch):
    window._state.save_slot("Mine", SCRIPT)
    window.script_page._open_slot()
    window.script_page.editor.appendPlainText("One more line")
    suggested = name_it(monkeypatch, "Mine")

    window.script_page._save_slot()
    assert suggested == ["Mine"]
    assert not answers.asked
    assert window._state.slot_text("Mine").endswith("One more line")


def test_deleting_a_saved_script_selects_another(window, answers):
    window._state.save_slot("One", "1")
    window._state.save_slot("Two", "2")
    answers.reply = Button.Yes
    window.script_page._delete_slot()
    assert window._state.slot_names() == ["Two"]
    assert window.script_page._slots.currentText() == "Two"


def test_a_saved_script_is_on_disk_at_once(window, tmp_path):
    window._state.save_slot("Mine", "text")
    assert "Mine" in (tmp_path / "config" / "state.json").read_text(encoding="utf-8")


@pytest.fixture
def full_disk(monkeypatch):
    def refuse(_data, _path=None):
        raise OSError("No space left on device")

    monkeypatch.setattr(store, "save", refuse)


def test_a_failed_save_is_not_called_a_success(window, toasts, full_disk):
    window._save_now()
    assert [kind for kind, _text in toasts] == ["error"]


def test_closing_warns_when_the_work_cannot_be_saved(window, answers, full_disk):
    assert window.close() is False
    assert not window._shut_down
    answers.reply = Button.Discard
    assert window.close() is True
    assert "No space left" in answers.asked[0]


def test_nothing_is_written_while_nothing_changes(window, monkeypatch):
    window._save_quietly()
    monkeypatch.setattr(store, "save", lambda _data: pytest.fail("wrote anyway"))
    window._save_quietly()


# ── Playback ──────────────────────────────────────────────────────────────────
def test_an_empty_script_does_not_play(window, toasts):
    window.script_page.load_script("")
    window._playback.play()
    assert window._playback.state is PlayState.IDLE
    assert toasts


def test_deleting_the_script_stops_it(window):
    window._playback.play()
    window._state.set_script_text("")
    window.prompter.refresh_layout()
    assert window._playback.state is PlayState.IDLE
    assert not window._playback._timer.isActive()


def finish_from(window, line: int) -> None:
    playback = window._playback
    go_to_line(window, line)
    playback.play()
    playback._timer.stop()
    playback.transport.elapsed_seconds += 30.0
    playback.transport.scroll_y = playback.transport.metrics.total_px - 0.01
    playback._tick()
    assert playback.state is PlayState.FINISHED


def test_only_whole_read_throughs_are_recorded(window):
    finish_from(window, 30)
    assert not window._state.data.rehearsals
    finish_from(window, 0)
    assert len(window._state.data.rehearsals) == 1


def test_a_run_that_jumped_ahead_is_not_recorded(window):
    playback = window._playback
    playback.play()
    playback._timer.stop()
    playback.seek_fraction(0.8)
    playback.transport.elapsed_seconds += 30.0
    playback.transport.scroll_y = playback.transport.metrics.total_px - 0.01
    playback._tick()
    assert playback.state is PlayState.FINISHED
    assert not window._state.data.rehearsals


def test_chapter_buttons_never_go_the_wrong_way(window):
    playback, prompter = window._playback, window.prompter
    starts = [prompter._layout.block_to_line[c.block_index] for c in window._state.script.chapters]
    height = playback.transport.metrics.line_height

    def line() -> int:
        return round(playback.scroll_y / height)

    window._jump_chapter(-1)
    assert line() == 0
    for start in starts:
        window._jump_chapter(1)
        assert line() == start
    go_to_line(window, starts[-1] + 5)
    window._jump_chapter(1)
    assert line() == starts[-1] + 5

    playback.seek_fraction(1.0)
    window._jump_chapter(-1)
    assert line() == starts[-1]


def test_holding_a_key_counts_as_one_press(window):
    window.prompter.setFocus()
    press(window.prompter, Qt.Key.Key_Space)
    press(window.prompter, Qt.Key.Key_Space, held=True)
    assert window._playback.is_playing
    window._playback.pause()

    go_to_line(window, 10)
    window.prompter.toggle_fullscreen()
    press(window.prompter, Qt.Key.Key_Escape)
    press(window.prompter, Qt.Key.Key_Escape, held=True)
    assert not window.prompter.isFullScreen()
    assert window._playback.scroll_y > 0


def test_the_buttons_on_the_prompter_leave_the_keyboard_alone(window):
    for button in window.prompter._touch_buttons.values():
        assert button.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_global_shortcuts_are_ignored_inside_the_application(window, monkeypatch):
    monkeypatch.setattr(window.hotkeys, "_active", True)
    states = iter((Qt.ApplicationState.ApplicationActive, Qt.ApplicationState.ApplicationInactive))
    monkeypatch.setattr(
        main_window_module,
        "QGuiApplication",
        SimpleNamespace(applicationState=lambda: next(states)),
    )
    window._on_hotkey("toggle")
    assert not window._playback.is_playing
    window._on_hotkey("toggle")
    assert window._playback.is_playing


def test_a_note_covers_its_whole_paragraph(window):
    window._state.set_script_text("word " * 200 + "[[slowly]]\nNext line")
    window.prompter.refresh_layout()
    first, count = window.prompter._layout.block_span(0)
    assert count > 2
    assert window.notes._current.text() == "slowly"
    go_to_line(window, first + count - 1)
    assert window.notes._current.text() == "slowly"
    go_to_line(window, first + count)
    assert window.notes._current.text() != "slowly"


# ── Windows ───────────────────────────────────────────────────────────────────
def test_leaving_full_screen_returns_to_the_old_size(window):
    window.prompter.resize(700, 420)
    window.prompter.move_to_screen(window.prompter.screen(), True)
    assert window.prompter.isFullScreen()
    window.prompter.toggle_fullscreen()
    assert (window.prompter.width(), window.prompter.height()) == (700, 420)


def test_full_screen_is_restored_without_a_chosen_screen(window):
    window._state.update_settings(prompter_fullscreen=True)
    bootstrap._arrange_windows(window)
    window.restore_prompter()
    assert window.prompter.isFullScreen()


def test_resetting_the_settings_leaves_full_screen(window):
    window.prompter.toggle_fullscreen()
    window._reset_settings()
    assert not window.prompter.isFullScreen()
    assert not window._state.settings.prompter_fullscreen


def test_resizing_does_not_wrap_the_script_on_every_step(window, monkeypatch):
    wraps: list[int] = []
    build = window.prompter._rebuild_layout.__globals__["build_layout"]
    monkeypatch.setitem(
        window.prompter._rebuild_layout.__globals__,
        "build_layout",
        lambda *args: wraps.append(1) or build(*args),
    )
    for step in range(5):
        window.prompter.resize(800 + step * 20, 500)
        window.prompter.grab()
    assert not wraps
    window.prompter.refresh_layout()
    assert len(wraps) == 1


def test_a_second_copy_does_not_start(tmp_path, monkeypatch):
    monkeypatch.setattr("teleprompter.storage.paths.config_dir", lambda: tmp_path)
    first = bootstrap._claim_single_instance()
    assert first is not None and first.isLocked()
    assert bootstrap._claim_single_instance() is None
    first.unlock()
    assert bootstrap._claim_single_instance() is not None


# ── Text shown and typed ──────────────────────────────────────────────────────
def test_a_chapter_title_is_never_rendered_as_markup(window):
    window._state.set_script_text('[CHAPTER <img src="file://server/share/x.png">]\nHello')
    tip = window.script_page.outline._list.item(0).toolTip()
    assert "<img" not in tip and "&lt;img" in tip


def test_ctrl_and_the_arrows_still_move_by_word_in_the_editor(window, qapp):
    editor = window.script_page.editor
    window.activateWindow()
    editor.setFocus()
    qapp.processEvents()
    cursor = editor.textCursor()
    cursor.setPosition(0)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier)
    assert editor.textCursor().position() == len("Before ")
    assert window._playback.scroll_y == 0.0


def test_shift_enter_starts_a_real_line(window):
    editor = window.script_page.editor
    before = editor.blockCount()
    QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert editor.blockCount() == before + 1


def test_the_target_shows_what_is_used(window):
    page = window.timing_page
    page.target.setText("3:00:00")
    page._on_target()
    assert page.target.text() == "2:00:00"


# ── Microphone ────────────────────────────────────────────────────────────────
class FakeStream:
    def __init__(self, *, starts: bool = True, **_options) -> None:
        self.starts, self.closed = starts, False
        FakeStream.last = self

    def start(self) -> None:
        if not self.starts:
            raise OSError("device busy")

    def stop(self) -> None:
        raise OSError("already gone")

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def microphone(qapp, monkeypatch):
    monkeypatch.setattr(audio, "AUDIO_AVAILABLE", True)
    monitor = audio.AudioMonitor()
    monitor.problems = []
    monitor.failed.connect(monitor.problems.append)
    return monitor


def test_an_unplugged_microphone_is_noticed(microphone, monkeypatch):
    monkeypatch.setattr(audio, "_sd", type("sd", (), {"InputStream": FakeStream}))
    assert microphone.start()
    microphone._level = 1.0
    for _ in range(audio.STALLED_AFTER_MS // audio.POLL_INTERVAL_MS + 2):
        if microphone.running:
            microphone._emit_state()
    assert not microphone.running
    assert len(microphone.problems) == 1
    assert FakeStream.last.closed


def test_a_microphone_that_will_not_start_is_released(microphone, monkeypatch):
    stream = type("sd", (), {"InputStream": lambda **k: FakeStream(starts=False, **k)})
    monkeypatch.setattr(audio, "_sd", stream)
    assert not microphone.start()
    assert FakeStream.last.closed
    assert microphone.problems
