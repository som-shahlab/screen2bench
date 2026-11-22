"""A TrueType font for synthetic test images on any OS: $TEST_FONT if set, else Helvetica (macOS), DejaVu Sans or
Liberation Sans (Linux, as on the CI runner), else Pillow's bundled font."""
from __future__ import annotations

import os

from PIL import ImageFont

CANDIDATES = ("/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")


def font(size: int) -> ImageFont.FreeTypeFont:
    for p in ([os.environ["TEST_FONT"]] if os.environ.get("TEST_FONT") else []) + list(CANDIDATES):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)
