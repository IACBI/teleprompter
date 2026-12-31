"""The PDF export: what is drawn, where, and what happens when it fails."""

from __future__ import annotations

from itertools import pairwise

import pytest

pytest.importorskip("PySide6", reason="the GUI layer needs PySide6")

from PySide6.QtCore import QSaveFile
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication

from teleprompter.core.script import parse_script
from teleprompter.ui import export

pytestmark = pytest.mark.gui


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def drawn(monkeypatch):
    """Every piece of text the export draws, as ``(text, area, room, needed)``."""
    pieces: list[tuple] = []

    class Recorder(QPainter):
        def drawText(self, area, flags, text):
            writer = self.device()
            needed = self.fontMetrics().horizontalAdvance(text)
            pieces.append((text, area, (writer.width(), writer.height()), needed))
            super().drawText(area, flags, text)

    monkeypatch.setattr(export, "QPainter", Recorder)
    return pieces


def test_the_script_is_exported_without_its_private_notes(tmp_path, drawn):
    target = tmp_path / "script.pdf"
    script = parse_script("[CHAPTER Opening]\nGood evening. [[smile]]\n[PAUSE]\nThank you.")

    assert export.export_script_to_pdf(script, target) is None

    assert target.read_bytes().startswith(b"%PDF")
    texts = [text for text, *_ in drawn]
    assert texts == ["Script", "Opening", "Good evening.", "PAUSE", "Thank you."]


def test_nothing_runs_off_the_page(tmp_path, drawn):
    paragraph = "A sentence long enough to need several lines on paper. " * 12
    script = parse_script("\n".join([f"[CHAPTER {paragraph}]", *[paragraph] * 25]))

    assert export.export_script_to_pdf(script, tmp_path / "long.pdf") is None

    assert sum(area.y() == 0 for _text, area, *_ in drawn) > 2, "it should fill several pages"
    for text, area, (width, height), needed in drawn:
        assert needed <= width, text
        assert area.top() >= 0 and area.bottom() <= height, text


def test_a_heading_never_ends_a_page(tmp_path, drawn):
    lines = [f"[CHAPTER Heading {n}]\nOne line." for n in range(80)]
    assert export.export_script_to_pdf(parse_script("\n".join(lines)), tmp_path / "h.pdf") is None
    for (text, area, *_), (_next, below, *_) in pairwise(drawn):
        if text.startswith("Heading"):
            assert below.top() > area.top(), text


def test_a_failed_export_leaves_the_existing_file_alone(tmp_path, monkeypatch):
    target = tmp_path / "script.pdf"
    target.write_bytes(b"the previous export")
    monkeypatch.setattr(QSaveFile, "commit", lambda self: self.cancelWriting() or False)

    assert export.export_script_to_pdf(parse_script("Hello."), target)

    assert target.read_bytes() == b"the previous export"


def test_an_impossible_destination_is_reported(tmp_path):
    missing = tmp_path / "no such folder" / "script.pdf"
    assert export.export_script_to_pdf(parse_script("Hello."), missing)
    assert not missing.exists()
