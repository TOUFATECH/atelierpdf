"""Text widths for Arial / Times New Roman / Courier New.

The Word files we write must look right even in viewers that ignore tab stops (phone previews).
Fill-in dots and wide gaps are therefore written as real characters, and to know how many are
needed we must measure text ourselves. The Liberation fonts have the same advance widths as
Arial, Times New Roman and Courier New, so they are used when installed; otherwise average
widths are good enough.
"""
from __future__ import annotations

import functools
import os
import subprocess
from typing import Optional

from PIL import ImageFont

_UNITS = 2048
_FC_NAMES = {"sans": "Liberation Sans", "serif": "Liberation Serif", "mono": "Liberation Mono"}
_FALLBACK_DIRS = (
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/liberation2",
    "/usr/share/fonts/liberation",
    "/usr/share/fonts/liberation-sans",
)
_FILES = {
    ("sans", False, False): "LiberationSans-Regular.ttf",
    ("sans", True, False): "LiberationSans-Bold.ttf",
    ("sans", False, True): "LiberationSans-Italic.ttf",
    ("sans", True, True): "LiberationSans-BoldItalic.ttf",
    ("serif", False, False): "LiberationSerif-Regular.ttf",
    ("serif", True, False): "LiberationSerif-Bold.ttf",
    ("serif", False, True): "LiberationSerif-Italic.ttf",
    ("serif", True, True): "LiberationSerif-BoldItalic.ttf",
    ("mono", False, False): "LiberationMono-Regular.ttf",
    ("mono", True, False): "LiberationMono-Bold.ttf",
    ("mono", False, True): "LiberationMono-Italic.ttf",
    ("mono", True, True): "LiberationMono-BoldItalic.ttf",
}
# average advance width (em) when no font file can be found
_AVERAGE = {"sans": 0.5, "serif": 0.45, "mono": 0.6}
_AVERAGE_BOLD = {"sans": 0.54, "serif": 0.48, "mono": 0.6}


@functools.lru_cache(maxsize=None)
def _font(family: str, bold: bool, italic: bool) -> Optional[ImageFont.FreeTypeFont]:
    name = _FILES.get((family, bold, italic)) or _FILES[("sans", bold, italic)]
    for d in _FALLBACK_DIRS:
        path = os.path.join(d, name)
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, _UNITS)
            except OSError:
                pass
    try:
        style = ("Bold " if bold else "") + ("Italic" if italic else "")
        pattern = _FC_NAMES.get(family, "Liberation Sans") + (":" + style.strip() if style.strip() else "")
        out = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True, timeout=5).stdout.strip()
        if out and os.path.exists(out) and "iberation" in out:
            return ImageFont.truetype(out, _UNITS)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def text_width(text: str, size: float, family: str = "sans", bold: bool = False, italic: bool = False) -> float:
    """Width of `text` in points."""
    if not text:
        return 0.0
    font = _font(family if family in _FC_NAMES else "sans", bool(bold), bool(italic))
    if font is None:
        avg = (_AVERAGE_BOLD if bold else _AVERAGE).get(family, 0.5)
        return len(text) * avg * size
    return font.getlength(text) / _UNITS * size
