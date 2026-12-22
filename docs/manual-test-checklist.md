# Manual test checklist

Automated tests (`.venv/bin/python -m pytest`, 133 tests) cover logic, the GTK widgets and file formats.
These are the things a machine can't check here. Run the app with scratch data so your real library stays untouched:

    XDG_DATA_HOME=/tmp/fw/data XDG_CONFIG_HOME=/tmp/fw/config .venv/bin/python -m formwork

## Printing
- [ ] Ctrl+P opens the system print dialog; a real printer prints one A4 page at the right scale.
- [ ] Landscape and Letter documents come out in the right orientation/size.
- [ ] "Copies per sheet = 2" prints two copies with a cut line, not clipped.
- [ ] Print to PDF from the dialog produces the same pages as Export PDF.

## OCR (needs `tesseract-data-eng` and `tesseract-data-ron`)
- [ ] Import a phone photo of a Romanian page: diacritics (ă â î ș ț) are recognized and searchable without typing them.
- [ ] Import a multi-page scanned PDF; progress shows page n/m; text is in page order.
- [ ] A rotated or low-contrast scan gives a readable message or empty text, not a freeze.
- [ ] Changing "Scan languages" in Preferences changes the result.

## Desktops and displays
- [ ] GNOME, KDE, XFCE (Wayland and X11): window opens, light/dark follows the system, fonts render, file dialogs are native.
- [ ] Hyprland tiling: narrow window collapses to one pane; preview overlays instead of overflowing.
- [ ] 125%/200% scaling: preview pages are sharp, table cells are not clipped.
- [ ] Switching system dark/light while the app is open updates it live.

## Accessibility
- [ ] Orca (or another screen reader) reads buttons, tabs, table cells and the formula bar address.
- [ ] Everything is reachable with Tab/Shift+Tab; focus ring is visible; Escape closes popovers and dialogs.
- [ ] 200% text size does not truncate toolbar buttons.

## Real-world workflow
- [ ] Build a utility bill: heading, period field, table with `Consum = [Index nou]-[Index vechi]`, TOTAL, signatures. Export Blank and Filled; compare.
- [ ] Switch the document to Romanian: type `=SUMA(B1;B2)` and `12,5` in cells; reopen the file; values are intact.
- [ ] Save the table as a block, insert it empty and with data into another document.
- [ ] Quit with Ctrl+Q right after typing: reopen, nothing lost.
- [ ] Open a library with ~500 documents: sidebar and search stay responsive.

## Templates, signatures (need real paper and hands)
- [ ] Print a binder template with "Print the hole / staple marks" on, at 100% scale: marks match your punch.
- [ ] Print a window-envelope template and fold at the marks: the fold fits the envelope.
- [ ] Draw a signature with a mouse and with a pen/touchpad; adjust the sliders; print it.
- [ ] Press and hold "Original" on an imported form; drag the panel edges; drag boxes with "Move".

## New 2026-12-08 (not yet tried with real input)
- [ ] Text shape: right-click > Move corners, drag a corner; add and remove one; Escape ends.
- [ ] Text shape: select words in the writing box, press Bold / Italic / Underline.
- [ ] A table longer than a page: type, Tab and arrows across the sheet break; right-click a cell on page 2; add rows.
- [ ] Shift+F10 / Menu key on a focused picture, shape, page number.
- [ ] Ctrl+? opens the shortcuts list.
- [ ] Resize the window and the preview panel: pages refit.
- [ ] Field block: switch through every type; batch fill and carry-over still work.
- [ ] Import from picture: both choices in the question work.
