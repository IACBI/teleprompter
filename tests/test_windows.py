"""Layout, painting and motion, checked on the real windows.

These catch what a screenshot would show and a unit test normally would not: a
control squeezed out of shape, a message covering a button, half a mirror.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="the GUI layer needs PySide6")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFontInfo, QTransform
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from teleprompter import AUTHOR_DISPLAY
from teleprompter.core.settings import PROMPTER_THEMES, UI_THEMES
from teleprompter.core.transport import PlayState
from teleprompter.state import AppState, PlaybackController
from teleprompter.storage.store import AppData
from teleprompter.theme import DARK, LIGHT, build_stylesheet
from teleprompter.theme.contrast import AA_LARGE, contrast_ratio, distance
from teleprompter.theme.fonts import SIGNATURE_FONT_CANDIDATES, first_available_font
from teleprompter.theme.tokens import MIN_HIT_TARGET, THEMES
from teleprompter.ui import motion
from teleprompter.ui.main_window import MainWindow
from teleprompter.ui.motion import Tween
from teleprompter.ui.widgets.controls import LabeledSlider, SegmentedControl
from teleprompter.ui.widgets.pickers import PresetPicker, ThemePicker

pytestmark = pytest.mark.gui

SCRIPT = """[CHAPTER One]
The first line of the script goes here and it runs on for a while.
[CHAPTER Two]
And the second half continues after it, with a few more words to read.
"""


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    application.setStyle("Fusion")
    yield application


@pytest.fixture(autouse=True)
def restore_motion():
    yield
    motion.set_reduced(False)


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    """The whole application, laid out for real but never put on screen."""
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
    panel.prompter._rebuild_layout()
    qapp.processEvents()

    yield panel

    panel.shutdown()
    panel.deleteLater()


def finish(window: MainWindow) -> None:
    """Play the script to its end without waiting for the clock."""
    playback = window._playback
    playback.play()
    lines = [line for line, _title in window.prompter._layout.chapter_lines]
    height = playback.transport.metrics.line_height
    for line in [*lines, len(window.prompter._layout)]:
        playback.transport.scroll_y = line * height - 0.01
        playback.transport.elapsed_seconds += 5.0
        playback._tick()
        playback._tick()


def test_everything_fits_at_the_smallest_window_size(window, qapp):
    window._state.update_settings(target_duration=90)
    window.resize(window.minimumSize())
    qapp.processEvents()

    bar = window.transport
    assert bar.minimumSizeHint().width() <= bar.width()
    assert bar.speed.slider.width() >= LabeledSlider.MIN_TRACK
    for button in bar._icon_buttons.values():
        assert min(button.width(), button.height()) >= MIN_HIT_TARGET

    for index, page in enumerate(window.pages):
        window._stack.setCurrentIndex(index)
        qapp.processEvents()
        content = page._scroll.widget()
        assert content.minimumSizeHint().width() <= page._scroll.viewport().width(), page.TITLE


def test_a_toast_never_covers_the_transport_bar(window, qapp):
    window.toast("Something happened.\nAnd it takes two lines to say.", "info")
    qapp.processEvents()
    host = window.toasts
    area = QRect(host.mapTo(window, QPoint(0, 0)), host.size())
    bar = QRect(window.transport.mapTo(window, QPoint(0, 0)), window.transport.size())
    assert not area.intersects(bar)
    assert window.rect().contains(area)


def test_the_highlight_can_be_told_from_the_text_whatever_the_colours(window):
    for palette in THEMES.values():
        window.prompter.apply_palette(palette)
        for preset in PROMPTER_THEMES.values():
            window._state.update_settings(**preset)
            shown = window.prompter._colors["highlight"].name()
            assert distance(shown, preset["text_color"]) >= 120, (palette.name, preset)
            assert contrast_ratio(shown, preset["bg_color"]) >= AA_LARGE, (palette.name, preset)


def test_the_prompter_follows_a_theme_change(window):
    window.prompter.apply_palette(LIGHT)
    background = window._state.settings.bg_color
    assert window.prompter._colors["accent"].name() == LIGHT.accent_on(background)


def test_the_whole_prompter_is_mirrored_not_only_the_script(window, qapp):
    """The countdown, the focus band and the readout sit behind the same glass."""
    prompter = window.prompter
    prompter.resize(640, 400)
    window._state.update_settings(touch_controls=False, focus_ratio=0.3)
    window._playback.seek_fraction(0.4)
    prompter._glide.jump(0.0)

    def picture():
        return prompter.grab().toImage()

    plain = picture()
    window._state.update_settings(mirror_x=True, mirror_y=True)
    mirrored = picture().transformed(QTransform().scale(-1, -1))

    inset = 40  # window edges, grips and the drag handle stay put
    different = total = 0
    for y in range(inset, plain.height() - inset, 3):
        for x in range(inset, plain.width() - inset, 3):
            a, b = QColor(plain.pixel(x, y)), QColor(mirrored.pixel(x, y))
            total += 1
            different += abs(a.lightness() - b.lightness()) > 60
    assert different / total < 0.02


def test_the_theme_picker_offers_every_theme_and_reports_the_choice(qapp):
    picker = ThemePicker()
    keys = []
    picker.picked.connect(keys.append)
    for tile in picker.findChildren(QAbstractButton):
        assert tile.accessibleName()
        tile.click()
    assert sorted(keys) == sorted(UI_THEMES)


def test_the_preset_picker_offers_every_preset(qapp):
    picker = PresetPicker()
    keys = []
    picker.picked.connect(keys.append)
    for tile in picker.findChildren(QAbstractButton):
        tile.click()
    assert sorted(keys) == sorted(PROMPTER_THEMES)


def test_the_author_label_uses_a_font_that_contains_its_letters(window):
    """Without one Qt opens every installed font to look for the glyphs."""
    family = first_available_font(SIGNATURE_FONT_CANDIDATES, "")
    if not family:
        pytest.skip("none of the signature fonts is installed here")
    names = [
        found
        for found in window.settings_page.findChildren(QLabel)
        if found.text() == AUTHOR_DISPLAY
    ]
    assert len(names) == 1
    names[0].ensurePolished()
    assert QFontInfo(names[0].font()).family() == family


# ── Motion ────────────────────────────────────────────────────────────────────
def test_an_interrupted_animation_carries_on_from_where_it_was(qapp):
    seen: list[float] = []
    tween = Tween(qapp, seen.append, 200)
    tween.to(1.0)
    tween.setCurrentTime(80)
    halfway = tween.value
    assert 0.0 < halfway < 1.0
    tween.to(0.0)
    assert seen[-1] == pytest.approx(halfway, abs=0.05)
    tween.stop()


def test_reduced_motion_makes_every_animation_immediate(window):
    window._state.update_settings(reduce_motion=True)
    assert motion.duration(200) == 0
    tween = Tween(window, lambda _v: None, 200)
    tween.to(1.0)
    assert tween.value == 1.0
    assert tween.state() == Tween.State.Stopped
    window._playback.seek_fraction(0.5)
    assert window.prompter._glide.value == 0.0


def test_a_segment_slides_even_though_the_setting_echoes_back(qapp):
    control = SegmentedControl(["One", "Two", "Three"])
    control.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    control.resize(300, 36)
    control.show()
    qapp.processEvents()
    control.findChildren(QAbstractButton)[2].click()
    control.set_current_index(2, animate=False)
    assert control._pill.state() == Tween.State.Running


# ── Playback behind the interface ─────────────────────────────────────────────
def test_the_sensitivity_slider_reaches_the_microphone(window):
    window._state.update_settings(mic_threshold=0.08)
    assert window.audio._threshold == pytest.approx(0.08)


def test_leaving_full_screen_from_the_prompter_updates_the_setting(window):
    window._state.update_settings(prompter_fullscreen=True)
    window.prompter.fullscreenToggled.emit(False)
    assert window._state.settings.prompter_fullscreen is False


def test_readouts_follow_the_speed_while_paused(window):
    window._state.update_settings(speed=2.0)
    slow = window.transport.wpm._value.text()
    window._state.update_settings(speed=4.0)
    assert window._playback.state is PlayState.IDLE
    assert window.transport.wpm._value.text() != slow


def test_every_run_records_every_chapter(window):
    finish(window)
    finish(window)
    runs = window._state.data.rehearsals
    assert len(runs) == 2
    for run in runs:
        assert [title for title, _seconds in run.chapter_seconds] == ["One", "Two"]


def test_the_clock_does_not_lose_fractions_of_a_millisecond(window, monkeypatch):
    playback = window._playback
    now = 0

    class Clock:
        def nsecsElapsed(self) -> int:
            return now

        def start(self) -> None: ...

    playback._clock = Clock()
    playback.play()
    playback._timer.stop()
    for _ in range(60):
        now += 16_666_667
        playback._tick()
    assert playback.transport.elapsed_seconds == pytest.approx(1.0, abs=0.001)


def test_the_outline_follows_the_chapter_being_read(window):
    outline = window.script_page.outline._list
    height = window._playback.transport.metrics.line_height
    for row, (line, _title) in enumerate(window.prompter._layout.chapter_lines):
        window._playback.seek_pixels(line * height + 1 - window._playback.scroll_y)
        assert outline.currentRow() == row
