"""Register the bundled fonts with fontconfig, for this process only."""

from __future__ import annotations

import ctypes
import ctypes.util
import glob
import json
import os

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
FONT_DIR = os.path.join(DATA_DIR, "fonts")

with open(os.path.join(DATA_DIR, "icons.json"), encoding="utf-8") as _f:
    ICON_CODEPOINTS: dict[str, int] = json.load(_f)


def register() -> int:
    """Add every bundled .ttf to fontconfig. Returns how many were added."""
    name = ctypes.util.find_library("fontconfig") or "libfontconfig.so.1"
    try:
        fc = ctypes.CDLL(name)
    except OSError:
        return 0
    fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    fc.FcConfigAppFontAddFile.restype = ctypes.c_int
    return sum(bool(fc.FcConfigAppFontAddFile(None, p.encode())) for p in sorted(glob.glob(os.path.join(FONT_DIR, "*.ttf"))))
