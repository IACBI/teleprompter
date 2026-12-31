"""Allows ``python -m teleprompter``."""

import sys

# Absolute, because PyInstaller runs this file on its own, outside the package.
from teleprompter.app import main

if __name__ == "__main__":
    sys.exit(main())
