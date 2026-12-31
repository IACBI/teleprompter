"""What to say when an optional package is missing."""

from __future__ import annotations

import sys


def missing_package(feature: str, packages: str) -> str:
    """Explain how to get ``feature``, which reads like "Voice detection is"."""
    if getattr(sys, "frozen", False):
        # There is no pip inside the packaged executable.
        return (
            f"{feature} not included in the Windows download.\n\n"
            "Installing TelePrompter with Python adds it; the README explains how."
        )
    return f"{feature} not installed.\n\nInstall it with:  pip install {packages}"
