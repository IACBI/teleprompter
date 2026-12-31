"""Finding a usable font among the ones that are installed."""

from __future__ import annotations

from PySide6.QtGui import QFontDatabase

#: Fonts that contain the script capitals the author's name is written in.
SIGNATURE_FONT_CANDIDATES = (
    "Segoe UI Symbol",
    "Cambria Math",
    "STIX Two Math",
    "Noto Sans Math",
    "DejaVu Math TeX Gyre",
)


def first_available_font(candidates: tuple[str, ...], fallback: str) -> str:
    """The first of ``candidates`` that is installed, or ``fallback``."""
    installed = set(QFontDatabase.families())
    return next((name for name in candidates if name in installed), fallback)
