"""Word wrapping and line layout.

Text measurement is injected as a ``measure`` callable so this module stays free
of Qt and testable with a deterministic fake metric. The renderer passes
``QFontMetrics.horizontalAdvance``; the PDF exporter passes its own printer-
resolution metric — the wrapping algorithm itself lives here exactly once.

Word offsets are stored **relative to the start of the line**, which means
changing text alignment only shifts a line's origin and never triggers a re-wrap.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from .script import BlockKind, Script

Measure = Callable[[str], int]
#: One (words, x offsets, width) tuple per wrapped line.
WrappedLines = list[tuple[list[str], list[int], int]]

#: Hard ceiling on how many pieces one unbreakable word may be split into.
#: Protects the layout pass from a pathological multi-megabyte "word".
MAX_WORD_PIECES = 4096


class MeasureCache:
    """Memoises text measurement — scripts repeat words heavily."""

    __slots__ = ("_cache", "_measure", "hits", "misses")

    def __init__(self, measure: Measure) -> None:
        self._measure = measure
        self._cache: dict[str, int] = {}
        self.hits = 0
        self.misses = 0

    def __call__(self, text: str) -> int:
        cached = self._cache.get(text)
        if cached is not None:
            self.hits += 1
            return cached
        self.misses += 1
        width = self._measure(text)
        # Only memoise short tokens; caching whole long lines would grow unbounded.
        if len(text) <= 64:
            self._cache[text] = width
        return width


@dataclass(frozen=True)
class LayoutLine:
    """One rendered line of text after wrapping."""

    text: str
    kind: BlockKind
    block_index: int
    width: int
    words: tuple[str, ...] = ()
    #: x offset of each word measured from the start of the line.
    word_offsets: tuple[int, ...] = ()


@dataclass(frozen=True)
class Layout:
    """The wrapped form of a script at one particular width and font."""

    lines: tuple[LayoutLine, ...] = ()
    #: block index → index of the first line produced by that block.
    block_to_line: dict[int, int] = field(default_factory=dict)
    pause_lines: frozenset[int] = frozenset()
    notes_by_line: dict[int, str] = field(default_factory=dict)
    chapter_lines: tuple[tuple[int, str], ...] = ()

    def __len__(self) -> int:
        return len(self.lines)

    def line_for_block(self, block_index: int) -> int:
        """First line index of a block, clamped into range."""
        if not self.lines:
            return 0
        if block_index in self.block_to_line:
            return self.block_to_line[block_index]
        candidates = [v for k, v in self.block_to_line.items() if k <= block_index]
        return max(candidates) if candidates else 0

    def block_span(self, block_index: int) -> tuple[int, int]:
        """First line of a block and how many lines it takes, at least one."""
        first = self.line_for_block(block_index)
        end = self.block_to_line.get(block_index + 1, len(self.lines))
        return first, max(1, end - first)


EMPTY_LAYOUT = Layout()


def break_long_word(word: str, max_width: int, measure: Measure) -> list[str]:
    """Split a word that cannot fit on one line into chunks that can.

    Uses exponential probing plus binary search so a one-million-character token
    costs O(log n) measurements per chunk instead of O(n).
    """
    if max_width <= 0 or not word:
        return [word]

    # Walk an index rather than re-slicing the remainder: copying the tail after
    # every piece made a 16 MB token take tens of seconds.
    pieces: list[str] = []
    start = 0
    while start < len(word):
        if len(pieces) >= MAX_WORD_PIECES:
            # Stop measuring, but not splitting: one piece holding the rest would
            # be a line millions of pixels wide, and drawing it exhausts memory.
            size = min(map(len, pieces))
            pieces.extend(word[at : at + size] for at in range(start, len(word), size))
            break

        available = len(word) - start

        # Exponential probe for an upper bound that does not fit.
        low, high = 1, 2
        while high < available and measure(word[start : start + high]) <= max_width:
            low = high
            high *= 2
        high = min(high, available)

        # Binary search for the longest prefix that fits.
        while low < high:
            mid = (low + high + 1) // 2
            if measure(word[start : start + mid]) <= max_width:
                low = mid
            else:
                high = mid - 1

        cut = max(1, low)  # always make progress, even if a single glyph overflows
        pieces.append(word[start : start + cut])
        start += cut

    return pieces


def wrap_words(
    words: Iterable[str],
    max_width: int,
    measure: Measure,
    space_width: int,
) -> list[tuple[list[str], list[int], int]]:
    """Greedily wrap ``words``.

    Returns one ``(words, offsets, width)`` tuple per produced line, where
    ``offsets`` are x positions relative to the start of the line.
    """
    lines: list[tuple[list[str], list[int], int]] = []
    current: list[str] = []
    offsets: list[int] = []
    cursor = 0

    def flush() -> None:
        nonlocal current, offsets, cursor
        if current:
            lines.append((current, offsets, cursor))
        current, offsets, cursor = [], [], 0

    for word in words:
        width = measure(word)
        if width > max_width:
            # Unbreakable token wider than the column: flush, then hard-split it.
            flush()
            for piece in break_long_word(word, max_width, measure):
                lines.append(([piece], [0], measure(piece)))
            continue

        advance = width if not current else space_width + width
        if cursor + advance <= max_width or not current:
            offsets.append(cursor if not current else cursor + space_width)
            current.append(word)
            cursor += advance
        else:
            flush()
            offsets.append(0)
            current.append(word)
            cursor = width

    flush()
    return lines


def chapter_at(chapter_lines: Sequence[tuple[int, str]], line_index: int) -> int:
    """Index of the chapter ``line_index`` belongs to, or -1 before the first."""
    return bisect_right(chapter_lines, line_index, key=lambda chapter: chapter[0]) - 1


def corresponding_block(old: Script, new: Script, block_index: int) -> int:
    """Where block ``block_index`` of ``old`` ended up in ``new``.

    An edit leaves everything before it and everything after it untouched, so
    whatever the two scripts share at either end is matched up directly.
    """
    if old is new:
        return block_index
    before = [(block.kind, block.text) for block in old.blocks]
    after = [(block.kind, block.text) for block in new.blocks]
    shared = min(len(before), len(after))
    head = 0
    while head < shared and before[head] == after[head]:
        head += 1
    if block_index < head:
        return block_index
    tail = 0
    while tail < shared - head and before[-1 - tail] == after[-1 - tail]:
        tail += 1
    if block_index >= len(before) - tail:
        return block_index + len(after) - len(before)
    return max(0, min(block_index, len(after) - tail - 1))


def carry_position(
    position: float, old: Layout, new: Layout, old_script: Script, new_script: Script
) -> float:
    """Translate a reading position, in lines, from one layout to another.

    The reader stays the same fraction of the way through the same paragraph,
    however the text around it was edited or re-wrapped.
    """
    if not old.lines or not new.lines:
        return 0.0
    line = min(int(position), len(old.lines) - 1)
    block = old.lines[line].block_index
    start, count = old.block_span(block)
    through = min(1.0, (position - start) / count)
    start, count = new.block_span(corresponding_block(old_script, new_script, block))
    return start + through * count


def build_layout(
    script: Script,
    max_width: int,
    measure: Measure,
    space_width: int,
    wrapped_before: dict[str, WrappedLines] | None = None,
) -> Layout:
    """Wrap a whole script into renderable lines.

    ``wrapped_before`` remembers how each paragraph was wrapped, so that after an
    edit only the changed ones are measured again. It is updated in place and is
    valid for one width and one font.
    """
    if not script.blocks:
        return EMPTY_LAYOUT

    cached = MeasureCache(measure)
    max_width = max(1, max_width)

    lines: list[LayoutLine] = []
    block_to_line: dict[int, int] = {}
    pause_lines: set[int] = set()
    notes_by_line: dict[int, str] = {}
    chapter_lines: list[tuple[int, str]] = []
    fresh: dict[str, WrappedLines] = {}

    for block_index, block in enumerate(script.blocks):
        block_to_line[block_index] = len(lines)

        if block.note:
            notes_by_line[len(lines)] = block.note

        if block.kind is BlockKind.BLANK:
            lines.append(LayoutLine("", BlockKind.BLANK, block_index, 0))
        elif block.kind is BlockKind.PAUSE:
            pause_lines.add(len(lines))
            lines.append(LayoutLine(block.text, BlockKind.PAUSE, block_index, 0))
        else:
            if block.kind is BlockKind.CHAPTER:
                chapter_lines.append((len(lines), block.text))
            known = None if wrapped_before is None else wrapped_before.get(block.text)
            wrapped = known or wrap_words(block.text.split(), max_width, cached, space_width)
            fresh[block.text] = wrapped
            if not wrapped:
                lines.append(LayoutLine("", BlockKind.BLANK, block_index, 0))
            for words, offsets, width in wrapped:
                lines.append(
                    LayoutLine(
                        text=" ".join(words),
                        kind=block.kind,
                        block_index=block_index,
                        width=width,
                        words=tuple(words),
                        word_offsets=tuple(offsets),
                    )
                )

    if wrapped_before is not None:
        wrapped_before.clear()
        wrapped_before.update(fresh)

    return Layout(
        lines=tuple(lines),
        block_to_line=block_to_line,
        pause_lines=frozenset(pause_lines),
        notes_by_line=notes_by_line,
        chapter_lines=tuple(chapter_lines),
    )


def line_origin_x(line_width: int, alignment: str, viewport_width: int, margin: int) -> int:
    """Left x for a line given ``alignment`` — ``left``, ``center`` or ``right``."""
    if alignment == "center":
        return max(margin, (viewport_width - line_width) // 2)
    if alignment == "right":
        return max(margin, viewport_width - margin - line_width)
    return margin
