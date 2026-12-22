# Inspiration and sources

Everything Formwork borrows from: code we adapted, data we download, designs we followed, ideas we reimplemented.
**Keep this file current:** whenever we adopt something from another project, add a row here (what, where it lives
in our code, licence, and how it is used). Licences are those stated by each project; check them again before packaging.

## Code adapted from the author's own apps
| Project | What we took | Where in Formwork |
| --- | --- | --- |
| [HypestHyper/AppEntries](https://github.com/HypestHyper/AppEntries) | Material 3 Expressive palette generated from a seed colour; motion tokens (spring curves as CSS); bundled-font registration; icon-font subsetting approach; stylesheet structure (pills that square off when pressed); named colour schemes (`PRESETS`), Compact/Default/Large size steps and Reduce motion | `ui/theme.py`, `ui/motion.py`, `ui/fonts.py`, `tools/subset-icons.py`, `ui/style.py` |
| [HypestHyper/Iridia-LED](https://github.com/HypestHyper/Iridia-LED) | Design language reference (Material 3 Expressive on GTK 4) | overall look |
| [HypestHyper/Tiny-4-Lite-control](https://github.com/HypestHyper/Tiny-4-Lite-control) | Design language reference; font and icon asset layout | overall look |

## Design references
| Source | What we followed |
| --- | --- |
| Material 3 Expressive guidelines (m3.material.io) | type scale, shape scale, colour roles, motion springs, containment, nested-corner rule |
| Adobe Acrobat | PDF editor layout: tool tabs (Comment, Fill & Sign, Pages, Protect), All tools pane, stamps, redaction |
| Microsoft Word / Office | page view on a sheet of paper; ribbon with captioned groups and a contextual Format group; Insert > Table size grid; right-click insert; merge/split cells; Shift+click cell ranges |
| [Paperwork](https://openpaper.work) | the name we deliberately did **not** use; its stack (Tesseract, no SANE/scikit-learn) was the starting reference |

## Fonts and icons
| Asset | Source | Licence |
| --- | --- | --- |
| Google Sans Flex | [Google Fonts](https://fonts.google.com/specimen/Google+Sans+Flex) | SIL OFL 1.1 |
| Material Symbols Rounded (subset) | [google/material-design-icons](https://github.com/google/material-design-icons) | Apache 2.0 |

## Libraries and tools we depend on
| Project | Use | Licence |
| --- | --- | --- |
| GTK 4, Libadwaita, PyGObject | UI | LGPL |
| [WeasyPrint](https://github.com/Kozea/WeasyPrint) | HTML/CSS to PDF | BSD |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | OCR (called as a command-line tool) | Apache 2.0 |
| Poppler (poppler-glib), pycairo | rasterizing PDFs for preview, OCR and printing | GPL / MPL |
| [Pillow](https://github.com/python-pillow/Pillow) | optional: picture import (deskew, thresholding) | HPND |
| SQLite FTS5 | search | public domain |
| [pypdf](https://github.com/py-pdf/pypdf) | PDF editor: saving marks, forms, page order, passwords (`render/pdfout.py`) | BSD |
| GNU gettext tools (xgettext, msgmerge, msgfmt) | building the translations (`tools/translations.py`); development only | GPL |

## Data we download for the user (never bundled)
| Source | What | How it is pinned |
| --- | --- | --- |
| [tesseract-ocr/tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) | OCR language data (`ocr/tessdata.py`) | commit `87416418…` + SHA-256 per file; Apache 2.0 |
| [LibreOffice/dictionaries](https://github.com/LibreOffice/dictionaries) | all 98 Hunspell spelling dictionaries, downloaded on request (`spelling/store.py`, catalog in `spelling/data/catalog.json`, rebuilt with `tools/build-dictionary-catalog.py`) | commit `79195b01…`; each file verified against its git blob SHA-1 from that commit's tree; licences differ per dictionary (ro_RO: GPL 2.0 / LGPL 2.1 / MPL 1.1; see each dictionary's README in that repo) |
| Hunspell dictionaries already on the system (`/usr/share/hunspell`, `/usr/share/myspell`) | used in place, never copied | whatever the distribution ships |

## Algorithms and ideas reimplemented (no code copied)
| Idea | From | Our version |
| --- | --- | --- |
| Hunspell affix rules (prefix/suffix stripping with conditions) | [Hunspell](https://github.com/hunspell/hunspell) format description | `spelling/hunspell.py`, a small reader; no compounds |
| Text-line and table detection by projection profiles / ruled-line runs | classic document-analysis technique (as in OCR pre-processing) | `importer/lines.py`, `importer/tables.py` (byte-level regexes, no OpenCV) |
| Otsu thresholding, skew estimation by row-variance | Otsu (1979); projection-profile deskew | `importer/image.py` |
| Spreadsheet formulas | Excel function names and semantics (SUM, IF, ...) | own evaluator in `core/formulas.py` (no `formulas` library) |

- **tesseract-ocr/tessdata_best** (Apache-2.0): the "Best" language files, downloaded on request, pinned to commit
  `e12c65a915945e4c28e237a9b52bc4a8f39a0cec` with SHA-256 checksums (`formwork/ocr/tessdata.py`).
- **Paper standards** (facts, no code): ISO 838 (two-hole punching) and the four-hole "888" extension, the North
  American three-hole custom, DIN 5008 fold-mark heights (`formwork/core/binding.py`).

## System libraries and data added later
- librsvg (`Rsvg` typelib, LGPL-2.1+): SVG drawing for real-size printing (`render/poster.py`). System library, not bundled.
- Noto Sans advance widths (OFL 1.1): table of letter widths used to fit imported text (`importer/exact.py`).
- Flatpak bundles Poppler 26.12.0, Leptonica 1.87.0, Tesseract 5.5.5 and English tessdata_fast (versions and
  SHA-256 pinned in `packaging/flatpak/io.github.HypestHyper.Formwork.yml`); see THIRD_PARTY.md.
