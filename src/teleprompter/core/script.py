"""Script model and tag parsing.

The teleprompter understands three inline tags:

``[PAUSE]``
    On its own line. Scrolling stops when this line reaches the focus band.
``[[note text]]``
    Anywhere in a line. Stripped from the prompter text and shown only in the
    presenter notes window. Several notes on one line are joined.
``[CHAPTER Title]``
    On its own line. Becomes a navigable chapter heading.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from functools import cached_property
from typing import NamedTuple

PAUSE_TAG = "[PAUSE]"

PAUSE_RE = re.compile(r"^\[\s*PAUSE\s*\]$", re.IGNORECASE)
_CHAPTER_START_RE = re.compile(r"\[\s*CHAPTER\b", re.IGNORECASE)

NOTE_SEPARATOR = "  ·  "


class BlockKind(Enum):
    """What a parsed source line turned into."""

    TEXT = "text"
    BLANK = "blank"
    PAUSE = "pause"
    CHAPTER = "chapter"


@dataclass(frozen=True)
class Block:
    """One logical line of the script, with its tags already resolved.

    ``text`` is what the audience-facing prompter renders; tags never appear in
    it. ``source_line`` is the 0-based line index in the original script, which
    the editor uses to map a prompter position back to a cursor position.
    """

    kind: BlockKind
    text: str
    note: str | None
    source_line: int
    word_count: int


@dataclass(frozen=True)
class Chapter:
    """A navigable marker pointing at a block index."""

    title: str
    block_index: int


@dataclass(frozen=True)
class Script:
    """An immutable parsed script."""

    raw: str
    blocks: tuple[Block, ...]
    chapters: tuple[Chapter, ...]
    word_count: int

    @cached_property
    def is_empty(self) -> bool:
        return not any(b.text for b in self.blocks)

    def notes_by_block(self) -> dict[int, str]:
        """Map block index → note text, for blocks that carry one."""
        return {i: b.note for i, b in enumerate(self.blocks) if b.note}

    def pause_blocks(self) -> frozenset[int]:
        return frozenset(i for i, b in enumerate(self.blocks) if b.kind is BlockKind.PAUSE)

    def chapter_at(self, block_index: int) -> Chapter | None:
        """The chapter that ``block_index`` falls under, if any."""
        found: Chapter | None = None
        for chapter in self.chapters:
            if chapter.block_index <= block_index:
                found = chapter
            else:
                break
        return found


EMPTY_SCRIPT = Script(raw="", blocks=(), chapters=(), word_count=0)


def chapter_title(line: str) -> str | None:
    """The title inside ``[CHAPTER Title]``, or None if ``line`` is not that tag.

    Only the opening is matched with a pattern. One covering the whole tag has
    three places to put a run of spaces, and trying them all on a line with no
    closing bracket takes cubic time.
    """
    start = _CHAPTER_START_RE.match(line)
    if start is None or not line.endswith("]"):
        return None
    return line[start.end() : -1].strip()


class NoteSpan(NamedTuple):
    """One ``[[...]]`` note: ``line[start:end]`` is the whole tag, ``text`` the inside."""

    start: int
    end: int
    text: str


def find_notes(line: str) -> list[NoteSpan]:
    """Locate every ``[[...]]`` note in ``line``, scanning left to right.

    Matches what ``\\[\\[(.+?)\\]\\]`` (DOTALL) finds, but in linear time. A regex
    retries from every unmatched ``[`` and rescans to the end of the line each
    time, which is quadratic: the editor runs this on every repaint.
    """
    spans: list[NoteSpan] = []
    pos = 0
    while True:
        open_at = line.find("[[", pos)
        if open_at == -1:
            break
        # The closer must come after at least one character, so search past the opener.
        close_at = line.find("]]", open_at + 3)
        if close_at == -1:
            # No closer after this opener means none after any later opener either.
            break
        end = close_at + 2
        spans.append(NoteSpan(open_at, end, line[open_at + 2 : close_at]))
        pos = end
    return spans


def extract_notes(line: str) -> tuple[str, str | None]:
    """Split a raw line into (visible text, joined note or None).

    Removing a mid-sentence note leaves a gap, so whitespace is collapsed —
    otherwise ``Block.text`` would carry double spaces the reader never typed.
    """
    spans = find_notes(line)
    notes = [span.text.strip() for span in spans]
    parts: list[str] = []
    last = 0
    for span in spans:
        parts.append(line[last : span.start])
        parts.append(" ")
        last = span.end
    parts.append(line[last:])
    visible = " ".join("".join(parts).split())
    note = NOTE_SEPARATOR.join(n for n in notes if n) or None
    return visible, note


def count_words(text: str) -> int:
    """Count words the way a reader would — punctuation-only tokens don't count."""
    return sum(1 for word in text.split() if any(ch.isalnum() for ch in word))


def parse_script(text: str) -> Script:
    """Parse raw script text into an immutable :class:`Script`."""
    if not text:
        return EMPTY_SCRIPT

    blocks: list[Block] = []
    chapters: list[Chapter] = []
    total_words = 0

    for source_line, raw_line in enumerate(text.split("\n")):
        visible, note = extract_notes(raw_line)

        if not visible:
            kind, block_text, words = BlockKind.BLANK, "", 0
        elif PAUSE_RE.match(visible):
            kind, block_text, words = BlockKind.PAUSE, PAUSE_TAG, 0
        elif (found := chapter_title(visible)) is not None:
            title = found or f"Chapter {len(chapters) + 1}"
            kind, block_text, words = BlockKind.CHAPTER, title, 0
            chapters.append(Chapter(title=title, block_index=len(blocks)))
        else:
            kind, block_text = BlockKind.TEXT, visible
            words = count_words(visible)
            total_words += words

        blocks.append(
            Block(
                kind=kind,
                text=block_text,
                note=note,
                source_line=source_line,
                word_count=words,
            )
        )

    return Script(
        raw=text,
        blocks=tuple(blocks),
        chapters=tuple(chapters),
        word_count=total_words,
    )
