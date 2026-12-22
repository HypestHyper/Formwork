"""Load a picture, straighten it and find where the ink is. Needs Pillow (optional dependency)."""

from __future__ import annotations

import io
from dataclasses import dataclass

from ..ocr.backend import OcrError

WORK_WIDTH = 1700  # px: about 200 dpi for an A4 page; lines and OCR share this coordinate system
MAX_SKEW_DEG = 4.0


@dataclass
class Bitmap:
    width: int
    height: int
    ink: bytes        # one byte per pixel: 0 = ink, 255 = paper
    png: bytes        # the straightened grey image, for OCR
    skew_deg: float = 0.0
    line_ink: bytes = b""  # like `ink` but a looser threshold, so faint pencil/printer rules still count


def _pil():
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise OcrError("Importing a form from a picture needs Pillow (python-pillow).") from None
    return Image, ImageOps


def otsu(histogram: list[int]) -> int:
    total = sum(histogram)
    sum_all = sum(i * n for i, n in enumerate(histogram))
    sum_b = w_b = 0
    best, first, last = -1.0, 128, 128
    for t in range(256):
        w_b += histogram[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * histogram[t]
        m_b, m_f = sum_b / w_b, (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, first, last = between, t, t
        elif between == best:
            last = t
    # a picture that is only black and white scores the same for every level in between: take the middle one
    # (the first would be 0, and then nothing counts as ink)
    return (first + last) // 2


def estimate_skew(gray, work: int = 520) -> float:
    """Angle (degrees, + = counter-clockwise) that makes text lines horizontal, from row-ink variance."""
    Image, _ = _pil()
    small = gray.resize((work, max(1, round(gray.height * work / gray.width))))
    t = otsu(small.histogram())
    ink = small.point(lambda p: 255 if p < t else 0)
    best_angle, best_score = 0.0, -1.0
    steps = int(MAX_SKEW_DEG * 4)
    for k in range(-steps, steps + 1):
        angle = k / 4
        rot = ink.rotate(angle, resample=Image.BILINEAR, fillcolor=0)
        rows = rot.resize((1, rot.height), Image.BOX).tobytes()  # mean ink per row
        mean = sum(rows) / len(rows)
        score = sum((r - mean) ** 2 for r in rows)
        if score > best_score:
            best_angle, best_score = angle, score
    return best_angle


def load_bitmap(data: bytes, mime: str, page: int = 0) -> Bitmap:
    Image, ImageOps = _pil()
    if mime == "application/pdf":
        from ..ocr.pdfpages import PdfPages

        pdf = PdfPages(data)
        if page >= len(pdf):
            raise OcrError("That PDF has no such page.")
        data = pdf.png(page, dpi=200)
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)  # phone photos carry their rotation in metadata
        img.load()
    except Exception as e:  # noqa: BLE001 - Pillow raises many types for bad files
        raise OcrError(f"Can't read that picture: {e}") from None
    gray = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    if gray.width != WORK_WIDTH:
        gray = gray.resize((WORK_WIDTH, max(1, round(gray.height * WORK_WIDTH / gray.width))), Image.LANCZOS)
    skew = estimate_skew(gray)
    if abs(skew) >= 0.25:
        gray = gray.rotate(skew, resample=Image.BICUBIC, fillcolor=255, expand=False)
    t = otsu(gray.histogram())
    ink = gray.point(lambda p: 0 if p < t else 255)
    loose = min(t + 45, 225)  # thin grey table borders in photos and screenshots are often lighter than the text
    line_ink = gray.point(lambda p: 0 if p < loose else 255)
    out = io.BytesIO()
    gray.save(out, "PNG")
    return Bitmap(gray.width, gray.height, ink.tobytes(), out.getvalue(), skew, line_ink.tobytes())


def mask_lines(bitmap: Bitmap, rects: list[tuple[int, int, int, int]], pad: int = 2) -> bytes:
    """The grey image as PNG with the given line rectangles painted white, so OCR isn't confused by rules."""
    Image, _ = _pil()
    from PIL import ImageDraw

    img = Image.open(io.BytesIO(bitmap.png)).convert("L")
    draw = ImageDraw.Draw(img)
    for x1, y1, x2, y2 in rects:
        draw.rectangle((x1 - pad, y1 - pad, x2 + pad, y2 + pad), fill=255)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
