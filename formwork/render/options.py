"""What to leave out (or add) when exporting or printing. The document itself is never changed."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.model import Document, Letterhead


@dataclass
class ExportOptions:
    template: bool = True            # the template's header, footer, logo, lines
    numbers: bool = True             # page numbers
    photos: bool = True
    signatures: bool = True
    marks: bool | None = None        # hole, staple and fold marks; None = as the template says
    outlines: bool | None = None     # the lines around text shapes; None = as each shape says
    pages: tuple[int, ...] | None = None  # sheet numbers to keep (1 = first); None = all
    fillable: bool = False           # fields and empty cells become PDF form fields to fill on a computer

    def apply(self, doc: Document, letterhead: Letterhead | None) -> tuple[Document, Letterhead | None]:
        """Copies of the document and template with the switched-off things removed."""
        doc = Document.from_dict(doc.to_dict())
        keep = {"signature": self.signatures, "photo": self.photos}
        doc.pictures = [p for p in doc.pictures if keep[p["role"]]]
        if not self.signatures:  # signatures held inside blocks too
            for block in doc.blocks():
                if hasattr(block, "drawings"):
                    block.drawings = []
                if block.type == "exact":
                    block.items = [i for i in block.items if not (i["kind"] == "image" and i.get("drawing"))]
        if letterhead is not None:
            letterhead = Letterhead.from_dict(letterhead.to_dict())
            letterhead.elements = [e for e in letterhead.elements
                                   if (self.numbers if e["kind"] == "number" else self.template)]
            if self.marks is not None:
                letterhead.print_binding = letterhead.print_fold = self.marks
        if not self.numbers:
            doc.layout.number = None
        if self.outlines is not None:
            for entry in doc.layout.pages.values():
                for frame in entry.get("frames", []):
                    frame["outline"] = self.outlines
        return doc, letterhead
