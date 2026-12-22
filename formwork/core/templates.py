"""Ready-made page templates. A template is a Letterhead: header, footer, margins, numbering, binding."""

from __future__ import annotations

from collections.abc import Callable

from .model import Letterhead
from .text import N_

PREFIX = "builtin-"

_ORG = {"org_name": N_("Your organisation"), "org_lines": [N_("Street and number, town"), N_("Phone · e-mail")]}

# key -> (name, what it is for, Letterhead fields)
BUILTIN: dict[str, tuple[str, str, dict]] = {
    "numbered": (N_("Plain, page numbers"), N_("Clean pages with numbers at the bottom"), {"page_numbers": "bottom-center"}),
    "letterhead": (N_("Letterhead"), N_("Your name and address on top, a footer below"),
                   {**_ORG, "footer": N_("Registration number · bank account"), "page_numbers": "bottom-right"}),
    "binder2": (N_("Ring binder, 2 holes"), N_("Room on the left for a European punch"),
                {"binding": "holes2", "page_numbers": "bottom-right"}),
    "binder4": (N_("Ring binder, 4 holes"), N_("For four-ring binders"), {"binding": "holes4", "page_numbers": "bottom-right"}),
    "binder3": (N_("Ring binder, 3 holes (US)"), N_("For North American binders"), {"binding": "holes3", "page_numbers": "bottom-right"}),
    "stapled": (N_("Stapled report"), N_("One staple top left, numbers top right"), {"staple": "staple", "page_numbers": "top-right"}),
    "folded": (N_("Folded-corner report"), N_("Fold the corner over, then staple"), {"staple": "fold-corner", "page_numbers": "bottom-right"}),
    "folded-binder": (N_("Folded corner and binder"), N_("Stapled corner, plus two holes for a binder"),
                      {"staple": "fold-corner", "binding": "holes2", "page_numbers": "bottom-right"}),
    "cover": (N_("Report with a cover"), N_("The first page has no number"), {"page_numbers": "bottom-center", "number_from": 2}),
    "envelope": (N_("Window-envelope letter"), N_("Fold marks for a DL window envelope"),
                 {**_ORG, "fold": "din-b", "print_fold": True, "margins_mm": (15.0, 15.0, 15.0, 25.0)}),
    "spiral": (N_("Spiral-bound handout"), N_("Wider left side for a comb or spiral"), {"binding": "spiral", "page_numbers": "bottom-right"}),
}


def builtin(key: str, translate: Callable[[str], str] = N_) -> Letterhead:
    """A fresh copy of a ready-made template, with a stable id so that using it twice stores it once. `translate`
    puts its name and sample text in the interface's language."""
    name, _about, fields = BUILTIN[key]
    fields = {k: translate(v) if k in ("org_name", "footer") else [translate(x) for x in v] if k == "org_lines" else v
              for k, v in fields.items()}
    return Letterhead(name=translate(name), id=PREFIX + key, **fields)
