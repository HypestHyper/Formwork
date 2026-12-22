#!/usr/bin/env python3
"""Rebuild the bundled icon font from the upstream Material Symbols Rounded variable font.

Usage: tools/subset-icons.py --symbols "MaterialSymbolsRounded[FILL,GRAD,opsz,wght].ttf"
Writes formwork/ui/data/fonts/MaterialSymbolsRounded.ttf and formwork/ui/data/icons.json.
Needs fontTools (development only).
"""
import argparse
import json
import os
import sys

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "formwork", "ui", "data")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", required=True)
    args = ap.parse_args()
    with open(os.path.join(DATA, "icon-names.txt"), encoding="utf-8") as f:
        names = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    font = TTFont(args.symbols)
    by_glyph: dict[str, int] = {}
    for cp, glyph in font.getBestCmap().items():
        by_glyph.setdefault(glyph, cp)
    missing = [n for n in names if n not in by_glyph]
    if missing:
        sys.exit("Unknown icon names: " + ", ".join(missing))
    font = instancer.instantiateVariableFont(font, {"GRAD": 0})  # keep FILL, wght, opsz
    opts = subset.Options()
    opts.layout_features = []
    opts.notdef_outline = True
    opts.name_IDs = ["*"]
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=[by_glyph[n] for n in names])
    sub.subset(font)
    font.flavor = None
    font.save(os.path.join(DATA, "fonts", "MaterialSymbolsRounded.ttf"))
    with open(os.path.join(DATA, "icons.json"), "w", encoding="utf-8") as f:
        json.dump({n: by_glyph[n] for n in names}, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"{len(names)} icons")


if __name__ == "__main__":
    main()
