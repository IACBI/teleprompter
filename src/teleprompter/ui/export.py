"""PDF export.

Uses the same wrapping engine as the prompter — :func:`teleprompter.core.layout.
wrap_words` — instead of a second copy of the algorithm, so a fix to one is a
fix to both. Presenter notes are stripped; they are private by definition.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from math import ceil
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSaveFile, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)

from .. import __version__
from ..core.layout import MeasureCache, wrap_words
from ..core.script import BlockKind, Script

log = logging.getLogger(__name__)

RESOLUTION_DPI = 300
MARGIN_MM = 18.0
BODY_POINT_SIZE = 13.0
TITLE_POINT_SIZE = 22.0
RULE_WIDTH = 3
PAUSE_TEXT = "PAUSE"

INK = QColor(24, 26, 30)
MUTED = QColor(120, 126, 134)
ACCENT = QColor(150, 92, 0)


class _PdfError(Exception):
    """The PDF engine gave up part-way."""


def export_script_to_pdf(
    script: Script, destination: str | Path, *, title: str = "Script", font_family: str = "Arial"
) -> str | None:
    """Write ``script`` to a printable PDF. Returns an error message, or None.

    An existing file is only replaced once the new one is complete.
    """
    file = QSaveFile(str(destination))
    # Some folders let you change a file but not add one next to it.
    file.setDirectWriteFallback(True)
    if not file.open(QSaveFile.OpenModeFlag.WriteOnly):
        return f"The PDF could not be created.\n\n{file.errorString()}"

    writer = QPdfWriter(file)
    writer.setResolution(RESOLUTION_DPI)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(
        QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM), QPageLayout.Unit.Millimeter
    )
    writer.setTitle(title)
    writer.setCreator(f"TelePrompter {__version__}")

    painter = QPainter()
    try:
        if not painter.begin(writer):
            raise _PdfError
        _paint_document(painter, writer, script, title, font_family)
        if not painter.end():
            raise _PdfError
    except _PdfError:
        if painter.isActive():
            painter.end()
        file.cancelWriting()
        log.error("PDF export failed: %s", file.errorString())
        return "The PDF could not be written. Check that the disk is not full."

    if not file.commit():
        return f"The PDF could not be written.\n\n{file.errorString()}"
    return None


def _paint_document(
    painter: QPainter, writer: QPdfWriter, script: Script, title: str, font_family: str
) -> None:
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    width, bottom = writer.width(), writer.height()

    def font(points: float, weight: QFont.Weight) -> tuple[QFont, QFontMetricsF]:
        chosen = QFont(font_family)
        chosen.setPointSizeF(points)
        chosen.setWeight(weight)
        # Measured for the page. Without the writer the figures are for the screen,
        # which has a third of its resolution.
        return chosen, QFontMetricsF(chosen, writer)

    body, body_metrics = font(BODY_POINT_SIZE, QFont.Weight.Normal)
    heading, heading_metrics = font(BODY_POINT_SIZE * 1.25, QFont.Weight.DemiBold)
    title_font, title_metrics = font(TITLE_POINT_SIZE, QFont.Weight.Bold)
    line_height = body_metrics.lineSpacing() * 1.35
    heading_height = heading_metrics.lineSpacing() * 1.1

    def wrapper(metrics: QFontMetricsF) -> Callable[[str], list[str]]:
        measure = MeasureCache(lambda text: ceil(metrics.horizontalAdvance(text)))
        space = ceil(metrics.horizontalAdvance(" "))
        return lambda text: [
            " ".join(words) for words, _, _ in wrap_words(text.split(), width, measure, space)
        ]

    wrap_body, wrap_heading = wrapper(body_metrics), wrapper(heading_metrics)

    def need(height: float) -> None:
        """Start a new page unless ``height`` still fits on this one."""
        nonlocal y
        if y > 0 and y + height > bottom:
            if not writer.newPage():
                raise _PdfError
            y = 0.0

    def put(text: str, height: float, align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft) -> None:
        nonlocal y
        need(height)
        painter.drawText(
            QRectF(0, y, width, height),
            align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextDontClip,
            text,
        )
        y += height

    y = 0.0
    painter.setFont(title_font)
    painter.setPen(INK)
    put(title, title_metrics.height())
    y += line_height * 0.4
    painter.setPen(QPen(MUTED, RULE_WIDTH))
    painter.drawLine(0, int(y), width, int(y))
    y += line_height * 0.6

    for block in script.blocks:
        if block.kind is BlockKind.BLANK:
            y += line_height * 0.5
        elif block.kind is BlockKind.PAUSE:
            need(line_height * 1.4)
            painter.setFont(heading)
            painter.setPen(QPen(ACCENT, RULE_WIDTH))
            half = heading_metrics.horizontalAdvance(PAUSE_TEXT) / 2 + line_height * 0.5
            middle = int(y + line_height / 2)
            painter.drawLine(0, middle, int(width / 2 - half), middle)
            painter.drawLine(int(width / 2 + half), middle, width, middle)
            put(PAUSE_TEXT, line_height, Qt.AlignmentFlag.AlignHCenter)
            y += line_height * 0.4
        elif block.kind is BlockKind.CHAPTER:
            lines = wrap_heading(block.text)
            if y > 0:
                y += line_height * 0.4
            # A heading alone at the foot of a page belongs on the next one.
            need(heading_height * len(lines) + line_height)
            painter.setFont(heading)
            painter.setPen(ACCENT)
            for line in lines:
                put(line, heading_height)
            y += line_height * 0.2
        else:
            painter.setFont(body)
            painter.setPen(INK)
            for line in wrap_body(block.text):
                put(line, line_height)
