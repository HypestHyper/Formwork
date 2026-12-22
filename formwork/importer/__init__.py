"""Turn a picture or scan of a form into an editable document: text, fields, tables (with merged cells)."""

from .pipeline import ImportResult, import_form

__all__ = ["ImportResult", "import_form"]
