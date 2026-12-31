"""Design tokens.

The default look is broadcast-desk: graphite greys and a single tungsten-amber
accent, the colour teleprompter operators have been reading off glass for
decades. The other themes keep the same structure and change the light in the
room. Colour is reserved for meaning, so green and red appear only where they
say something.

Every palette is held to WCAG AA by ``tests/test_design.py``. Pure black and pure
white are avoided outside the high-contrast theme: at that contrast, bright text
on a dark panel appears to glow, which is tiring over a long session.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from .contrast import ensure_contrast, luminance


@dataclass(frozen=True)
class Palette:
    """A complete colour set for one interface theme."""

    name: str
    label: str
    is_dark: bool

    # Surfaces, from furthest back to closest to the user.
    bg: str
    surface: str
    surface_raised: str
    surface_overlay: str

    # Lines.
    border: str
    border_strong: str

    # Type, from most to least prominent.
    text: str
    text_muted: str
    text_subtle: str
    text_disabled: str

    # The single accent.
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    on_accent: str
    #: The same accent for a background of the opposite brightness. The prompter's
    #: background is chosen separately, so a light panel often drives a dark glass.
    accent_inverse: str

    # Meaning-carrying colours.
    success: str
    warning: str
    danger: str
    info: str

    # Selection.
    selection: str
    on_selection: str

    def accent_on(self, background: str) -> str:
        """The accent to use on a background this palette did not choose."""
        same = (luminance(background) < luminance("#777777")) == self.is_dark
        return ensure_contrast(self.accent if same else self.accent_inverse, background)


def _rgba(colour: str, alpha: float) -> str:
    red, green, blue = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({red}, {green}, {blue}, {alpha})"


DARK: Final = Palette(
    name="dark",
    label="Studio",
    is_dark=True,
    bg="#111215",
    surface="#191b20",
    surface_raised="#212329",
    surface_overlay="#2a2d35",
    border="#2b2e36",
    border_strong="#454a56",
    text="#e6e7ea",
    text_muted="#adb3bd",
    text_subtle="#9097a2",
    text_disabled="#5b616c",
    accent="#f0b04a",
    accent_hover="#f6c169",
    accent_pressed="#d89a35",
    accent_soft=_rgba("#f0b04a", 0.15),
    on_accent="#1c1406",
    accent_inverse="#8f5600",
    success="#5fce9a",
    warning="#f0b04a",
    danger="#f58473",
    info="#7db2f7",
    selection=_rgba("#f0b04a", 0.3),
    on_selection="#e6e7ea",
)

MIDNIGHT: Final = Palette(
    name="midnight",
    label="Midnight",
    is_dark=True,
    bg="#0f141d",
    surface="#161d29",
    surface_raised="#1d2634",
    surface_overlay="#263142",
    border="#273243",
    border_strong="#42516a",
    text="#e1e7f0",
    text_muted="#a7b4c7",
    text_subtle="#8d9ab0",
    text_disabled="#566277",
    accent="#8db4f5",
    accent_hover="#a8c6f8",
    accent_pressed="#739de2",
    accent_soft=_rgba("#8db4f5", 0.15),
    on_accent="#0b1526",
    accent_inverse="#2858a8",
    success="#6fcfa6",
    warning="#e9bd6c",
    danger="#f38b87",
    info="#7fc4ea",
    selection=_rgba("#8db4f5", 0.3),
    on_selection="#e1e7f0",
)

MOSS: Final = Palette(
    name="moss",
    label="Moss",
    is_dark=True,
    bg="#101512",
    surface="#171e1a",
    surface_raised="#1e2722",
    surface_overlay="#28332c",
    border="#29342d",
    border_strong="#46564c",
    text="#e2e8e3",
    text_muted="#a9b6ad",
    text_subtle="#8f9d94",
    text_disabled="#59665d",
    accent="#93c9a1",
    accent_hover="#abd6b6",
    accent_pressed="#7ab48a",
    accent_soft=_rgba("#93c9a1", 0.15),
    on_accent="#0c1a10",
    accent_inverse="#276239",
    success="#7bcf97",
    warning="#e3bf70",
    danger="#ef9080",
    info="#86bfdc",
    selection=_rgba("#93c9a1", 0.3),
    on_selection="#e2e8e3",
)

PLUM: Final = Palette(
    name="plum",
    label="Plum",
    is_dark=True,
    bg="#151218",
    surface="#1e1a23",
    surface_raised="#27222d",
    surface_overlay="#322c39",
    border="#332d3a",
    border_strong="#544a5e",
    text="#e9e4ec",
    text_muted="#b7adbf",
    text_subtle="#9e93a8",
    text_disabled="#665c6f",
    accent="#d5a6de",
    accent_hover="#e0bbe7",
    accent_pressed="#bf8cc9",
    accent_soft=_rgba("#d5a6de", 0.15),
    on_accent="#1e0f22",
    accent_inverse="#7c3b8b",
    success="#79cfa4",
    warning="#e8bd72",
    danger="#f38d8b",
    info="#92b9f2",
    selection=_rgba("#d5a6de", 0.3),
    on_selection="#e9e4ec",
)

LIGHT: Final = Palette(
    name="light",
    label="Daylight",
    is_dark=False,
    bg="#eff1f3",
    surface="#fafbfc",
    surface_raised="#ffffff",
    surface_overlay="#e4e7eb",
    border="#d8dce2",
    border_strong="#a4acb8",
    text="#1c1f24",
    text_muted="#4c5563",
    text_subtle="#5d6673",
    text_disabled="#9aa2ae",
    accent="#8f5600",
    accent_hover="#a56605",
    accent_pressed="#774700",
    accent_soft=_rgba("#8f5600", 0.11),
    on_accent="#ffffff",
    accent_inverse="#f0b04a",
    success="#0e6e49",
    warning="#875200",
    danger="#b23220",
    info="#1a5cb0",
    selection=_rgba("#8f5600", 0.2),
    on_selection="#1c1f24",
)

PAPER: Final = Palette(
    name="paper",
    label="Paper",
    is_dark=False,
    bg="#e6e7e2",
    surface="#f1f2ee",
    surface_raised="#f8f9f6",
    surface_overlay="#d9dbd4",
    border="#cdd0c8",
    border_strong="#9aa096",
    text="#23272a",
    text_muted="#4b5352",
    text_subtle="#586060",
    text_disabled="#949b95",
    accent="#1d6467",
    accent_hover="#26767a",
    accent_pressed="#154f52",
    accent_soft=_rgba("#1d6467", 0.11),
    on_accent="#ffffff",
    accent_inverse="#86c5c6",
    success="#22683f",
    warning="#7b5200",
    danger="#a63a2b",
    info="#2b5c96",
    selection=_rgba("#1d6467", 0.2),
    on_selection="#23272a",
)

CONTRAST: Final = Palette(
    name="contrast",
    label="High contrast",
    is_dark=True,
    bg="#000000",
    surface="#0a0a0a",
    surface_raised="#161616",
    surface_overlay="#2a2a2a",
    border="#7a7a7a",
    border_strong="#b8b8b8",
    text="#ffffff",
    text_muted="#f0f0f0",
    text_subtle="#d6d6d6",
    text_disabled="#8f8f8f",
    accent="#ffd83d",
    accent_hover="#ffe57a",
    accent_pressed="#e6bd1a",
    accent_soft=_rgba("#ffd83d", 0.22),
    on_accent="#000000",
    accent_inverse="#6b5200",
    success="#6dffb0",
    warning="#ffd83d",
    danger="#ff9a8a",
    info="#9ccfff",
    selection=_rgba("#ffd83d", 0.3),
    on_selection="#ffffff",
)

#: Every selectable palette, in the order the picker shows them. The keys are the
#: values stored in ``Settings.ui_theme``, so renaming one orphans saved settings.
THEMES: Final[dict[str, Palette]] = {
    palette.name: palette for palette in (DARK, MIDNIGHT, MOSS, PLUM, LIGHT, PAPER, CONTRAST)
}


def palette_for(ui_theme: str, system_prefers_dark: bool = True) -> Palette:
    """Resolve a settings value to a palette. ``system`` follows the desktop."""
    if ui_theme in THEMES:
        return THEMES[ui_theme]
    return DARK if system_prefers_dark else LIGHT


@dataclass(frozen=True)
class Spacing:
    """A 4-point spacing scale. Nothing in the UI uses a value outside it."""

    xxs: int = 2
    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 24
    xxl: int = 32


@dataclass(frozen=True)
class Radii:
    sm: int = 6
    md: int = 10
    lg: int = 14
    xl: int = 20
    pill: int = 999


@dataclass(frozen=True)
class TypeScale:
    """Font sizes in logical pixels, roughly a 1.2 ratio."""

    caption: int = 12
    small: int = 13
    body: int = 14
    body_large: int = 15
    title: int = 17
    heading: int = 22

    weight_medium: int = 500
    weight_semibold: int = 600


@dataclass(frozen=True)
class Motion:
    """Animation durations in milliseconds."""

    fast: int = 130
    base: int = 200
    slow: int = 320
    #: Long enough to notice, short enough not to wait for.
    toast: int = 4000


SPACE: Final = Spacing()
RADIUS: Final = Radii()
TYPE: Final = TypeScale()
MOTION: Final = Motion()

#: Minimum interactive size. Anything a finger or a hurried hand has to hit is
#: at least this tall.
MIN_HIT_TARGET: Final = 32
MIN_TOUCH_TARGET: Final = 44

#: The UI font stack, in preference order. Resolved at runtime against the
#: fonts actually installed.
UI_FONT_CANDIDATES: Final = (
    "Inter",
    "Segoe UI Variable Text",
    "Segoe UI",
    "SF Pro Text",
    "Ubuntu",
    "Noto Sans",
    "DejaVu Sans",
)

MONO_FONT_CANDIDATES: Final = (
    "JetBrains Mono",
    "Cascadia Mono",
    "Consolas",
    "SF Mono",
    "DejaVu Sans Mono",
    "Menlo",
)
