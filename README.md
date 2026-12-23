<p align="center"><img alt="Formwork" src="data/icons/hicolor/scalable/apps/io.github.HypestHyper.Formwork.svg" width="128"></p>
<h1 align="center">Formwork</h1>
<p align="center">A Linux desktop app for making, filling, searching and printing forms, tests, tables with formulas
and letterheads. It can also fill in, sign and mark up PDFs.</p>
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

## Features

### Documents

You edit on the page, roughly like a word processor: headings, text formatting, lists, page breaks, page colour,
borders, watermarks. Besides plain text there are fill-in fields (text, numbers with units, dates, date ranges)
and signature lines. Pictures and shapes can go anywhere on the page and text wraps around their outline; a
shape can hold text too. Signatures you draw are saved and can be reused.

<p align="center">
  <img alt="A newsletter page: text flows around a leaf picture and around a circle that holds its own text" src="docs/screenshots/shapes.png">
</p>

### Tables with formulas

A table is a small spreadsheet. Formulas can use column names, like `=[New index]-[Old index]`, and the usual
SUM, AVG, MIN, MAX, COUNT and IF. Tables also have totals rows, merged cells and number formats. You can paste
cells from a spreadsheet and export a table as Excel or CSV.

<p align="center">
  <img alt="Table tools: computed cells selected, with the Table tab open" src="docs/screenshots/table.png">
</p>

### Filled or blank

Any document prints either filled in (values and totals) or blank (lines to write on by hand). You can put
several copies on one sheet. A page template holds the letterhead: logo, header, footer, page numbers, and
marks for binder holes, staples or folding. Other outputs: a PDF that can be filled in on a computer, and a
poster split across several sheets at its real size.

<p align="center">
  <img alt="Export: the blank version of the form, with lines to write on" src="docs/screenshots/export.png">
</p>

### PDFs and paper forms

Open a PDF to fill its form, sign, comment, highlight or add text. You can also reorder, rotate, crop and
merge pages, black out text for real, add a watermark, set a password or make the file smaller. A photo or
scan of a paper form can be turned into an editable document, either as a close copy of the page or as
ordinary text and tables. Expect to fix a few OCR mistakes.

<p align="center">
  <img alt="The PDF editor with page thumbnails and its tools" src="docs/screenshots/pdf.png">
</p>

### Library and search

Documents, saved blocks, templates and scans live in one library, with tags and folders. Search covers all of
it, including the text of scanned pages (read with Tesseract; extra languages download from Preferences). You
can fill a document once for each row of a spreadsheet, with running numbers.

<p align="center">
  <img alt="Home: new documents from templates, and recent files" src="docs/screenshots/home.png">
</p>

### Other

It follows the system light/dark setting. The interface is in English, Romanian, French, German and Spanish.
Spell checking works with the LibreOffice dictionaries (98 languages) and can put back missing accents.
Screen readers can read the document, and it can be used from the keyboard.

<p align="center">
  <img alt="The water meter form in the dark style" src="docs/screenshots/main-dark.png">
</p>

Changes save as you type, and a daily copy of the library is kept for two weeks. It works offline; it only goes
online when you ask it to download a dictionary or an OCR language.

## Installation

**From the AUR** (Arch, CachyOS, Manjaro): once the package is published, `yay -S formwork` or any AUR
helper. Until then, build it from this repository:

```sh
git clone https://github.com/HypestHyper/Formwork.git
cd Formwork/packaging/aur
makepkg -si
```

**As a Flatpak**, on any distribution: download `formwork-0.1.0.flatpak` from the
[latest release](https://github.com/HypestHyper/Formwork/releases/latest), then

```sh
flatpak install --user formwork-0.1.0.flatpak
flatpak run io.github.HypestHyper.Formwork
```

It brings its own Poppler, Tesseract and English OCR data. The GNOME 51 runtime comes from Flathub, so Flathub
has to be set up. The bundle doesn't update itself. To build it yourself instead:
`flatpak-builder --user --install --force-clean build-dir packaging/flatpak/io.github.HypestHyper.Formwork.yml`.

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
editor draws it at real size; for printing, the same tree becomes HTML and CSS and WeasyPrint makes the PDF,
so screen and paper match. Formulas run in a small engine of its own (no `eval`, so a shared template can't run
code). Documents, blocks, templates and scans live in one SQLite file, searched with
its FTS5 index. Scans are read by the `tesseract` command, and the PDF editor writes its changes with
pypdf. Each block type is a plugin, so adding one doesn't touch the rest.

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

Built on:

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
