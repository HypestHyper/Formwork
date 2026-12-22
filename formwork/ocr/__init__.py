"""OCR: turn scanned images and PDFs into searchable text. Depends on core only."""

from .backend import OcrBackend, OcrError, OcrWord, TesseractCli, parse_tsv
from .pipeline import OcrOutcome, SCAN_MIMES, ocr_document

__all__ = ["OcrBackend", "OcrError", "OcrWord", "TesseractCli", "parse_tsv", "OcrOutcome", "SCAN_MIMES", "ocr_document"]
