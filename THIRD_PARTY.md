# Third-party assets

Formwork itself is licensed under the GNU General Public License v3.0 or later (`LICENSE`).

| Asset | Source | License | File |
| --- | --- | --- | --- |
| Google Sans Flex (interface text) | [Google Fonts](https://fonts.google.com/specimen/Google+Sans+Flex) | SIL Open Font License 1.1 | `formwork/ui/data/fonts/OFL-GoogleSansFlex.txt` |
| Material Symbols Rounded (icons, subset to the icons used; rebuild with `tools/subset-icons.py`) | [Google](https://github.com/google/material-design-icons) | Apache 2.0 | `formwork/ui/data/fonts/LICENSE-MaterialSymbols.txt` |
| Noto Sans 2.015, regular/bold/italic (what exact copies are measured with, and printed in) | [notofonts](https://github.com/notofonts/latin-greek-cyrillic), copied from Arch `noto-fonts` | SIL Open Font License 1.1 | `formwork/ui/data/fonts/OFL-NotoSans.txt` |
| M3 Expressive palette and motion method, adapted from the author's AppEntries app | [AppEntries](https://github.com/HypestHyper/AppEntries) | same author | `formwork/ui/theme.py`, `formwork/ui/motion.py` |

Runtime dependencies: GTK 4, Libadwaita, PyGObject, poppler-glib, pycairo, librsvg (system packages); WeasyPrint
(BSD) for PDF output; pypdf (BSD) for the PDF editor; Pillow (HPND) for importing forms from pictures; Tesseract
(Apache 2.0, called as a program) for OCR. Exact Python versions: `uv.lock` / `packaging/requirements.txt`.
Development only: pytest, fontTools, GNU gettext tools (`tools/translations.py`).

The Flatpak (`packaging/flatpak/`) builds and bundles, besides the Python packages above:

| Component | Version | License |
| --- | --- | --- |
| [Poppler](https://poppler.freedesktop.org) (GLib bindings only) | 26.12.0 | GPL-2.0-or-later |
| [Leptonica](http://www.leptonica.org) | 1.87.0 | BSD-2-Clause |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | 5.5.5 | Apache 2.0 |
| English OCR data from [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) | commit `87416418` | Apache 2.0 |

Colour values of the optional palettes (`formwork/ui/theme.py`, only the hex values, no code), checked 2026-12-22.
All are permissive and compatible with Formwork's GPL-3.0-or-later:

| Palette | Source | License |
| --- | --- | --- |
| Catppuccin | [catppuccin/palette](https://github.com/catppuccin/palette) | MIT |
| Gruvbox | [morhetz/gruvbox](https://github.com/morhetz/gruvbox) (licence stated in its README) | MIT/X11 |
| Nord | [nordtheme/nord](https://github.com/nordtheme/nord) | MIT |
| Rosé Pine | [rose-pine/palette](https://github.com/rose-pine/palette) | MIT |
| Tokyo Night (dark "Night", light "Day") | [folke/tokyonight.nvim](https://github.com/folke/tokyonight.nvim); original scheme [enkia/tokyo-night-vscode-theme](https://github.com/enkia/tokyo-night-vscode-theme) (MIT) | Apache 2.0 |
| Everforest | [sainnhe/everforest](https://github.com/sainnhe/everforest) | MIT |
| Solarized | [altercation/solarized](https://github.com/altercation/solarized) | MIT |
