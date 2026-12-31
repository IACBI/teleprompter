"""Colour contrast, measured the way WCAG 2 defines it.

Kept free of Qt so the palettes can be checked in a plain unit test, and so the
prompter can correct an accent that would be unreadable on the background the
user picked.
"""

from __future__ import annotations

#: WCAG AA for body text.
AA_TEXT = 4.5
#: WCAG AA for large text, icons and control outlines.
AA_LARGE = 3.0


def _channels(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def _to_hex(red: float, green: float, blue: float) -> str:
    return f"#{round(red):02x}{round(green):02x}{round(blue):02x}"


def luminance(colour: str) -> float:
    """Relative luminance of a ``#rrggbb`` colour, 0.0 (black) to 1.0 (white)."""

    def linear(value: int) -> float:
        channel = value / 255.0
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = _channels(colour)
    return 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue)


def contrast_ratio(first: str, second: str) -> float:
    """WCAG contrast ratio between two colours, 1.0 to 21.0."""
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def blend(start: str, end: str, amount: float) -> str:
    """Mix ``amount`` of ``end`` into ``start``."""
    pairs = zip(_channels(start), _channels(end), strict=True)
    red, green, blue = (a + (b - a) * amount for a, b in pairs)
    return _to_hex(red, green, blue)


def ensure_contrast(colour: str, background: str, minimum: float = AA_TEXT) -> str:
    """Shift ``colour`` towards white or black until it reads on ``background``.

    The hue survives as far as it can: the smallest shift that reaches
    ``minimum`` wins.
    """
    if contrast_ratio(colour, background) >= minimum:
        return colour
    white, black = "#ffffff", "#000000"
    target = (
        white if contrast_ratio(white, background) >= contrast_ratio(black, background) else black
    )
    for step in range(1, 20):
        candidate = blend(colour, target, step / 20)
        if contrast_ratio(candidate, background) >= minimum:
            return candidate
    return target


def distance(first: str, second: str) -> float:
    """Rough perceptual distance (the "redmean" formula), 0 to about 765."""
    red_a, green_a, blue_a = _channels(first)
    red_b, green_b, blue_b = _channels(second)
    mean = (red_a + red_b) / 2
    red, green, blue = red_a - red_b, green_a - green_b, blue_a - blue_b
    return float(
        ((2 + mean / 256) * red**2 + 4 * green**2 + (2 + (255 - mean) / 256) * blue**2) ** 0.5
    )
