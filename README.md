<p align="center"><img alt="Formwork" src="data/icons/hicolor/scalable/apps/io.github.HypestHyper.Formwork.svg" width="128"></p>
<h1 align="center">Formwork</h1>
<p align="center">Build, fill, search and print standardized documents on Linux: forms, classroom tests, tables with
formulas, letterheads, and PDFs you need to fill in, sign or mark up.</p>
<p align="center">
  <img alt="Version 0.1.0" src="https://img.shields.io/badge/version-0.1.0-c2551f">
  <img alt="License GPL-3.0-or-later" src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue">
  <img alt="Platform Linux" src="https://img.shields.io/badge/platform-Linux-informational">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB">
  <img alt="GTK 4" src="https://img.shields.io/badge/GTK-4-4A86CF">
  <img alt="Libadwaita" src="https://img.shields.io/badge/Libadwaita-1-4A86CF">
  <img alt="Languages" src="https://img.shields.io/badge/languages-en%20·%20ro%20·%20fr%20·%20de%20·%20es-8f7ae0">
</p>
<p align="center">
  <a href="#installation">Install</a> · <a href="#features">Features</a> · <a href="#how-it-works">How it works</a> ·
  <a href="#keyboard-shortcuts">Shortcuts</a> · <a href="#files">Files</a>
</p>

---

> **AI disclosure:** This project was written almost entirely by an AI assistant (Claude), with direction and
> testing by the author. It has an automated test suite and has been tried on CachyOS with Hyprland, but not
> yet on every desktop, printer or scanner, so review the code before relying on it for anything important.

<p align="center">
  <img alt="A water meter form with a letterhead, a table that works out consumption and cost, and the print preview beside it" src="docs/screenshots/main-light.png">
</p>
<p align="center">
  <img alt="Table tools: computed cells selected, with the Table tab open" src="docs/screenshots/table.png" width="32%">
  <img alt="A newsletter page: text flows around a leaf picture and around a circle that holds its own text" src="docs/screenshots/shapes.png" width="32%">
  <img alt="The PDF editor with page thumbnails and its tools" src="docs/screenshots/pdf.png" width="32%">
</p>
<p align="center">
  <img alt="Export: the blank version of the form, with lines to write on" src="docs/screenshots/export.png" width="32%">
  <img alt="Home: new documents from templates, and recent files" src="docs/screenshots/home.png" width="32%">
  <img alt="The same form in the dark style" src="docs/screenshots/main-dark.png" width="32%">
</p>

## Features

**Documents**
- A Word-like page editor: headings, formatted text, lists, fill-in fields (text, numbers with units, dates
  and periods), signature lines, page breaks, page colour, borders and watermarks.
- Tables that calculate like a spreadsheet: `=[New index]-[Old index]`, SUM, AVG, MIN, MAX, COUNT, IF,
  totals, merged cells, number formats. Paste from a spreadsheet; save a table as Excel or CSV.
- Pictures and shapes anywhere on the page, with text wrapping around their real outline; shapes hold
  their own text.
- Drawn signatures, kept in the library and placed with one click.

**Printing**
- Every form prints two ways: **filled**, with values and totals, or **blank**, with lines to write on.
  Several copies fit on one sheet.
- Page templates: letterhead with logo, header and footer, page numbers, binder holes, staples, fold marks.
- A PDF that can be filled in on a computer, and posters printed at real size over several sheets.

**Paper and PDFs**
- Turn a photo or scan of a paper form into a document you can fill, as an exact copy or as flowing text.
- A PDF editor: fill forms, sign, comment, highlight, add text, reorder, rotate, crop and combine pages,
  redact, watermark, protect with a password, compress.
- Full-text search over everything, including scanned pages (OCR with Tesseract, languages downloaded
  from Preferences).

**Around it**
- Reusable blocks, tags and folders, find and replace, mail merge from a spreadsheet, numbered series.
- Spell checking with any of the 98 LibreOffice dictionaries, with one-click accent fixes.
- Interface in English, Română, Français, Deutsch and Español; follows the system's light or dark style.
- Screen readers and system checkers see the document text; everything works from the keyboard.

Everything is saved as you type, and a copy of the library is kept every day for two weeks. Nothing leaves
your computer: the only network use is downloading a dictionary or OCR language when you ask for one.

## Installation

**From the AUR** (Arch, CachyOS, Manjaro): once the package is published, `yay -S formwork` or any AUR
helper. Until then, build it from this repository:

```sh
git clone https://github.com/HypestHyper/Formwork.git
cd Formwork/packaging/aur
makepkg -si
```

**As a Flatpak**, on any distribution. It brings its own Poppler, Tesseract and English OCR data:

```sh
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51
flatpak-builder --user --install --force-clean build-dir packaging/flatpak/io.github.HypestHyper.Formwork.yml
flatpak run io.github.HypestHyper.Formwork
```

**With the installer**, on any distribution:

```sh
git clone https://github.com/HypestHyper/Formwork.git
cd Formwork
./install.sh
```

You need Python 3.11+, GTK 4, Libadwaita, PyGObject, pycairo and Poppler GLib; Tesseract is needed only to
read scans. The installer finds what's missing, shows the command for your package manager and asks before
running it (`--no-system` leaves system packages alone). Formwork goes into `~/.local/share/formwork-app`
with a launcher in your applications menu; nothing outside your home folder is touched besides those
packages. `./install.sh --uninstall` removes it and keeps your documents.

## How it works

A document is a tree of pages and blocks (text, fields, tables, signatures…), stored as data. The page
editor draws it at its real size; printing turns the same tree into HTML and CSS, which WeasyPrint makes
into a PDF, so what you see is what prints. Formulas run in Formwork's own small engine (no `eval`, so
shared templates are safe). Documents, blocks, templates and scans live in one SQLite file, searched with
its FTS5 index. Scans are read by the `tesseract` command, and the PDF editor writes its changes with
pypdf. Each kind of block is a plugin, so new ones can be added without touching the rest.

## Keyboard shortcuts

| Keys | What it does |
| --- | --- |
| Ctrl + N or Ctrl + T | New document |
| Ctrl + O | Open a PDF or a picture |
| Ctrl + S | Save now (everything is saved as you type anyway) |
| Ctrl + P | Export: PDF, print, blank or filled |
| Ctrl + F / Ctrl + H | Find; find and replace |
| Ctrl + Z / Ctrl + Shift + Z | Undo / redo |
| Ctrl + B / I / U | Bold, italic, underline |
| Ctrl + Enter | New page |
| Ctrl + I (outside text) | Import a paper form from a picture |
| Ctrl + W, Ctrl + PgUp / PgDn | Close tab, switch tabs |
| Alt + F | File |
| F7 / F8 / F9 | Spelling / library / print preview |
| Ctrl + , | Preferences |
| Ctrl + ? | All shortcuts |

## Files

| Path | What's in it |
| --- | --- |
| `~/.local/share/formwork/library.db` | Documents, blocks, templates, signatures and scans |
| `~/.local/share/formwork/backups/` | A copy of the library for each of the last 14 days (File > Backups) |
| `~/.local/share/formwork/dictionaries/`, `spelling/` | Downloaded dictionaries, your added words |
| `~/.local/share/formwork/tessdata/` | Downloaded OCR languages |
| `~/.config/formwork/settings.json` | Preferences and the tabs you had open |
| `~/.local/share/formwork-app/` | Formwork itself, when installed with `install.sh` |

The Flatpak keeps the same files under `~/.var/app/io.github.HypestHyper.Formwork/`.

## Development

```sh
uv venv -p /usr/bin/python --system-site-packages   # system Python, so GTK's `gi` is visible
uv pip install -e '.[pdf,import]' pytest
.venv/bin/python -m formwork
tools/offscreen.sh .venv/bin/python -m pytest       # GUI tests on a virtual display, not your desktop
```

Translations: mark text with `_("...")` (or `N_("...")` in `formwork/core`), then run
`tools/translations.py update`, translate `po/<lang>.po`, and run `tools/translations.py compile`.
A test fails while any interface text is left untranslated.

## Credits

Formwork stands on the work of others:

- [GTK 4 and Libadwaita](https://gtk.org) with PyGObject: the interface.
- [WeasyPrint](https://weasyprint.org): turns documents into PDF.
- [Poppler](https://poppler.freedesktop.org) and [pycairo](https://github.com/pygobject/pycairo): showing and printing PDFs.
- [pypdf](https://github.com/py-pdf/pypdf): the PDF editor.
- [Tesseract](https://github.com/tesseract-ocr/tesseract) and its [language data](https://github.com/tesseract-ocr/tessdata_fast): reading scans.
- [Pillow](https://python-pillow.org): preparing photos of paper forms.
- [LibreOffice dictionaries](https://github.com/LibreOffice/dictionaries): spell checking.
- [Google Sans Flex](https://fonts.google.com/specimen/Google+Sans+Flex), [Material Symbols](https://github.com/google/material-design-icons) and [Noto Sans](https://notofonts.github.io): fonts and icons.
- Colour palettes from Catppuccin, Gruvbox, Nord, Rosé Pine, Tokyo Night, Everforest and Solarized.

## License

GNU General Public License v3.0 or later, see [LICENSE](LICENSE). Third-party assets and their licences are
listed in [THIRD_PARTY.md](THIRD_PARTY.md); what was adapted from other projects, and where, is in
[docs/INSPIRATION.md](docs/INSPIRATION.md).
