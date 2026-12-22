#!/usr/bin/env python3
"""Run the form importer on a picture and show what it found.

    tools/import-debug.py form.jpg [--langs ron+eng] [--out /tmp/overlay.png]

Prints the blocks it built and writes an overlay image: blue = detected rules, green = table cells,
orange = words (red if unsure). Use it to see why a form came out wrong, and to share a failing case.
"""
import argparse
import io
import mimetypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402

from formwork.importer import import_form, lines, tables  # noqa: E402
from formwork.importer.image import load_bitmap  # noqa: E402
from formwork.ocr import OcrError, TesseractCli  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("picture")
    ap.add_argument("--langs", default="ron+eng")
    ap.add_argument("--out", default="import-overlay.png")
    a = ap.parse_args()
    data = Path(a.picture).read_bytes()
    mime = mimetypes.guess_type(a.picture)[0] or "image/png"
    backend = TesseractCli()
    try:
        res = import_form(data, mime, backend, a.langs, name=Path(a.picture).stem, progress=lambda m: print("·", m))
    except OcrError as e:
        print("Can't import:", e)
        return 1
    bm = load_bitmap(data, mime)
    h, v = lines.horizontal(bm), lines.vertical(bm)
    grids = tables.find_tables(h, v)
    img = Image.open(io.BytesIO(bm.png)).convert("RGB")
    d = ImageDraw.Draw(img)
    for x1, y1, x2, y2 in lines.line_rects(h, v):
        d.rectangle((x1, y1, x2, y2), outline=(40, 90, 255), width=2)
    for g in grids:
        for c in g.cells:
            d.rectangle(c.box, outline=(0, 170, 60), width=3)
    words = backend.recognize_words(bm.png, backend.pick_languages(a.langs))
    for w in words:
        d.rectangle((w.x, w.y, w.x + w.w, w.y + w.h), outline=(255, 140, 0) if w.conf >= 55 else (230, 0, 0), width=1)
    img.save(a.out)
    print(f"\n{res.tables} tables, {res.words} words, skew {bm.skew_deg:+.1f}°  ->  {a.out}\n")
    for note in res.notes:
        print("note:", note)
    print()
    for b in res.document.blocks():
        extra = ""
        if b.type == "table":
            extra = f"  {len(b.columns)} cols x {len(b.rows)} rows, spans={b.spans}, totals={b.totals}, columns={[c.name for c in b.columns]}"
        print(f"{b.type:10} {getattr(b, 'text', getattr(b, 'label', ''))!r}{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
