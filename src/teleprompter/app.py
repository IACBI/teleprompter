"""Application bootstrap.

Order matters here. High-DPI policy has to be set before the ``QApplication``
exists, logging has to be running before anything can fail, and the excepthooks
have to be installed before the first window is built — a packaged build has no
console to print a traceback to.
"""

from __future__ import annotations

import contextlib
import logging
import sys

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from . import APP_ID, APP_NAME, ORG_NAME, __version__
from .core.settings import Settings
from .resources import icons
from .services import logging_setup
from .state import AppState, PlaybackController
from .storage import paths, store
from .storage.store import LoadProblem
from .theme import build_stylesheet, ensure_glyphs, palette_for
from .theme.fonts import first_available_font
from .theme.tokens import MONO_FONT_CANDIDATES, MOTION, UI_FONT_CANDIDATES, Palette
from .ui.main_window import MainWindow
from .ui.motion import crossfade
from .ui.widgets.dialogs import tell

log = logging.getLogger(__name__)


def _configure_high_dpi() -> None:
    """Keep fractional display scaling exact.

    Qt 6 enables high-DPI scaling and high-DPI pixmaps on its own. What it still
    does by default is round the scale factor, so a 150% display renders at
    200% and everything looks oversized. Pass-through keeps the real factor.
    Must run before the QApplication exists.
    """
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


def _set_windows_app_id() -> None:
    """Give Windows a stable identity so the taskbar shows our own icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        log.debug("Could not set the Windows application id", exc_info=True)


def _system_prefers_dark() -> bool:
    hints = QGuiApplication.styleHints()
    scheme = getattr(hints, "colorScheme", None)
    if scheme is None:
        return True
    return scheme() != Qt.ColorScheme.Light


def resolve_palette(settings: Settings) -> Palette:
    return palette_for(settings.ui_theme, _system_prefers_dark())


def apply_theme(app: QApplication, settings: Settings, ui_font: str, mono_font: str) -> Palette:
    """Rebuild and install the global stylesheet for the current theme."""
    palette = resolve_palette(settings)
    glyphs = ensure_glyphs(palette)
    app.setStyleSheet(build_stylesheet(palette, ui_font, mono_font, glyphs))
    return palette


def _arrange_windows(panel: MainWindow) -> None:
    """Place the panel and the prompter side by side."""
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()

    panel_width = min(max(panel.minimumWidth(), 1000), int(area.width() * 0.46))
    panel_height = min(panel.height(), area.height() - 60)
    panel.resize(panel_width, panel_height)
    panel.move(area.x() + 24, area.y() + (area.height() - panel_height) // 2)

    prompter = panel.prompter
    gap = 16
    x = area.x() + 24 + panel_width + gap
    width = max(prompter.minimumWidth(), area.right() - x - 24)
    height = min(int(area.height() * 0.72), area.height() - 60)
    prompter.resize(width, height)
    prompter.move(x, area.y() + (area.height() - height) // 2)


def _report_load_problem(window: MainWindow, result: store.LoadResult) -> None:
    if result.problem is LoadProblem.RECOVERED_FROM_BACKUP:
        window.toast(
            "Your settings file was damaged, so the previous good copy was restored.",
            "warning",
        )
    elif result.problem is LoadProblem.UNREADABLE:
        window.toast(
            "Your saved settings and scripts could not be opened, so the app started "
            "empty. Close the program that is using the file and start again. If you "
            "keep working instead, the file is kept as state.json.damaged.",
            "error",
        )
        log.error("State load failed: %s", result.detail)
    elif result.problem is LoadProblem.CORRUPT:
        window.toast(
            "Your saved settings and scripts could not be read, so the app started "
            "empty. The damaged file was kept in the settings folder.",
            "error",
        )
        log.error("State load failed: %s", result.detail)
    elif result.detail == "migrated from 1.x":
        window.toast("Your scripts were carried over from the previous version.", "success")


def _claim_single_instance() -> QLockFile | None:
    """Take the lock that keeps a second copy from starting, or None if it is held.

    Each copy writes its whole state to the same file, so the one saving last
    would silently undo the other's work.
    """
    lock = QLockFile(str(paths.config_dir() / "running.lock"))
    # Only a dead process makes the lock stale, never its age.
    lock.setStaleLockTime(0)
    with contextlib.suppress(OSError):
        paths.ensure_dir(paths.config_dir())
    if not lock.tryLock(100) and lock.error() == QLockFile.LockError.LockFailedError:
        return None
    # Any other failure, such as a read-only folder, is no reason not to start.
    return lock


def main() -> int:
    """Entry point for the ``teleprompter`` command."""
    logging_setup.setup()
    logging_setup.install_excepthooks()
    log.info("Starting %s %s on %s", APP_NAME, __version__, sys.platform)

    _configure_high_dpi()
    _set_windows_app_id()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")

    lock = _claim_single_instance()
    if lock is None:
        log.info("Another copy is already running")
        tell(None, APP_NAME, "TelePrompter is already open.\n\nLook for it on the taskbar.")
        return 0

    result = store.load()
    state = AppState(result.data, saved=result.detail != "migrated from 1.x")
    playback = PlaybackController(state)

    ui_font = first_available_font(UI_FONT_CANDIDATES, app.font().family())
    mono_font = first_available_font(MONO_FONT_CANDIDATES, "monospace")

    icon = icons.app_icon()
    app.setWindowIcon(icon)

    window = MainWindow(state, playback)
    for target in (window, window.prompter, window.notes):
        target.setWindowIcon(icon)

    shown: Palette | None = None

    def refresh_theme(*_args) -> None:
        """Restyle everything, but only when the resolved palette really changed."""
        nonlocal shown
        wanted = resolve_palette(state.settings)
        if wanted is shown:
            return
        shown = wanted

        def restyle() -> None:
            apply_theme(app, state.settings, ui_font, mono_font)
            window.apply_palette(wanted, ui_font, mono_font)

        crossfade(window, restyle, MOTION.slow)

    refresh_theme()
    state.settingsChanged.connect(refresh_theme)
    hints = QGuiApplication.styleHints()
    if hasattr(hints, "colorSchemeChanged"):
        # "Match system" keeps following the desktop while the app is open.
        hints.colorSchemeChanged.connect(refresh_theme)

    _arrange_windows(window)
    window.show()
    window.restore_prompter()

    # The release build waits for this line to know that start-up succeeded. The
    # welcome below blocks until it is answered, so it has to come first.
    log.info("Ready")
    _report_load_problem(window, result)
    window.maybe_show_welcome()

    app.aboutToQuit.connect(window.shutdown)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
