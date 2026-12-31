"""Guards on the visual design.

Contrast is measured rather than judged by eye, so a colour that looks fine on
one monitor cannot slip through. Nothing here needs Qt.
"""

from __future__ import annotations

import pytest

from teleprompter.core.settings import PROMPTER_THEMES, UI_THEMES, Settings
from teleprompter.theme.contrast import (
    AA_TEXT,
    contrast_ratio,
    distance,
    ensure_contrast,
)
from teleprompter.theme.tokens import THEMES

SURFACES = ("bg", "surface", "surface_raised", "surface_overlay")
TEXT_ROLES = ("text", "text_muted", "text_subtle")
MEANINGS = ("accent", "success", "warning", "danger", "info")

palettes = pytest.mark.parametrize("palette", THEMES.values(), ids=THEMES.keys())


# ── Colour maths ──────────────────────────────────────────────────────────────
def test_contrast_matches_the_published_wcag_values():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
    assert contrast_ratio("#123456", "#123456") == pytest.approx(1.0)


def test_a_readable_colour_is_left_alone():
    assert ensure_contrast("#f0b04a", "#000000") == "#f0b04a"


@pytest.mark.parametrize("background", ["#000000", "#ffffff", "#808080", "#f0b04a"])
def test_an_unreadable_colour_is_corrected(background):
    assert contrast_ratio(ensure_contrast(background, background), background) >= AA_TEXT


# ── Palettes ──────────────────────────────────────────────────────────────────
def test_every_saved_theme_name_has_a_palette():
    assert set(UI_THEMES) == set(THEMES) | {"system"}


@palettes
def test_text_and_status_colours_are_readable_on_every_surface(palette):
    failures = [
        (role, surface, round(ratio, 2))
        for role in TEXT_ROLES + MEANINGS
        for surface in SURFACES
        if (ratio := contrast_ratio(getattr(palette, role), getattr(palette, surface))) < AA_TEXT
    ]
    assert failures == []


@palettes
def test_button_text_is_readable_in_every_state(palette):
    for state in ("accent", "accent_hover", "accent_pressed"):
        assert contrast_ratio(palette.on_accent, getattr(palette, state)) >= AA_TEXT, state


def test_the_palettes_can_be_told_apart():
    accents = [(p.is_dark, p.accent) for p in THEMES.values()]
    for index, (dark, accent) in enumerate(accents):
        for other_dark, other in accents[index + 1 :]:
            assert dark != other_dark or distance(accent, other) > 60


@palettes
@pytest.mark.parametrize("preset", PROMPTER_THEMES.values(), ids=PROMPTER_THEMES.keys())
def test_the_prompter_accent_reads_on_every_preset(palette, preset):
    accent = palette.accent_on(preset["bg_color"])
    assert contrast_ratio(accent, preset["bg_color"]) >= AA_TEXT


@pytest.mark.parametrize("name", ["light", "paper"])
def test_a_light_panel_still_gives_a_dark_prompter_a_bright_accent(name):
    """Stretching a dark accent just far enough to pass leaves it muddy."""
    assert contrast_ratio(THEMES[name].accent_on("#000000"), "#000000") >= 7.0


@pytest.mark.parametrize("preset", PROMPTER_THEMES.values(), ids=PROMPTER_THEMES.keys())
def test_presets_are_valid_settings_and_comfortable_to_read(preset):
    settings = Settings().evolve(**preset)
    for key, value in preset.items():
        assert getattr(settings, key) == value
    assert contrast_ratio(preset["text_color"], preset["bg_color"]) >= 7.0


def test_reduced_motion_is_off_until_asked_for_and_survives_a_round_trip():
    assert Settings().reduce_motion is False
    assert Settings.from_dict(Settings(reduce_motion=True).to_dict()).reduce_motion is True
    assert Settings.from_dict({"reduce_motion": "yes"}).reduce_motion is False
