"""The prompter display.

A frameless, translucent, always-on-top window that draws the script itself
rather than hosting a text widget. That is what makes the reading experience
controllable: the focus band, the distance fade, the per-word sweep and the
mirror transform are all one paint pass over the handful of lines that are
actually visible.

Cost per frame is proportional to the number of visible lines, never to the
length of the script. Wrapping happens only when the text, width or font
changes, and even then it is coalesced so dragging a slider stays smooth.
"""

from __future__ import annotations

import logging
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from unicodedata import bidirectional

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QScreen,
)
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizeGrip, QWidget

from ..core import timing
from ..core.layout import (
    EMPTY_LAYOUT,
    Layout,
    WrappedLines,
    build_layout,
    carry_position,
    chapter_at,
    line_origin_x,
)
from ..core.script import EMPTY_SCRIPT, BlockKind, Script
from ..core.transport import PlayState
from ..resources import icons
from ..state import AppState, PlaybackController
from ..theme.contrast import AA_TEXT, distance, ensure_contrast
from ..theme.tokens import DARK, MIN_TOUCH_TARGET, MOTION, SPACE, TYPE, Palette
from .line_cache import LineCache
from .motion import Tween, is_reduced

log = logging.getLogger(__name__)

#: Corner radius of the overlay itself.
WINDOW_RADIUS = 18
#: Height of the strip at the top that acts as the window's drag handle.
DRAG_STRIP = 44
#: Re-wrapping is deferred by this long so a slider drag or a window resize
#: coalesces into a single layout pass.
RELAYOUT_DELAY_MS = 45

#: Background opacity from which text needs no shadow to stand out.
SOLID_ENOUGH = 0.85
#: Highlight and text closer than this look like one colour while reading.
MIN_HIGHLIGHT_DISTANCE = 120.0

#: The touch buttons sit on their own dark plate whatever the interface theme
#: is, so their icons cannot take the theme's text colour.
TOUCH_PLATE = "rgba(18, 19, 23, 0.80)"
TOUCH_ICON = "#e6e7ea"

#: Settings that change how text is laid out. Anything else — colours, opacity,
#: mirroring — only needs a repaint.
_LAYOUT_SETTINGS = ("font_family", "font_size", "line_spacing", "margin_ratio")


#: Holding one of these down must not repeat it: Escape would leave full screen
#: and then rewind the script.
_ONCE_PER_PRESS = (
    Qt.Key.Key_Space,
    Qt.Key.Key_Return,
    Qt.Key.Key_Enter,
    Qt.Key.Key_R,
    Qt.Key.Key_Escape,
    Qt.Key.Key_F11,
)


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


#: Normalised distance → opacity, smoothstepped so lines melt away instead of
#: stepping. Index 0 is the focus line, 255 is the edge of the fade span.
_FADE_LUT: tuple[float, ...] = tuple(1.0 - _smoothstep(i / 255.0) for i in range(256))


@dataclass
class _FontCache:
    font: QFont
    metrics: QFontMetricsF
    line_height: int
    ascent: float
    space_width: float
    key: tuple


class PrompterWindow(QWidget):
    """The audience-facing (or mirror-glass-facing) display."""

    closed = Signal()
    #: The user entered or left full screen from this window or with a shortcut.
    fullscreenToggled = Signal(bool)
    layoutChanged = Signal()

    def __init__(
        self, state: AppState, playback: PlaybackController, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._state = state
        self._playback = playback
        self._palette: Palette | None = None

        self.setWindowTitle("TelePrompter — Display")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        # macOS hides tool windows as soon as another application is in front.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(480, 320)
        self.resize(960, 600)
        self.setAccessibleName("Prompter display")

        # ── Caches ────────────────────────────────────────────────────────────
        self._font_cache: _FontCache | None = None
        self._layout: Layout = EMPTY_LAYOUT
        self._layout_key: tuple = ()
        self._laid_out: Script = EMPTY_SCRIPT
        self._wrapped: dict[str, WrappedLines] = {}
        self._wrapped_for: tuple = ()
        self._lines = LineCache()
        self._colors: dict[str, QColor] = {}
        self._chrome_cache: QPixmap | None = None
        self._chrome_key: tuple = ()
        self._last_focus_line = -1
        self._watching_screen = False
        self._notes_target = None
        self._applied_settings = None

        # ── Interaction ───────────────────────────────────────────────────────
        self._drag_origin: QPoint | None = None
        self._hover_drag_strip = False

        # ── Animation ─────────────────────────────────────────────────────────
        # One second per number: the ring drains steadily while the digit
        # settles in, so nothing flashes and nothing stands still.
        self._countdown = Tween(
            self, lambda _v: self.update(), 1000, QEasingCurve.Type.Linear, value=1.0
        )
        # After a seek the script is drawn this many pixels away from where it
        # really is, and the distance eases to zero.
        self._glide = Tween(self, lambda _v: self.update(), MOTION.slow)

        # ── Deferred relayout ─────────────────────────────────────────────────
        self._relayout = QTimer(self)
        self._relayout.setSingleShot(True)
        self._relayout.setInterval(RELAYOUT_DELAY_MS)
        self._relayout.timeout.connect(self._rebuild_layout)

        self._build_touch_bar()

        self._grip = QSizeGrip(self)
        self._grip.setFixedSize(20, 20)
        self._grip.setToolTip("Drag to resize the prompter")
        self._grip.setStyleSheet("background: transparent;")

        # ── Wiring ────────────────────────────────────────────────────────────
        state.settingsChanged.connect(self._on_settings_changed)
        state.scriptChanged.connect(self._on_script_changed)
        playback.repaintRequested.connect(self.update)
        playback.stateChanged.connect(self._on_play_state)
        playback.countdownChanged.connect(self._on_countdown)
        playback.positionChanged.connect(self._on_position_changed)
        playback.jumped.connect(self._on_jumped)

        self._apply_settings(state.settings)

    # ══ Theme ═════════════════════════════════════════════════════════════════
    def apply_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._rebuild_colors(self._state.settings)
        for button in self._touch_buttons.values():
            self._style_touch_button(button)
        self._sync_touch_icons()
        self.update()

    def attach_notes(self, notes_window) -> None:
        """The notes window is fed from here, since this is where lines are resolved."""
        self._notes_target = notes_window
        self._push_notes()

    # ══ Settings ══════════════════════════════════════════════════════════════
    def _on_settings_changed(self, settings) -> None:
        previous, self._applied_settings = self._applied_settings, settings
        needs_relayout = previous is None or any(
            getattr(previous, name) != getattr(settings, name) for name in _LAYOUT_SETTINGS
        )
        self._apply_settings(settings, relayout=needs_relayout)

    def _apply_settings(self, settings, *, relayout: bool = True) -> None:
        self._applied_settings = settings
        self._rebuild_colors(settings)
        self._touch_bar.setVisible(settings.touch_controls)
        if settings.touch_controls:
            self._position_touch_bar()
        if relayout:
            self._schedule_layout()
        self.update()

    def _rebuild_colors(self, settings) -> None:
        background = QColor(settings.bg_color)
        background.setAlphaF(settings.bg_opacity)
        text = QColor(settings.text_color)

        # The interface accent is chosen for the panel. On the glass it has to
        # read on whatever background the user picked, which may be the opposite.
        palette = self._palette or DARK
        accent = palette.accent_on(settings.bg_color)
        highlight = accent
        if distance(highlight, settings.text_color) < MIN_HIGHLIGHT_DISTANCE:
            plain = "#ffffff" if _is_dark(QColor(settings.bg_color)) else "#000000"
            highlight = (
                plain
                if distance(plain, settings.text_color) >= MIN_HIGHLIGHT_DISTANCE
                else ensure_contrast(palette.info, settings.bg_color, AA_TEXT)
            )

        # The hairline edge has to read against whatever is behind the window,
        # so it follows the panel colour rather than a fixed white.
        chrome = QColor(255, 255, 255, 28) if _is_dark(background) else QColor(0, 0, 0, 34)

        self._colors = {
            "bg": background,
            "text": text,
            "highlight": QColor(highlight),
            "accent": QColor(accent),
            "chrome": chrome,
            # Light text over an unknown desktop needs a dark shadow; dark text
            # needs a light halo. Both keep the script readable at low opacity.
            "readability": QColor(0, 0, 0) if not _is_dark(text) else QColor(255, 255, 255),
        }

    # ══ Font and layout ═══════════════════════════════════════════════════════
    # Until the timer fires, the previous layout is still drawn, in the font it
    # was made for. Wrapping a long script on every step of a slider or a resize
    # would freeze both windows.
    def _schedule_layout(self) -> None:
        if not self._relayout.isActive():
            self._relayout.start()

    def _ensure_font(self) -> _FontCache:
        """The font of the layout on screen."""
        return self._font_cache or self._load_font()

    def _load_font(self) -> _FontCache:
        settings = self._state.settings
        key = (settings.font_family, settings.font_size, settings.line_spacing)
        cache = self._font_cache
        if cache is not None and cache.key == key:
            return cache

        font = QFont(settings.font_family)
        font.setPointSizeF(float(settings.font_size))
        font.setWeight(QFont.Weight.DemiBold)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)

        metrics = QFontMetricsF(font)
        cache = _FontCache(
            font=font,
            metrics=metrics,
            line_height=max(1, round(metrics.lineSpacing() * settings.line_spacing)),
            ascent=metrics.ascent(),
            space_width=metrics.horizontalAdvance(" "),
            key=key,
        )
        self._font_cache = cache
        self._lines.clear()
        return cache

    def _margin(self) -> int:
        return max(SPACE.lg, int(self.width() * self._state.settings.margin_ratio))

    def refresh_layout(self) -> None:
        """Bring the layout up to date now instead of in a moment."""
        self._rebuild_layout()

    def _rebuild_layout(self) -> None:
        previous_height = self._ensure_font().line_height
        font = self._load_font()
        script = self._state.script
        margin = self._margin()
        max_width = max(1, self.width() - 2 * margin)
        key = (id(script), script.raw, max_width, font.key)

        if key == self._layout_key:
            return

        if self._wrapped_for != (max_width, font.key):
            self._wrapped_for = (max_width, font.key)
            self._wrapped = {}
        previous = self._layout
        self._layout = build_layout(
            script,
            max_width,
            lambda text: round(font.metrics.horizontalAdvance(text)),
            round(font.space_width),
            self._wrapped,
        )
        place = carry_position(
            self._playback.scroll_y / previous_height,
            previous,
            self._layout,
            self._laid_out,
            script,
        )
        self._laid_out = script
        self._layout_key = key
        self._lines.clear()

        self._playback.set_metrics(
            float(len(self._layout) * font.line_height),
            font.line_height,
            self._layout.pause_lines,
            self._layout.chapter_lines,
            place * font.line_height,
        )
        self._push_notes()
        self.layoutChanged.emit()
        self.update()

    def _ensure_layout(self) -> None:
        if not self._layout_key:
            self._rebuild_layout()

    def _on_script_changed(self, _script) -> None:
        self._schedule_layout()

    def _push_notes(self) -> None:
        if self._notes_target is not None:
            self._notes_target.set_notes(self._layout.notes_by_line, self._layout.lines)
            self._last_focus_line = self._playback.transport.focus_line
            self._notes_target.set_current_line(self._last_focus_line)

    # ══ Playback reactions ════════════════════════════════════════════════════
    def _on_play_state(self, state: PlayState) -> None:
        self._sync_touch_icons()
        self.update()

    def _on_countdown(self, value) -> None:
        if value is None:
            self._countdown.jump(1.0)
        elif is_reduced():
            self.update()
        else:
            self._countdown.to(1.0, start=0.0)

    def _on_jumped(self, delta: float) -> None:
        if not self.isVisible() or is_reduced():
            self._glide.jump(0.0)
            return
        # A long jump glides over the last stretch only; scrolling a whole script
        # past in a third of a second would be an unreadable blur.
        reach = self.height() * 0.5
        offset = max(-reach, min(reach, self._glide.value - delta))
        self._glide.to(0.0, start=offset)

    # ══ Painting ══════════════════════════════════════════════════════════════
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        width, height = self.width(), self.height()
        body = QRectF(0.5, 0.5, width - 1, height - 1)

        self._paint_chrome(painter, body)

        # Everything meant to be read goes through the mirror, so that it comes
        # back the right way round off the glass. The window's own handles do
        # not: they are used directly, not through a reflection.
        painter.save()
        self._apply_mirror(painter)
        countdown = self._playback.countdown_value
        self._ensure_layout()
        if countdown is not None:
            self._paint_countdown(painter, countdown)
        elif self._state.script.is_empty:
            self._paint_empty_state(painter)
        else:
            self._paint_script(painter)
            self._paint_hud(painter)
        painter.restore()

        self._paint_edge_grips(painter)

    def _apply_mirror(self, painter: QPainter) -> None:
        settings = self._state.settings
        if settings.mirror_x:
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)
        if settings.mirror_y:
            painter.translate(0, self.height())
            painter.scale(1, -1)

    def _paint_chrome(self, painter: QPainter, body: QRectF) -> None:
        """Rounded translucent panel with a soft outer halo.

        The panel never changes between frames, so it is rendered once into a
        pixmap and blitted afterwards — four antialiased rounded-rect passes per
        frame is a lot to spend on something static.
        """
        key = (
            self.width(),
            self.height(),
            self.devicePixelRatioF(),
            self._colors["bg"].rgba(),
            self._colors["chrome"].rgba(),
        )
        if key != self._chrome_key or self._chrome_cache is None:
            self._chrome_cache = self._render_chrome(body)
            self._chrome_key = key
        painter.drawPixmap(0, 0, self._chrome_cache)

    def _render_chrome(self, body: QRectF) -> QPixmap:
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(int(self.width() * ratio), int(self.height() * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        path = QPainterPath()
        path.addRoundedRect(body, WINDOW_RADIUS, WINDOW_RADIUS)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._colors["bg"])
        painter.drawPath(path)

        # Three decreasing strokes read as a soft edge without a blur pass.
        base = self._colors["chrome"]
        for index, inset in enumerate((0.0, 1.5, 3.0)):
            colour = QColor(base)
            colour.setAlpha(max(0, base.alpha() - index * 9))
            painter.setPen(QPen(colour, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                body.adjusted(inset, inset, -inset, -inset),
                WINDOW_RADIUS - inset,
                WINDOW_RADIUS - inset,
            )
        painter.end()
        return pixmap

    def _paint_script(self, painter: QPainter) -> None:
        settings = self._state.settings
        font = self._ensure_font()
        lines = self._layout.lines
        line_height = font.line_height
        width, height = self.width(), self.height()
        focus_y = int(height * settings.focus_ratio)
        margin = self._margin()

        self._paint_focus_band(painter, focus_y, line_height, width)

        scroll_y = self._playback.scroll_y + self._glide.value
        start_y = focus_y - scroll_y
        fade_span = max(line_height * 2.2, height * 0.4)

        first = max(0, int((-start_y) // line_height) - 1)
        last = min(len(lines), first + int(height // line_height) + 3)

        focus_index = int(scroll_y // line_height)
        focus_fraction = (scroll_y / line_height) - focus_index

        flip_x, flip_y = settings.mirror_x, settings.mirror_y
        shadow = settings.bg_opacity < SOLID_ENOUGH
        colours = tuple(self._colors[n].rgba() for n in ("text", "accent", "highlight"))
        self._lines.prepare(
            (font.key, colours, shadow, self._layout_key),
            self.devicePixelRatioF(),
            height * self.devicePixelRatioF(),
            flip_x,
            flip_y,
        )
        self._lines.keep(first, last)

        for index in range(first, last):
            line = lines[index]
            if line.kind is BlockKind.BLANK:
                continue
            top = start_y + index * line_height
            # Measured between the middle of the line and the eye line, so a line
            # fades out above exactly as it faded in below.
            away = abs(top + line_height / 2 - focus_y) - line_height / 2
            opacity = _FADE_LUT[min(255, max(0, int(255 * away / fade_span)))]
            if opacity <= 0.02:
                continue

            if line.kind is BlockKind.PAUSE:
                self._paint_pause_chip(painter, top, line_height, width, margin, opacity)
                continue

            origin = line_origin_x(line.width, settings.alignment, width, margin)
            # The cached pictures are mirrored already and are placed in window
            # coordinates, so the painter's own mirror is lifted around them.
            area = QRectF(
                width - origin - line.width if flip_x else origin,
                height - top - line_height if flip_y else top,
                line.width,
                line_height,
            )
            painter.save()
            painter.resetTransform()
            if line.kind is BlockKind.CHAPTER:
                self._draw_line(painter, index, line.text, "accent", area, opacity)
            else:
                self._draw_line(painter, index, line.text, "text", area, opacity, shadow=shadow)
                near = abs(index - focus_index) <= 1
                if settings.word_highlight and near and not _is_right_to_left(line.text):
                    position = self._reading_position(focus_index, focus_fraction, index)
                    self._paint_highlight(painter, index, line, area, opacity, position)
            painter.restore()

        self._paint_eye_line(painter, focus_y, line_height, width, margin)

    def _draw_line(
        self,
        painter: QPainter,
        index: int,
        text: str,
        colour: str,
        area: QRectF,
        opacity: float,
        *,
        shadow: bool = False,
        part: tuple[float, float] | None = None,
    ) -> None:
        font = self._ensure_font()

        def render(target: QPainter) -> None:
            target.setFont(font.font)
            if shadow:
                # Two soft offsets keep the script legible over an unknown
                # backdrop: a shadow under light text, a halo under dark.
                tint = QColor(self._colors["readability"])
                for (dx, dy), strength in (((1, 1), 0.38), ((2, 3), 0.20)):
                    tint.setAlphaF(strength)
                    target.setPen(tint)
                    target.drawText(QPointF(dx, dy + font.ascent), text)
            target.setPen(self._colors[colour])
            target.drawText(QPointF(0, font.ascent), text)

        self._lines.draw(painter, index, colour, area, opacity, render, part)

    def _reading_position(self, focus_index: int, fraction: float, index: int) -> float:
        """How far the reader is through line ``index``, counted in words.

        Below zero means the line is still to come, above its word count that it
        is behind. The sweep follows pixels rather than words, so a long word
        stays lit for longer than a short one, as it takes longer to say.
        """
        lines = self._layout.lines
        if index == focus_index:
            line = lines[index]
            if not line.words:
                return 0.0
            x = fraction * line.width
            word = max(0, bisect_right(line.word_offsets, x) - 1)
            start = line.word_offsets[word]
            following = line.word_offsets[word + 1 :]
            end = following[0] if following else line.width
            return word + min(1.0, (x - start) / max(1, end - start))

        focus_words = len(lines[focus_index].words) if focus_index < len(lines) else 0
        if index < focus_index:
            return len(lines[index].words) + fraction * max(1, focus_words)
        return -(1.0 - fraction) * max(1, focus_words)

    def _paint_highlight(
        self, painter: QPainter, index: int, line, area: QRectF, opacity: float, position: float
    ) -> None:
        """Tint the words around ``position``, over the line already drawn.

        Each word brightens as the reader reaches it and dims as they leave, and
        the two overlap, so the highlight flows along the line and on to the next
        one instead of hopping.
        """
        metrics = self._ensure_font().metrics
        for word in range(max(0, int(position) - 1), min(len(line.words), int(position) + 2)):
            away = abs(position - (word + 0.5))
            weight = 1.0 - _smoothstep((away - 0.25) / 0.5)
            if weight <= 0.01:
                continue
            # Measured from the text itself; the layout's offsets are rounded.
            # Half a space either side leaves room for overhanging letters.
            before = " ".join(line.words[:word]) + " " if word else ""
            start = metrics.horizontalAdvance(before)
            end = start + metrics.horizontalAdvance(line.words[word])
            slack = metrics.horizontalAdvance(" ") / 2
            self._draw_line(
                painter,
                index,
                line.text,
                "highlight",
                area,
                opacity * weight,
                part=(start - slack, end + slack),
            )

    def _paint_pause_chip(
        self,
        painter: QPainter,
        top: float,
        line_height: int,
        width: int,
        margin: int,
        opacity: float,
    ) -> None:
        accent = QColor(self._colors["accent"])
        middle = top + line_height / 2

        line_colour = QColor(accent)
        line_colour.setAlphaF(opacity * 0.35)
        pen = QPen(line_colour, 1.0, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawLine(QPointF(margin, middle), QPointF(width - margin, middle))

        chip_height = max(30.0, min(64.0, line_height * 0.5))
        chip_width = chip_height * 3.6
        chip = QRectF((width - chip_width) / 2, middle - chip_height / 2, chip_width, chip_height)

        # The chip has to punch through the dashed rule behind it, so it is
        # filled solidly rather than tinted.
        fill = QColor(accent)
        fill.setAlphaF(opacity * 0.92)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(chip, chip_height / 2, chip_height / 2)

        label_font = QFont(self._state.settings.font_family)
        label_font.setPixelSize(round(chip_height * 0.42))
        label_font.setWeight(QFont.Weight.Bold)
        painter.setFont(label_font)
        # Pick whichever of black or white actually reads on the accent.
        text_colour = QColor(255, 255, 255) if _is_dark(accent) else QColor(0, 0, 0)
        text_colour.setAlphaF(opacity)
        painter.setPen(text_colour)
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, "Pause")
        painter.setFont(self._ensure_font().font)

    def _paint_focus_band(
        self, painter: QPainter, focus_y: int, line_height: int, width: int
    ) -> None:
        top = focus_y - line_height * 0.9
        height = line_height * 1.9
        gradient = QLinearGradient(0, top, 0, top + height)
        tint = QColor(255, 255, 255) if _is_dark(self._colors["text"]) is False else QColor(0, 0, 0)
        for stop, alpha in ((0.0, 0), (0.5, 16), (1.0, 0)):
            colour = QColor(tint)
            colour.setAlpha(alpha)
            gradient.setColorAt(stop, colour)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRect(QRectF(0, top, width, height))

    def _paint_eye_line(
        self, painter: QPainter, focus_y: int, line_height: int, width: int, margin: int
    ) -> None:
        """Two cue arrows in the margins, as on a studio prompter.

        They mark the reading height without drawing anything across the words.
        """
        size = min(margin * 0.42, line_height * 0.26, 22.0)
        inset = (margin - size) * 0.45
        accent = QColor(self._colors["accent"])
        accent.setAlphaF(0.85)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        for edge, inwards in ((inset, 1), (width - inset, -1)):
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(edge, focus_y - size * 0.72),
                        QPointF(edge + inwards * size, focus_y),
                        QPointF(edge, focus_y + size * 0.72),
                    ]
                )
            )

    def _paint_countdown(self, painter: QPainter, value: int) -> None:
        accent = QColor(self._colors["accent"])
        centre = self.rect().center()
        radius = min(self.width(), self.height()) * 0.18

        track = QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2)
        ring = QColor(accent)
        ring.setAlpha(45)
        painter.setPen(QPen(ring, 3.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(track)

        progress = QColor(accent)
        progress.setAlpha(220)
        painter.setPen(QPen(progress, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        phase = self._countdown.value if not is_reduced() else 0.0
        painter.drawArc(track, 90 * 16, int(360 * 16 * (1.0 - phase)))

        # The digit arrives in the first fifth of its second and then holds.
        settled = _smoothstep(phase / 0.2) if not is_reduced() else 1.0
        font = QFont(self._state.settings.font_family)
        font.setPixelSize(max(48, int(radius * 1.05)))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        colour = QColor(self._colors["text"])
        colour.setAlphaF(0.25 + 0.75 * settled)
        painter.setPen(colour)
        painter.save()
        painter.translate(QPointF(centre))
        painter.scale(1.06 - 0.06 * settled, 1.06 - 0.06 * settled)
        painter.drawText(
            QRectF(-radius, -radius, radius * 2, radius * 2),
            Qt.AlignmentFlag.AlignCenter,
            str(value),
        )
        painter.restore()

    def _paint_empty_state(self, painter: QPainter) -> None:
        text_colour = QColor(self._colors["text"])
        text_colour.setAlphaF(0.85)

        title_font = QFont(self._state.settings.font_family)
        title_font.setPixelSize(TYPE.heading)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(text_colour)

        area = self.rect().adjusted(SPACE.xxl, 0, -SPACE.xxl, 0)
        painter.drawText(
            QRect(area.x(), area.y(), area.width(), int(area.height() * 0.52)),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
            "Your script appears here",
        )

        hint_font = QFont(self._state.settings.font_family)
        hint_font.setPixelSize(TYPE.body_large)
        painter.setFont(hint_font)
        text_colour.setAlphaF(0.62)
        painter.setPen(text_colour)
        painter.drawText(
            QRect(area.x(), int(area.height() * 0.56), area.width(), area.height() // 2),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            "Type it in the control panel, or import a file there.",
        )

    def _paint_hud(self, painter: QPainter) -> None:
        """A quiet corner readout: chapter, progress and remaining time."""
        if not self._state.settings.show_hud:
            return

        chapter = self._chapter_title_at(self._playback.transport.focus_line)
        progress = self._playback.transport.progress
        remaining = timing.remaining_seconds(
            self._playback.scroll_y,
            self._playback.transport.metrics.total_px,
            self._state.settings.speed,
        )

        parts = [f"{int(progress * 100)}%", timing.format_duration(remaining)]
        if chapter:
            parts.insert(0, chapter)
        text = "   ·   ".join(parts)

        font = QFont(self._state.settings.font_family)
        font.setPixelSize(TYPE.body_large)
        painter.setFont(font)

        colour = QColor(self._colors["text"])
        colour.setAlphaF(0.62)
        painter.setPen(colour)
        painter.drawText(
            self.rect().adjusted(SPACE.lg, SPACE.md, -SPACE.lg, -SPACE.md),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
            text,
        )

    def _paint_edge_grips(self, painter: QPainter) -> None:
        """The drag handle at the top and the resize hint at the corner."""
        colour = QColor(self._colors["text"])

        colour.setAlphaF(0.30 if self._hover_drag_strip else 0.12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        handle_width = 46
        painter.drawRoundedRect(QRectF((self.width() - handle_width) / 2, 9, handle_width, 4), 2, 2)

        colour.setAlphaF(0.22)
        painter.setPen(QPen(colour, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        corner_x, corner_y = self.width() - 8, self.height() - 8
        for offset in (0, 5, 10):
            painter.drawLine(
                QPoint(corner_x - 12 + offset, corner_y),
                QPoint(corner_x, corner_y - 12 + offset),
            )

    def _chapter_title_at(self, line_index: int) -> str:
        chapters = self._layout.chapter_lines
        chapter = chapter_at(chapters, line_index)
        return chapters[chapter][1] if chapter >= 0 else ""

    def _on_position_changed(self, _scroll_y: float) -> None:
        """Move the notes window on. Never done while painting: it changes state."""
        focus_line = self._playback.transport.focus_line
        if focus_line == self._last_focus_line:
            return
        self._last_focus_line = focus_line

        if self._notes_target is not None:
            self._notes_target.set_current_line(focus_line)

    def current_block_index(self) -> int:
        """Which script block the focus band is on — used to sync the editor."""
        lines = self._layout.lines
        if not lines:
            return -1
        # A finished script stands one line past its last.
        return lines[min(self._playback.transport.focus_line, len(lines) - 1)].block_index

    # ══ Touch overlay ═════════════════════════════════════════════════════════
    def _build_touch_bar(self) -> None:
        self._touch_bar = QWidget(self)
        self._touch_bar.setObjectName("TouchBar")
        self._touch_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self._touch_bar)
        row.setContentsMargins(SPACE.md, SPACE.md, SPACE.md, SPACE.md)
        row.setSpacing(SPACE.md)

        self._touch_buttons: dict[str, QPushButton] = {}
        actions = (
            ("reset", "Back to start", self._playback.reset),
            ("play", "Play or pause", self._playback.toggle),
            ("minus", "Slower", lambda: self._nudge_speed(-0.2)),
            ("plus", "Faster", lambda: self._nudge_speed(0.2)),
        )
        for name, tooltip, handler in actions:
            button = QPushButton()
            button.setObjectName("TouchButton")
            button.setProperty("shape", "fixed")
            button.setFixedSize(MIN_TOUCH_TARGET + 12, MIN_TOUCH_TARGET + 12)
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            # With the focus it would take Space and the arrows from the prompter.
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(handler)
            row.addWidget(button)
            self._touch_buttons[name] = button

        self._touch_bar.setStyleSheet(
            f"QWidget#TouchBar {{ background: {TOUCH_PLATE};"
            f" border-radius: {(MIN_TOUCH_TARGET + 12) // 2 + SPACE.md}px; }}"
        )
        self._touch_bar.adjustSize()
        self._touch_bar.hide()

    def _style_touch_button(self, button: QPushButton) -> None:
        palette = self._palette
        if palette is None:
            return
        # An id selector, so these rules beat the application sheet's plain
        # QPushButton rule no matter which is applied first.
        radius = (MIN_TOUCH_TARGET + 12) // 2
        button.setStyleSheet(
            f"QPushButton#TouchButton {{ background: rgba(255,255,255,0.10);"
            f" border: 1px solid rgba(255,255,255,0.16);"
            # QSS box sizing measures content, so the 1px border on each side is
            # subtracted to land on the same 56px square setFixedSize asked for.
            f" border-radius: {radius}px; padding: 0;"
            f" min-width: {radius * 2 - 2}px; max-width: {radius * 2 - 2}px;"
            f" min-height: {radius * 2 - 2}px; max-height: {radius * 2 - 2}px; }}"
            f"QPushButton#TouchButton:hover {{ background: rgba(255,255,255,0.20);"
            f" border-color: {palette.accent}; }}"
            f"QPushButton#TouchButton:pressed {{ background: rgba(255,255,255,0.32);"
            f" border-color: {palette.accent}; }}"
        )

    def _sync_touch_icons(self) -> None:
        if self._palette is None:
            return
        playing = self._playback.state.is_active
        mapping = {
            "reset": ("restart", TOUCH_ICON),
            "play": (
                "pause" if playing else "play",
                self._palette.accent_on("#2b2c31"),
            ),
            "minus": ("minus", TOUCH_ICON),
            "plus": ("plus", TOUCH_ICON),
        }
        for key, (name, colour) in mapping.items():
            button = self._touch_buttons[key]
            button.setIcon(icons.icon(name, colour, 26))
            button.setIconSize(icons.icon_size(26))
        self._touch_buttons["play"].setToolTip("Pause" if playing else "Play")
        self._touch_buttons["play"].setAccessibleName(self._touch_buttons["play"].toolTip())

    def _position_touch_bar(self) -> None:
        bar = self._touch_bar
        bar.adjustSize()
        bar.move(
            (self.width() - bar.width()) // 2,
            self.height() - bar.height() - SPACE.xl,
        )
        bar.raise_()

    def _nudge_speed(self, delta: float) -> None:
        self._state.update_settings(speed=self._state.settings.speed + delta)

    # ══ Screen placement ══════════════════════════════════════════════════════
    def move_to_screen(self, screen: QScreen, fullscreen: bool) -> None:
        """Send the prompter to a specific display, windowed or full screen."""
        if self.isFullScreen():
            self.showNormal()

        # Moved as a normal window even when it is about to fill the screen, so
        # that leaving full screen returns to a sensible size and place.
        if self.screen() != screen:
            handle = self.windowHandle()
            if handle is not None:
                handle.setScreen(screen)
            available = screen.availableGeometry()
            size = self.size().boundedTo(available.size())
            self.resize(size)
            self.move(
                available.center().x() - size.width() // 2,
                available.center().y() - size.height() // 2,
            )
        if fullscreen:
            self.showFullScreen()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def seek_to_block(self, block_index: int) -> None:
        """Jump the prompter to the first line of a script block."""
        self._rebuild_layout()
        self._playback.seek_to_line(self._layout.line_for_block(block_index))

    def toggle_fullscreen(self) -> bool:
        entering = not self.isFullScreen()
        if entering:
            self.showFullScreen()
        else:
            self.showNormal()
        self.fullscreenToggled.emit(entering)
        return entering

    # ══ Events ════════════════════════════════════════════════════════════════
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._schedule_layout()
        self._position_touch_bar()
        self._grip.move(
            self.width() - self._grip.width() - 6, self.height() - self._grip.height() - 6
        )
        self._grip.raise_()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._position_touch_bar()
        self._grip.move(
            self.width() - self._grip.width() - 6, self.height() - self._grip.height() - 6
        )
        self._schedule_layout()
        handle = self.windowHandle()
        if handle is not None and not self._watching_screen:
            self._watching_screen = True
            handle.screenChanged.connect(self._match_screen)
        self._match_screen()

    def _match_screen(self, _screen=None) -> None:
        screen = self.screen()
        if screen is not None:
            self._playback.set_frame_rate(screen.refreshRate())

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:
        on_strip = event.position().y() <= DRAG_STRIP and not self.isFullScreen()
        if event.button() == Qt.MouseButton.LeftButton and on_strip:
            handle = self.windowHandle()
            on_wayland = QGuiApplication.platformName().startswith("wayland")
            if on_wayland and handle is not None and handle.startSystemMove():
                # There, only the compositor may move a window.
                event.accept()
                return
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        inside = event.position().y() <= DRAG_STRIP and not self.isFullScreen()
        if inside != self._hover_drag_strip:
            self._hover_drag_strip = inside
            self.setCursor(Qt.CursorShape.SizeAllCursor if inside else Qt.CursorShape.ArrowCursor)
            self.update()

        if self._drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_origin)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_origin = None
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_drag_strip = False
        self.unsetCursor()
        self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() / 120.0
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._playback.seek_pixels(-steps * self._ensure_font().line_height * 2)
        else:
            self._nudge_speed(steps * 0.2)
        event.accept()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        line_height = self._ensure_font().line_height

        if event.isAutoRepeat() and key in _ONCE_PER_PRESS:
            pass
        elif key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._playback.toggle()
        elif key == Qt.Key.Key_Up:
            self._nudge_speed(0.2)
        elif key == Qt.Key.Key_Down:
            self._nudge_speed(-0.2)
        elif key == Qt.Key.Key_Left:
            self._playback.seek_pixels(-line_height * 2)
        elif key == Qt.Key.Key_Right:
            self._playback.seek_pixels(line_height * 2)
        elif key in (Qt.Key.Key_R, Qt.Key.Key_Escape):
            if self.isFullScreen() and key == Qt.Key.Key_Escape:
                self.toggle_fullscreen()
            else:
                self._playback.reset()
        elif key == Qt.Key.Key_F11:
            self.toggle_fullscreen()
        else:
            super().keyPressEvent(event)
            return
        event.accept()


# ══════════════════════════════════════════════════════════════════════════════
#  Small helpers
# ══════════════════════════════════════════════════════════════════════════════
@lru_cache(maxsize=256)
def _is_right_to_left(text: str) -> bool:
    """True if any letter runs right to left.

    Words then sit in another order on screen than in the text, so the sweep
    would light up the wrong ones. Such lines are shown without it.
    """
    return any(bidirectional(character) in ("R", "AL") for character in text)


def _is_dark(colour: QColor) -> bool:
    """True when the colour itself is dark (so it needs a light backdrop)."""
    return colour.lightness() < 128
