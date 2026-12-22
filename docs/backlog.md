# Feedback round 4 (user): do everything, then review, test on the desktop, update notes, shut down
- [x] Drawn shapes are the text bounds: several per page, up to the paper edge, text in each; per-page override of
      margins; template sets the default, any page can differ
- [x] Print an image/SVG at real size: two reference points + a real length, tiled over pages with small numbers
      and a one-page assembly guide
- [x] Batch filling from a list
- [x] Monthly copy that carries values over
- [x] Automatic backups and version history
- [x] Checkboxes, choice lists, automatic document numbers
- [x] Fillable PDF
- [x] Excel and CSV import and export for tables
- [x] Tags in the library; find and replace
- [x] /frontend-design pass, /code-review max, desktop testing

# Feedback round 3 (user, after the desktop demo)
- [x] One Export button: window with preview, switches to leave things out, pick pages, then Save PDF or Print
- [x] Remove the Sign line button (a block of one's own does that); keep old documents working
- [x] Draw text bounds by hand (shapes and freehand), per page or all pages; text stays inside; optional printed outline
- [x] Page numbers movable
- [x] Ctrl+V of cells from Excel / Calc / Google Sheets makes a table
- Asked: ideas for more features

# Feedback round 2 (user, after trying the app)

Small fixes
- [x] Scrolling over sliders / numbers must not change them
- [x] Delete documents
- [x] Context menu: Table as a compact submenu
- [x] Remove Form view
- [x] Right panel made wide can't be made narrow again

Signatures
- [x] Button opens a popup with saved signatures (white background, file type shown) and "new"
- [x] Inserting adds only the PNG/SVG, placed freely, resizable with fixed aspect ratio; import PNG/SVG

Page and templates
- [x] Margin (dotted) lines can be dragged in the document; show them on imported exact copies too
- [x] Full visual template editor: move/add things (logo, text, lines, page numbers), drag margins
- [x] Holes and staples/fold together; editable distances (hole inset, text gap, corner size)
- [x] Folded corner must not cover text
- [x] Page numbering: skip pages (cover), choose where it starts and the first number
- [x] Block editor with page preview, interactive

Text selection with the mouse in menus: still broken, parked at the user's request.

# Feedback of 2026-12-07 (user), in the order we work on it

## Bugs / quick wins
- [x] Outline around the page when an exact copy is selected; paper sticks out of it
- [x] Blocks on a zero-margin (imported) document touch the paper edge, outline overflows
- [x] Preview pages are shown wide (panel width) although the page is tall
- [x] Context menu / insert panel entries too large
- [x] Spell check button: freezes while opening, not intuitive
- [x] "Original": press and hold to see it at 100%
- [x] Right click: mark text as fill-in blank (and back)
- [x] Detect date/time fields and offer a picker
- [x] Blocks tab has no way to create a block
- [x] "Import from picture" is hidden in the main menu
- [x] `afr` language has no delete button (it is the system's: say so)
- [x] More page sizes

## Bigger
- [x] Show real separate pages in page view (no dashed break line)
- [x] Resizable left and right panels
- [x] Word-style tool bar: one bar, dividers, dropdowns, text formatting (incl. on selected words)
- [x] Drawn signatures with smoothing/thickness sliders, saved as SVG
- [x] Page templates: header, footer, logo, page numbers, text bounds, binder holes, staple and fold
      guides; guides on screen only unless chosen for print; own tab with previews

## Asked later
- Mirage as an advanced OCR: answered, not adopting now (Latin-only set lacks comma-below ș/ț, no OCR benchmarks,
  own young runtime with telemetry). Possible later: optional OcrBackend. Cheaper first try: tessdata_best.

## Next session

### Packaging + interface languages (2026-12-22)
- Done: app ID `io.github.HypestHyper.Formwork`, icon, desktop file, metainfo (validated), `install.sh` (tested in
  a scratch HOME: install, run, uninstall), AUR PKGBUILD (built with makepkg, not installed), Flatpak (built and
  installed with `--user`; PDF output, OCR with eng, translations and an off-screen start checked inside the
  sandbox), README, LICENSE (GPL-3.0-or-later), palette licences checked. Interface in en/ro/fr/de/es (all four
  looked at on screen), Preferences > Interface language.
- To do: metainfo screenshots (Flathub needs them); tag v0.1.0 and `updpkgsums` for the AUR; Flathub submission. Dates on the Home page use the system's month names, not the chosen
  interface language.
- Features chosen next: table tools (sort, shading/borders, per-cell formats, chart), document extras (hyperlinks,
  TOC, footnotes, two columns, picture crop/rotate), open/save Word and ODT.

### Redesign round 4 (2026-12-22), done: 455 tests
- Word: page break in the middle of a page (Ctrl+Enter, Insert > Page break), line spacing and space before/after
  (Paragraph group), page colour / borders / watermark (Layout > Page background), also in the PDF.
- Narrow column between a table and a shape: text runs through at full width instead of a sliver.
- PDF editor: Crop (Pages tab, "Same on all", "Remove crop"), Bookmarks pane (add / rename / remove, kept with
  their page, saved as the PDF outline), Prepare form (Fill & Sign: text field, check box, text area; double-click
  renames), Compare with another PDF (View tab / All tools).
- Known: pictures/shapes stay on their sheet number when a page break moves text; the stuck I-beam cursor is
  still to check on Hyprland.
- Design pass: the title bar shows the document's name (click to rename; `MainWindow.title_slot` holds the open
  tab's `title_entry`) over the save state; paper and language moved to the status bar; Arrange/Block tools stay
  usable and say "Click a block on the page first"; Recent rows say what each item is (and its folder); PDF form
  fields with code names show the words printed beside them (`PdfEditor._field_title`); `FormworkApp.do_open`
  opens files given on the command line (the dev desktop entry now lists PDFs and pictures, `%F`).

### Real-desktop test pass (2026-12-22, Hyprland, scratch library), 459 tests
- Fixed: closing a menu by clicking elsewhere could leave the focus in a table cell (typing replaced a header);
  `menu.popover` now gives the focus back to where it was, caret included. Bullets/numbering apply to the
  caret's (or selected) lines, not the whole box. Page break: the caret lands after a list bullet and the new
  paragraph keeps the format (alignment etc.). Insert > Date & time / Symbol type at the cursor even after the
  page was laid out again (`_typing_at`). The table size picker closes after inserting (a late-bound `pop` closed
  another menu). A table/field/signature beside a shape goes below it, as print does (it used to sit beside it and
  widen the whole text column); a space still runs under. Adw dialogs dim the window instead of hiding it (our CSS
  painted the full-window `dialog` node). PDF pages with form fields are drawn without the file's stored field
  appearance (`NO_WIDGETS`), so a filled value no longer shows twice.
- Ribbon: icons that read wrong replaced (header & footer `page_header`, templates `space_dashboard`, shape
  `shapes`, symbol `special_character`, no icon used twice for different things); new tools that use existing
  functions: Insert > Page numbers, Review > Language and Tags, Fill > Blank form / Filled form / Copies per sheet,
  View > Full screen (F11). Quick menus tick the current choice.
- Checked and fine: dark mode, right-click menus, typing/Bold/Italic, Copy/Paste, list levels, Ctrl+Enter,
  watermark menu, Export (blank), PDF bookmarks/rename, form pane names, "Open with" (Formwork listed for PDFs,
  not the default), opening a file into the running window.

### Redesign round 3 (2026-12-22), done
- Page setup: the quick Margins/Orientation/Size/Copies menus each end with "More page settings…"; the detailed
  popover opens from the corner launcher of the Page setup group (`RibbonGroup.add_launcher`). Templates is its own group.
- Right-click menus fit the window (open upwards or scroll, `menu.room`); ribbon buttons don't take the text focus
  (Copy/Paste work); shape writing box keeps focus; thick shape outlines aren't clipped.
- Sheets keep the paper's width (`canvas.SheetFrame` clips what sticks out).
- Sub-bullets/levels: `richtext.list_changes` (• ◦ ▪ / 1. a. i.), Tab/Shift+Tab and Increase/Decrease indent,
  Enter continues a list, Enter on an empty item ends it.
- Typing focus jumped to a table cell after a pause (rebuild on repaginate/reflow lost the caret): fixed in
  `canvas.reflow`/`_restore_cursor`. Probably the "popup disappears and writes somewhere else" report.
- New tools: Insert > Date & time, Symbol; View > 100%, Navigation (headings).
- Not reproduced: the stuck I-beam cursor after a context menu (fine on KWin; maybe Hyprland-only, check there).
- Not done: page break in the middle of a page (pictures/shapes are kept per sheet number, would need shifting),
  paragraph spacing, watermark, page colour/borders for documents (no model fields yet).

### Office-like redesign + PDF editor (2026-12-22), done
- Flat Office look, tabbed ribbon with File/Home screen, status bar; PDF editor (see CLAUDE.md "Redesign").
  446 tests pass. Snapshot before: `.devdata/keep/snapshot-2026-12-22-before-redesign.tgz`.
- Live-checked on a private screen: select + highlight, notes, text box, pen, shapes, stamp, tick, date, form
  filling, redaction, rotate, save dialog + saved file (text, rotation, note comment), Find.
- Not done: crop pages, bookmarks, compare two PDFs, add new form fields to a PDF; the hard ones (edit existing text,
  move its images, PDF to Word, certificate signatures, PDF/A) were left out on purpose.
- Not yet checked live: print from the PDF editor to a real printer, password-protected output in other viewers,
  merging from a file via the dialog, thumbnail drag reorder with real input, a check on the user's own desktop.

### Round 11 (2026-12-10), done
- Table formulas: popup helper above the table, click/drag cells to point (`ui/editor/formula.py`); the sliding
  formula bar is gone; empty table title via right-click "Add title"
- Blocks have a drag handle in the left margin (becomes a free box, resizable); Enter in a heading adds nothing
- Table size picker back in the right-click Insert menu; locked-ratio picture resize no longer jumps
- Blocks and boxes drag from sheet to sheet (`ui/page/sheetdrag.py`, scrolls at the edges); formula autocomplete
  (Tab, Up/Down). Pitfall: a popover hung on the canvas needs `present()` after it grows, or GTK drops it
- Not done: pictures don't drag between sheets

State at the end of 2026-12-09: 441 tests pass, nothing half done. Snapshot: `.devdata/keep/snapshot-2026-12-09.tgz`.
Waiting on the user: try rounds 9-10 in their own app; pick from the feature ideas (test variants with answer key,
amount in words, required fields, people list, remembered values, date formulas, Romanian interface); packaging
only on their word.

### Round 10 (2026-12-09), done
- Imported-page tables stay in line while dragged (don't read `Gtk.Fixed.get_child_position`: it includes border
  and padding; `ExactView.places`); a placed table follows its box during the drag
- Not done: no snapping to other boxes or margins
- Hidden-screen real-input scripts: `.devdata/keep/private-screen/`

### Round 9 (2026-12-08), done: 435 tests pass
- Preferences: Palette, "Palette's own" accent, Size (Compact/Default/Large, no auto), Reduce motion (from AppEntries)
- Submenus open on hover; no stray ticks as menu icons; labelled tools have even padding
- Templates are single-select (no bulk actions); Scans tab also has "Import form from picture…"
- Library lists: Ctrl/Shift selection can be undone (GTK only ever added); Escape or blank space clears
- Imported pages: margin lines never stretch (`ExactBlock.set_box`): what is inside goes along with the top and
  left lines and is pushed by the bottom and right ones; things put outside stay; no 100 mm cap there. right-click
  empty paper adds text, field, table or picture on that sheet; Move mode drags the whole scan; ruled lines deletable
- Imported pages: a clicked box (text, field, table, picture, ruled line) gets a drag handle (`ExactView.handle`)
- Left on imported pages: the scan's own table can't gain rows or columns; ribbon insert buttons still go to the
  next page
- `AppEntries/` in the project root is the user's reference copy: not part of Formwork, keep it out of packaging

### Round 8 (2026-12-08), done: 431 tests pass
- Closed tabs and redrawn pages are freed (`ui/discard.py`); Noto Sans bundled (`ui/data/fonts`, OFL)
- Long text shows on all its lines while typing; headings flow both sides of a picture; paragraphs in a shape
  carry on to the next sheet; a shape holds several blocks stacked (`frame["more"]`)
- Saving says the full path with "Show in folder"; Preferences shows where the library is
- Batch fill checked on the real desktop with a dummy CSV (3 copies)
- Left: tables and fields still use one side of a picture (by nature); a stack of blocks in a shape isn't split
  over sheets; nothing printed on paper; KDE, GNOME, screen reader untried
- Next, only when the user says: packaging (README, icon, app ID, licences, AppImage/Flatpak/AUR)

State (2026-12-08): round 6 done, 397 tests pass (none skipped with `FORMWORK_TEST_DICTS`), tried with real
mouse and keyboard on Hyprland against a copy of the library. Snapshot before round 6:
`.devdata/keep/snapshot-2026-12-08-pre-round6.tgz`.

### Round 6, done
- Paragraphs wrap on both sides of pictures and shapes: `core/wrap.gaps`, `render/linebreak.lay_out` fills every
  gap, `render/html.lines_html` places the printed lines (justified too). Tables, fields and headings still move
  to the wider side (floats). While typing such a paragraph it is full width and the obstacles fade.
- "Every page" shapes work on any number of sheets; the pen works on exact copies
- Folders nest and are in the JSON export (library schema 6)
- Fixed on the desktop: picture outline colour was never applied; the "+" button covered the height grip;
  choosing a shape tool or clicking a wrapped paragraph scrolled the page; a closing dialog put a wrapped
  paragraph into edit mode; dialog windows had the wrong app id

### Round 5 (user), done
- Shapes replace text bounds: pen with smoothing / line / inside gap / outside gap sliders, page text wraps around
  the outline, text inside, picture inside (clipped, enlarge, shift), copy/paste, save for reuse
- Pictures: four corner handles, stretch / keep proportions, space, outline, colour, rounded corners
- Copy/paste of pictures and shapes across documents
- Library panel: folders (every tab), drag and drop, Move to, multi-select with bulk actions, fuller right-click
  menus, Details (where it is, last PDF), no hover delete button
- No text box on blank click; paragraphs and spacers can be dragged taller; spacer height popup
- Margin right-click: free text box or paste; hand-set margins override holes / folded corner
- Page numbers on imported exact copies; "Number this page" works under a cover template
- Save selected words or cells as a block, formatting kept; sharp empty-state picture

### Round 7 (user), done 2026-12-08
- Placed tables carry on over following sheets (`render/pdf.place_held`, `canvas._split_held`); per-table
  `repeat_header` (table right-click), also for flowing tables
- Shapes hold any block ("Put a block inside…"; toolbar "Float" places the selected block or puts it back)
- "Copy shape"/"Save shape" take the outline only; "…with its contents" takes text, picture or block (formulas
  too). "Duplicate" takes everything. Inserted boxes with contents go below ones already there
- Fixed: a long paragraph beside a picture/table jumped to sheet 2 leaving sheet 1 bare (from two-sided wrapping);
  Romanian OCR now stores ș ț, not cedilla forms
- Checked: exact copies (demo form and the user's) match print; big photo both orientations; 90 cm poster;
  bulk export by real input. Real input was on a private screen (rootful Xwayland), not the desktop
- Photos over 5 MB are shrunk on insert, up to 5000 px long side (`ui/pagepaint.fit_photo`, also turns sideways
  phone photos upright). Not covered: template logos
- Real-input run (private screen): photo insert via file dialog, photo in a shape, Float, field in a shape, both
  copy options. Fixed there: field labels wrapped or lost their last letter. Seen, not changed (older): a new
  picture lands at the bottom right and can cover one already there
- Then fixed: new pictures take free space near the top of the view (`canvas._free_spot`); a split table counted
  its empty title (screen cut one row early). Real desktop run 2026-12-08 on a library copy: photos via the
  system chooser, placed table over 2 sheets, export to PDF; all 11 of the user's documents render. Second desktop run: Float, shape with table and formula,
  both copies + Ctrl+V, save with contents + sidebar insert; fixed there: outline paste landed on a table, wrong
  hover text on boxes holding a block
- Third desktop run: photo, field and signed sign line in shapes. Fixed: field text and sign line sat 2-3 mm
  higher on screen than in print
- GNOME: not installed here; test in a VM/live ISO. KDE: later, the user will switch

### UI pass: standard menus and names (2026-12-08)
- The user rejected plain native menus: keep the app's own icon rows and the "Insert here" panel on block
  right-click (`ui/menu.py` draws them). Cut/Copy/Paste/Select all first, shortcut hints, tick for settings
  that are on; right-click moves the cursor; Paste takes anything (ours, an image from another app, cells, text)
- Word-processor names (Position freely, Format picture/shape/column, Repeat header row, Lock aspect ratio,
  Wrap text: In front/Square/Tight, Signature line, Spacer, Export); compact calendar buttons
- Not done: Preferences and the per-page numbering popover keep their own layout; screen reader not tried

### Page view = print, table sizing (after round 6)
Blocks sit within 1 mm of print (empty rows/paragraphs print a line; row heights, spacer, headings, signature
matched). Columns are always the page view's widths (table-layout fixed), so older documents' printed columns
changed from content-sized to equal. `TableBlock.row_mm/head_mm/width_pct`; drag any column or row line, the
outer edge, or a placed table's corner. Placed boxes are tight (no inner padding, 1.5 mm outside), moved by a
12 px rim. Long text wraps in cells, headings, field values and signer names (`ui/editor/widgets.WrapEntry`,
measured unhinted like the printer); clicking empty paper leaves a field. Tried with real input on a private screen (rootful Xwayland), not on the desktop.

### Tables in shapes (after round 6)
Shape menu "Put a table inside", table menu "Place freely on the page"; `core/pages.held`, `frame["block"]`.
The table stays a normal block; removing the box puts it back in the text. Page text goes around the box, or
above and below when there is no room; per-shape switch "Page text runs over it". Checked with real mouse on
Hyprland (place, drag by the edge, resize, type, add rows, shape -> table, put back).

Waiting on the user: poster on paper (10 cm ruler), real printing.

Older open items:
- sloped picture wraps may leave a blank line in the PDF; some labels not selectable

Before packaging (milestone 5, only when the user says): `docs/manual-test-checklist.md`, README, app icon and real app ID, licence re-check (`docs/INSPIRATION.md`, `THIRD_PARTY.md`), new system
dependencies: librsvg (Rsvg typelib), poppler-glib, pycairo.
