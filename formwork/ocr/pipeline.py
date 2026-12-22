"""Scan -> text. Images go straight to the backend; PDFs use their text layer when they
have one and are rasterized and recognized page by page when they don't."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import language
from .backend import OcrBackend, OcrError
from ..i18n import _

IMAGE_MIMES = ("image/png", "image/jpeg", "image/tiff", "image/bmp", "image/webp")
PDF_MIME = "application/pdf"
SCAN_MIMES = (*IMAGE_MIMES, PDF_MIME)
MIN_TEXT_LAYER = 20  # characters; below this a PDF page is treated as an image
MAX_PAGES = 200


@dataclass
class OcrOutcome:
    text: str
    pages: int
    languages: str  # languages used, e.g. "ron+eng"
    ocr_pages: int  # pages that needed recognition (the rest had a text layer)


def ocr_document(
    data: bytes,
    mime: str,
    backend: OcrBackend,
    wanted_langs: str = "ron+eng",
    progress: Callable[[int, int], None] | None = None,
    narrow: bool = False,
) -> OcrOutcome:
    """`progress(done, total)` is called after each page. With `narrow`, the first recognized page decides
    which one of the wanted languages the document is in (see `language`)."""
    if mime not in SCAN_MIMES:
        raise OcrError(_("Use an image (PNG, JPEG, TIFF, BMP, WebP) or a PDF."))
    if not backend.available():
        raise OcrError(_("Tesseract isn't installed. Install the `tesseract` package to read scans."))
    langs = backend.pick_languages(wanted_langs)

    def read(image: bytes) -> str:
        nonlocal langs, narrow
        text = backend.recognize(image, langs).strip()
        if narrow:
            narrow = False  # decide once per document
            allowed = langs.split("+")
            found = language.detect([text], allowed) if len(allowed) > 1 else None
            if found and language.narrowed(found, allowed) != langs:
                langs = language.narrowed(found, allowed)
                text = backend.recognize(image, langs).strip()
        return text

    if mime != PDF_MIME:
        text = read(data)
        if progress:
            progress(1, 1)
        return OcrOutcome(text, 1, langs, 1)

    from .pdfpages import PdfPages

    pdf = PdfPages(data)
    n = len(pdf)
    if n > MAX_PAGES:
        raise OcrError(_("That PDF has {n} pages; the limit is {MAX_PAGES}.").format(n=n, MAX_PAGES=MAX_PAGES))
    parts, ocr_pages = [], 0
    for i in range(n):
        layer = pdf.text(i)
        if len(layer) >= MIN_TEXT_LAYER:
            parts.append(layer)
        else:
            parts.append(read(pdf.png(i)))
            ocr_pages += 1
        if progress:
            progress(i + 1, n)
    return OcrOutcome("\n\n".join(p for p in parts if p), n, langs, ocr_pages)
