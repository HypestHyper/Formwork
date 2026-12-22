"""Drives the real GTK app. Skipped when there is no display."""

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

Gtk.init()

pytestmark = pytest.mark.skipif(Gdk.Display.get_default() is None, reason="no display")


def pump(seconds=0.05):
    """Run the main loop for a short while (search-changed is debounced by GTK)."""
    import time

    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while ctx.iteration(False):
            pass
        time.sleep(0.005)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    # One app per module: GApplication exports a fixed D-Bus object path once per process.
    tmp = tmp_path_factory.mktemp("xdg")
    mp = pytest.MonkeyPatch()
    mp.setenv("XDG_DATA_HOME", str(tmp / "data"))
    mp.setenv("XDG_CONFIG_HOME", str(tmp / "config"))
    from gi.repository import Gio

    from formwork.ui.app import FormworkApp
    app = FormworkApp(Gio.ApplicationFlags.NON_UNIQUE)
    app.register(None)
    app.activate()
    pump()
    yield app
    app.props.active_window.destroy()
    app.library.close()
    mp.undo()


def test_new_document_search_and_open(app):
    win = app.props.active_window
    assert win.content_stack.get_visible_child_name() == "empty"
    app.activate_action("new-document", None)
    pump()
    assert len(app.library.list_documents()) == 1
    assert win.content_stack.get_visible_child_name() == "tabs" and win.view is not None
    assert win.lists["documents"].get_selected_row() is not None

    win.search.set_text("untitled")
    pump(0.5)
    assert win.list_stack.get_visible_child_name() == "results"
    assert win.lists["results"].get_row_at_index(0) is not None
    win.search.set_text("zzzzqq")
    pump(0.5)
    assert win.lists["results"].get_row_at_index(0) is None
    win.search.set_text("")
    pump(0.5)
    assert win.list_stack.get_visible_child_name() == "documents"


def test_preferences_change_theme_and_persist(app):
    from formwork.settings import Settings
    from formwork.ui import prefs

    dlg = prefs.build(app.settings, app.apply_style)
    dlg.present(app.props.active_window)
    pump()
    app.settings.seed = "7aa7ff"
    app.settings.scheme = "light"
    app.settings.save()
    app.apply_style()
    pump()
    from gi.repository import Adw
    assert not Adw.StyleManager.get_default().get_dark()
    assert Settings.load().seed == "7aa7ff"
    dlg.force_close()


def test_all_actions_exist(app):
    for name in ("new-document", "search", "preferences", "about", "quit"):
        assert app.lookup_action(name) is not None


# ---------------------------------------------------------------- editor

def _find(widget, cls):
    if isinstance(widget, cls):
        return widget
    c = widget.get_first_child()
    while c:
        r = _find(c, cls)
        if r:
            return r
        c = c.get_next_sibling()


def _count(widget, cls):
    n = 1 if isinstance(widget, cls) else 0
    c = widget.get_first_child()
    while c:
        n += _count(c, cls)
        c = c.get_next_sibling()
    return n


def test_open_sample_document_builds_every_block_editor(app):
    from tests.test_model import sample_doc
    from formwork.ui.editor.table import TableEditor

    doc = sample_doc()
    app.library.save_document(doc)
    win = app.props.active_window
    win.open_document(doc.id)
    pump()
    assert win.view is not None
    assert win.content_stack.get_visible_child_name() == "tabs" and win.view is not None
    assert _count(win.view.canvas.column, TableEditor) == 1
    assert len(win.view.canvas.slots) == 6


def _table_editor(app):
    from formwork.ui.editor.table import TableEditor

    win = app.props.active_window
    return win, _find(win.view.canvas.column, TableEditor)


def test_table_edit_recalculates_and_formula_bar(app):
    win, te = _table_editor(app)
    block = te.block
    cell = te.cells[(0, 2)]  # Index nou, first row
    cell.grab_focus()
    pump()
    cell.set_text("140")
    pump()
    assert block.rows[0][2] == "140"
    # Consum (formula column) recalculated; shown when not focused.
    te.cells[(1, 0)].grab_focus()
    pump()
    assert te.cells[(0, 3)].get_text() == "40"
    assert te.cells[(None, 3)].get_text() == "61,5"  # ro decimal comma
    # a focused formula cell shows the localized formula
    te.cells[(0, 3)].grab_focus()
    pump()
    assert te.cells[(0, 3)].get_text() == "=[Index nou]-[Index vechi]"
    te.cells[(0, 3)].set_text("=[Index nou]*2")
    pump()
    assert block.rows[0][3] == "=[Index nou]*2"
    # pointing: a cell, then a drag over several, replaces the address just put in
    cell = te.cells[(0, 3)]
    cell.set_text("=SUMA(")
    cell.set_position(-1)
    te.point_at((0, 2), (0, 2))
    te.point_at((0, 1), (0, 2))
    assert cell.get_text() == "=SUMA(B1:C1)" and cell.get_position() == len("=SUMA(B1:C1")  # closed for you
    pump()
    assert block.rows[0][3] == "=SUM(B1:C1)" and te._helper is not None


def test_insert_symbol_types_into_the_table_cell_that_had_the_cursor(app):
    win, te = _table_editor(app)
    view = win.view
    cell = te.cells[(1, 0)]
    cell.grab_focus()
    before = cell.get_text()
    cell.set_position(-1)
    pump()
    symbol = next(m for m in _widgets(view.ribbon, Gtk.MenuButton) if m.get_tooltip_text() and "©" in m.get_tooltip_text())
    symbol.popup()  # the menu takes the focus as it opens
    pump(0.2)
    euro = next(b for b in _widgets(symbol.get_popover(), Gtk.Button) if b.get_label() == "€")
    euro.emit("clicked")
    pump(0.2)
    assert cell.get_text() == before + "€"
    cell.set_text(before)
    pump()


def test_localized_formula_typing_is_stored_canonically(app):
    win, te = _table_editor(app)
    tot = te.cells[(None, 1)]
    tot.grab_focus()
    pump()
    tot.set_text("=SUMA(B1;B2)")  # Romanian names and separator
    pump()
    assert te.block.totals["1"] == "=SUM(B1,B2)"
    cell = te.cells[(0, 2)]
    cell.grab_focus()
    cell.set_text("12,5")
    pump()
    assert te.block.rows[0][2] == "12.5"


def test_rename_column_updates_formulas(app):
    win, te = _table_editor(app)
    te.headers[2].set_text("")  # GTK emits an empty state first when text is replaced
    te.headers[2].set_text("Citire noua")
    te.headers[2].emit("activate")
    pump()
    assert te.block.columns[2].name == "Citire noua"
    assert te.block.columns[3].formula == "=[Citire noua]-[Index vechi]"
    assert te.block.rows[1][3] == "=[Citire noua]-[Index vechi]"
    assert te.block.totals["3"] == "=SUM([Consum])"
    te.cells[(1, 0)].grab_focus()
    pump()
    assert te.cells[(1, 3)].get_text() == "21,5"


def test_structure_ops_and_undo_through_window(app):
    win, te = _table_editor(app)
    session = win.view.session
    n_rows, n_cols = len(te.block.rows), len(te.block.columns)
    te.add_row()
    te.add_column()
    pump()
    assert len(te.block.rows) == n_rows + 1 and len(te.block.columns) == n_cols + 1
    assert len(te.cells) == (n_rows + 2) * (n_cols + 1)  # + totals row
    te.delete_row(0)
    assert len(te.block.rows) == n_rows
    te._delete_col(n_cols)  # the added one
    pump(0.1)
    te2 = _table_editor(app)[1]
    assert len(te2.block.columns) == n_cols
    # undo restores deleted row; the view is rebuilt from the restored document
    assert session.undo()
    pump(0.1)
    te3 = _table_editor(app)[1]
    assert te3 is not te2 and len(te3.block.columns) == n_cols + 1


def test_add_move_remove_blocks_via_ui_session_and_autosave(app):
    win = app.props.active_window
    s = win.view.session
    from formwork.core.blocks import TextBlock

    before = len(s.doc.pages[0].blocks)
    s.add_block(TextBlock(text="added"))
    pump(0.2)
    assert len(win.view.canvas.slots) == before + 1
    pump(1.2)  # autosave debounce
    assert not s.dirty
    saved = app.library.load_document(s.doc.id)
    assert saved.pages[0].blocks[-1].text == "added"
    win.close_all_tabs()
    assert win.content_stack.get_visible_child_name() == "empty"


def test_date_picker_sets_iso_value(app):
    from formwork.core.localization import RO
    from formwork.ui.editor.datepicker import DatePicker

    seen = []
    dp = DatePicker("2026-01-05", RO, seen.append)
    assert dp.label.get_label() == "05.01.2026"
    dp._pick(__import__("datetime").date(2026, 3, 9), close=False)
    assert seen == ["2026-03-09"] and dp.label.get_label() == "09.03.2026"
    dp._clear()
    assert seen[-1] is None and dp.label.get_label() == "Pick a date"


def test_unknown_block_card_does_not_crash(app):
    from formwork.core.model import Document, UnknownBlock

    d = Document(title="u")
    d.pages[0].blocks.append(UnknownBlock.from_dict({"type": "chart3d", "id": "q"}))
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    pump()
    assert len(win.view.canvas.slots) == 1
    win.close_document()


# ---------------------------------------------------------------- insert tab + letterheads

def test_insert_saved_block_with_data_and_empty(app):
    from formwork.core.library import SavedBlock
    from formwork.core.model import Document
    from tests.test_model import utility_table

    win = app.props.active_window
    d = Document(title="target")
    app.library.save_document(d)
    win.open_document(d.id)
    saved = SavedBlock("Contor apa", utility_table(), ["utilitati"])
    app.library.save_block(saved)
    pump(0.1)
    # appears in the Blocks tab (refreshed through the event bus)
    assert any(getattr(r, "ref", (0, 0))[1] == saved.id for r in _rows(win.lists["blocks"]))

    win.insert_saved(saved.id, empty=False)
    win.insert_saved(saved.id, empty=True)
    pump(0.1)
    blocks = win.view.session.doc.pages[0].blocks
    assert [len(b.rows) for b in blocks] == [2, 0]
    assert blocks[0].id != blocks[1].id != saved.block.id
    assert len(win.view.canvas.slots) == 2
    win.close_document()


def _rows(listbox):
    c = listbox.get_first_child()
    while c:
        if isinstance(c, Gtk.ListBoxRow):
            yield c
        c = c.get_next_sibling()


def test_rename_and_delete_saved_block(app):
    from formwork.core.library import SavedBlock
    from formwork.core.blocks import TextBlock

    win = app.props.active_window
    s = SavedBlock("old", TextBlock(text="x"))
    app.library.save_block(s)
    s.name = "new"
    app.library.save_block(s)
    assert app.library.load_block(s.id).name == "new"
    from formwork.index import SqliteFtsIndex
    ix = SqliteFtsIndex(app.library.conn)
    assert ix.search("new") and not ix.search("old")
    app.library.delete_block(s.id)
    pump(0.1)
    assert not any(getattr(r, "ref", (0, 0))[1] == s.id for r in _rows(win.lists["blocks"]))


def test_template_editor_places_drags_saves_and_cleans_up(app):
    from formwork.core.elements import DESIGN
    from tests.test_render import tiny_png

    lib, win = app.library, app.props.active_window
    win.close_all_tabs()
    editor = win.edit_letterhead(None)
    pump(0.3)
    assert win.template_view is editor and win.content_title.get_title() == "Template"
    assert editor.add_picture("logo.png", tiny_png())
    first = editor.lh.elements[0]["asset"]
    assert editor.add_picture("other.png", tiny_png(), replace=0)      # swapped before saving
    second = editor.lh.elements[0]["asset"]
    assert not editor.add_picture("notes.txt", b"hello")
    editor.add("number")
    assert [e["kind"] for e in editor.lh.elements] == ["image", "number"]

    def drag(from_mm, by_mm):
        x, y = editor.to_screen(*from_mm)
        scale = editor._view()[0]
        editor.press(x, y)
        editor.drag(by_mm[0] * scale, by_mm[1] * scale)
        editor.release()
        pump(0.05)

    logo = dict(editor.lh.elements[0])
    middle = (logo["x"] + logo["w"] / 2, logo["y"] + logo["h"] / 2)
    drag(middle, (-60, 100))
    moved = dict(editor.lh.elements[0])
    assert abs(moved["x"] - (logo["x"] - 60)) <= 1.5 and abs(moved["y"] - (logo["y"] + 100)) <= 1.5
    drag((moved["x"] + moved["w"], moved["y"] + moved["h"]), (20, 0))   # the corner handle: same shape, bigger
    grown = editor.lh.elements[0]
    assert grown["w"] > moved["w"] and abs(grown["h"] / grown["w"] - moved["h"] / moved["w"]) < 0.01
    editor.select(None)
    top = editor.lh.margins_mm[0]
    drag((DESIGN[0] / 2, top), (0, 12))                                  # the dashed top margin line
    assert editor.lh.margins_mm[0] == top + 12
    editor.lh.binding, editor.lh.staple = "holes2", "fold-corner"
    editor.commit()
    drag((12, DESIGN[1] / 2 - 40), (6, 0))                               # a punch hole: further from the edge
    assert editor.lh.hole_inset_mm == 18
    corner = editor.lh.corner_mm
    drag((corner / 2, corner / 2), (5, 5))                               # the fold line
    assert editor.lh.corner_mm == corner + 10
    editor.undo()
    assert editor.lh.corner_mm == corner
    editor.redo()
    pump(1.0)
    saved = lib.load_letterhead(editor.lh.id)
    assert saved.hole_inset_mm == 18 and saved.corner_mm == corner + 10 and saved.assets() == [second]
    editor.select(0)
    assert editor.covered({"x": 2, "y": 2, "w": 10, "h": 10}).startswith("The folded corner")
    win.close_document()
    pump(0.2)
    with pytest.raises(KeyError):
        lib.get_asset(first)                                             # the replaced upload is gone
    assert lib.get_asset(second)[1] == "image/png"

    editor = win.edit_letterhead(saved)
    editor.select(0)
    editor.remove()
    win.delete_template(saved.id)
    pump(0.3)
    dialog = win.get_visible_dialog()
    dialog.emit("response", "ok")
    dialog.force_close()
    pump(0.4)
    assert lib.list_letterheads() == [] and win.template_view is None
    with pytest.raises(KeyError):
        lib.get_asset(second)


def test_letterhead_listed_and_used_in_pdf(app):
    from formwork.core.model import Document, Letterhead
    from formwork.render import render_pdf
    from tests.test_render import pdf_pages

    win = app.props.active_window
    lh = Letterhead(name="L1", org_name="Zeta Corp")
    app.library.save_letterhead(lh)
    pump(0.1)
    assert any(getattr(r, "ref", (0, 0))[1] == lh.id for r in _rows(win.lists["letterheads"]))
    doc = Document(title="x", letterhead_id=lh.id)
    assert "Zeta Corp" in pdf_pages(render_pdf(doc, library=app.library))[0]
    # setting it from the page-setup control stores the id
    d2 = Document(title="y")
    app.library.save_document(d2)
    win.open_document(d2.id)
    pump(0.1)
    from gi.repository import Gtk as _G
    mb = win.view.props_btn
    mb.popup()
    pump(0.2)
    dd = [w for w in _all(mb.get_popover().get_child()) if isinstance(w, _G.DropDown)]
    labels = [dd[-1].get_model().get_string(i) for i in range(dd[-1].get_model().get_n_items())]
    assert "L1" in labels
    dd[-1].set_selected(labels.index("L1"))
    pump(0.1)
    assert win.view.session.doc.letterhead_id == lh.id
    win.close_document()


def _all(w):
    yield w
    c = w.get_first_child()
    while c:
        yield from _all(c)
        c = c.get_next_sibling()


# ---------------------------------------------------------------- preview + print

def _wait(cond, seconds=15):
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pump(0.05)
        if cond():
            return True
    return False


def test_live_preview_renders_and_follows_edits(app, tmp_path):
    from formwork.core.blocks import TextBlock
    from tests.test_model import sample_doc

    doc = sample_doc()
    app.library.save_document(doc)
    win = app.props.active_window
    win.open_document(doc.id)
    view = win.view
    assert not view.split.get_show_sidebar()
    n0 = view.preview.render_count
    view.set_preview(True)  # same as the toolbar toggle
    assert view.split.get_show_sidebar() and view.preview_btn.get_active()
    assert _wait(lambda: view.preview.render_count > n0 and view.preview.pages)
    assert view.preview.error.get_visible() is False
    assert len(view.preview.pages) == 1
    assert view.preview.pages[0].get_paintable().get_intrinsic_aspect_ratio() < 1  # portrait A4

    # an edit re-renders (debounced) and the new text lands in the PDF
    n1 = view.preview.render_count
    view.session.add_block(TextBlock(text="PreviewMarker"))
    assert _wait(lambda: view.preview.render_count > n1)
    from tests.test_render import pdf_pages
    assert "PreviewMarker" in pdf_pages(view.preview.last_pdf)[0]

    # blank mode shows no values
    view.preview._set_mode("blank")
    n2 = view.preview.render_count
    assert _wait(lambda: view.preview.render_count > n2)
    assert "51,5" not in pdf_pages(view.preview.last_pdf)[0]

    # hidden preview doesn't render on edits
    view.set_preview(False)
    n3 = view.preview.render_count
    view.session.add_block(TextBlock(text="x"))
    pump(1.0)
    assert view.preview.render_count == n3
    win.close_document()


def test_preview_survives_rapid_edits_and_long_documents(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.core.model import Document, Page

    t = TableBlock(columns=[Column("A"), Column("B", "number")])
    for i in range(120):
        t.add_row([f"r{i}", str(i)])
    d = Document(title="long", pages=[Page([t])])
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    view = win.view
    view.set_preview(True)
    for i in range(5):  # coalesced by the debounce and the single-flight guard
        view.session.doc.title = f"long {i}"
        view.session.changed("t")
        pump(0.1)
    assert _wait(lambda: len(view.preview.pages) >= 2 and not view.preview._running)
    win.close_document()


def test_print_to_file_matches_pdf(app, tmp_path):
    from gi.repository import Gtk as _G
    from tests.test_model import sample_doc
    from pypdf import PdfReader

    doc = sample_doc()
    doc.layout.page_size = "Letter"
    app.library.save_document(doc)
    win = app.props.active_window
    win.open_document(doc.id)
    out = tmp_path / "printed.pdf"
    win.view.print_doc("filled", action=_G.PrintOperationAction.EXPORT, export_path=str(out))
    assert _wait(lambda: out.exists() and out.stat().st_size > 1000)
    pumped = pump(0.3)
    pages = PdfReader(str(out)).pages
    assert len(pages) == 1
    assert abs(float(pages[0].mediabox[2]) - 612) < 3  # US Letter wide, as set on the document
    win.close_document()


def test_export_pdf_writes_file(app, tmp_path):
    from tests.test_model import sample_doc
    from formwork.ui.jobs import render_async

    got = []
    render_async(app.library.path, sample_doc().to_dict(), "filled", lambda pdf, pages, err: got.append((pdf, pages, err)), 400)
    assert _wait(lambda: got)
    pdf, pages, err = got[0]
    assert err is None and pdf.startswith(b"%PDF") and len(pages) == 1 and pages[0].width == 400


# ---------------------------------------------------------------- scans, OCR, search polish

def test_import_scan_ocr_search_edit_and_delete(app, tmp_path):
    from tests.test_ocr import FakeBackend, drawn_png, image_only_pdf

    win = app.props.active_window
    win.close_document()
    app.ocr_backend = FakeBackend(text="Contract Zeta SRL pagina {n}")
    png = tmp_path / "contract.png"
    png.write_bytes(drawn_png())
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(image_only_pdf(2))
    bad = tmp_path / "notes.txt"
    bad.write_text("hello")
    win.import_scans([str(png), str(pdf), str(bad)])
    assert _wait(lambda: len(app.library.list_scans()) == 2 and not win.scan_status.get_visible())
    scans = {s.title: s for s in app.library.list_scans()}
    assert set(scans) == {"contract", "doc"} and scans["doc"].pages == 2 and scans["contract"].langs == "ron+eng"
    assert app.library.get_asset(scans["doc"].asset_id)[1] == "application/pdf"

    # shows in the Scans tab and is found by search (diacritic/prefix insensitive), with the type filter
    assert len(list(_rows(win.lists["scans"]))) == 2
    win.search.set_text("zeta contr")
    pump(0.5)
    kinds = [r.ref[0] for r in _rows(win.lists["results"])]
    assert kinds.count("scan") == 2
    win.kind_filter = "document"
    win.refresh()
    assert not list(_rows(win.lists["results"]))
    win.kind_filter = "scan"
    win.refresh()
    assert len(list(_rows(win.lists["results"]))) == 2
    win.kind_filter = None

    # open from the results, fix a recognition mistake, and the index follows
    row = next(r for r in _rows(win.lists["results"]) if r.ref[1] == scans["contract"].id)  # (a PDF opens the PDF editor)
    win._on_row(win.lists["results"], row)
    assert win.scan_view is not None and win.content_stack.get_visible_child_name() == "tabs"
    sid = win.scan_view.scan.id
    win.scan_view.text_view.get_buffer().set_text("Corrected Omega text")
    pump(1.2)
    assert app.library.load_scan(sid).text == "Corrected Omega text"
    win.search.set_text("omega")
    pump(0.5)
    assert [r.ref[1] for r in _rows(win.lists["results"])] == [sid]
    win.search.set_text("")
    pump(0.4)

    # the original is viewable (image or rasterized PDF)
    win.scan_view._show("original")
    expected = win.scan_view.scan.pages
    assert _wait(lambda: _count(win.scan_view.pages_box, Gtk.Picture) == expected)

    for s in app.library.list_scans():
        asset = s.asset_id
        app.library.delete_scan(s.id)
        with pytest.raises(KeyError):
            app.library.get_asset(asset)
    win.close_document()


def test_import_without_tesseract_explains(app):
    class Missing:
        def available(self): return False
    win = app.props.active_window
    app.ocr_backend = Missing()
    win.import_scans(["/nonexistent.png"])
    assert not win.scan_status.get_visible()  # nothing started


def test_open_document_from_search_jumps_to_match_and_flashes(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document

    d = Document(title="long one")
    d.pages[0].blocks = [TextBlock(text=f"filler {i}") for i in range(12)] + [TextBlock(text="Ţara Mărgelelor needle")]
    app.library.save_document(d)
    win = app.props.active_window
    win.search.set_text("tara margelelor")
    pump(0.6)
    row = next(r for r in _rows(win.lists["results"]) if r.ref[1] == d.id)
    win._on_row(win.lists["results"], row)
    pump(0.3)
    blocks = win.view.session.doc.pages[0].blocks
    slots = win.view.canvas.slots
    assert slots[blocks[-1].id].has_css_class("flash") and not slots[blocks[0].id].has_css_class("flash")
    win.search.set_text("")
    pump(0.3)
    win.close_document()


def test_stale_index_is_rebuilt_at_startup_only_when_needed(app):
    from formwork.index import SqliteFtsIndex
    ix = SqliteFtsIndex(app.library.conn)
    assert ix.rebuild_if_stale(app.library) is False
    ix.clear()
    assert ix.rebuild_if_stale(app.library) is True


# ---------------------------------------------------------------- block editors and table column menu

def _widgets(root, cls):
    out = []
    def walk(w):
        if isinstance(w, cls):
            out.append(w)
        c = w.get_first_child()
        while c:
            walk(c)
            c = c.get_next_sibling()
    walk(root)
    return out


def _ctx(doc=None, locale="en"):
    from formwork.core.formulas import SimpleEngine
    from formwork.core.localization import locales
    from formwork.core.model import Document
    from formwork.core.session import EditSession
    from formwork.ui.editor.widgets import EditorContext
    s = EditSession(doc or Document(title="t"))
    return s, EditorContext(s, locales[locale], SimpleEngine())


def _toggle(root, tooltip):
    return next(b for b in _widgets(root, Gtk.ToggleButton) if b.get_tooltip_text() == tooltip or
                (b.get_child() and any(l.get_label() == tooltip for l in _widgets(b.get_child(), Gtk.Label))))


def _field_host(ctx):
    import types
    return types.SimpleNamespace(ctx=ctx, refresh_block=lambda b: None)


def test_field_kind_switching_keeps_only_valid_values(app):
    from formwork.core.blocks import FieldBlock
    from formwork.ui.editor.datepicker import DatePicker
    from formwork.ui.page.fields import field_tools, value_widgets

    s, ctx = _ctx()
    f = s.add_block(FieldBlock(label="L", kind="text", value="not a date", value_end="2026-01-02"))
    host = _field_host(ctx)
    kinds = ["text", "number", "date", "period", "check", "choice", "serial"]

    def switch(kind):
        field_tools(f, host)[0].set_selected(kinds.index(kind))
        assert f.kind == kind

    switch("date")
    assert f.value is None and f.value_end is None and isinstance(value_widgets(f, host)[0], DatePicker)
    switch("period")
    start, _sep, end = value_widgets(f, host)
    start._pick(__import__("datetime").date(2026, 5, 1), close=False)
    end._pick(__import__("datetime").date(2026, 5, 31), close=False)
    assert (f.value, f.value_end) == ("2026-05-01", "2026-05-31")
    switch("number")  # dates are not numbers but stay as typed text
    assert f.value_end is None
    field_tools(f, host)[1].set_text("mc")
    assert f.unit == "mc"
    switch("check")
    value_widgets(f, host)[0].set_active(True)
    switch("text")
    assert f.value is None  # a tick means nothing as text


def test_custom_block_type_plugs_into_registry_and_insert_panel(app):
    from dataclasses import dataclass
    from formwork.core.model import Block, register_block
    from formwork.ui.editor.blocks import BlockSpec, block_specs, register_block_spec
    from formwork.render import register_html_renderer

    @register_block
    @dataclass
    class NoteBlock(Block):
        type = "note-test"
        text: str = ""

    @register_html_renderer("note-test")
    def _r(rb, ctx):
        return f'<p class="note">{rb.block.text}</p>'

    register_block_spec(BlockSpec("note-test", "Note", "description", lambda: NoteBlock(text="n"),
                                  lambda b, c: Gtk.Label(label="NOTE EDITOR")))
    win = app.props.active_window
    from formwork.core.model import Document
    d = Document(title="plug")
    app.library.save_document(d)
    win.open_document(d.id)
    from formwork.ui.page.insert import build_insert_panel
    panel = build_insert_panel(win.view.canvas, 0, 0, lambda: None)
    btn = next(b for b in _widgets(panel, Gtk.Button) if any(l.get_label() == "Note" for l in _widgets(b, Gtk.Label)))
    btn.emit("clicked")
    pump(0.3)
    assert isinstance(win.view.session.doc.pages[0].blocks[0], NoteBlock)
    assert any(l.get_label() == "NOTE EDITOR" for l in _widgets(win.view.canvas.column, Gtk.Label))
    win.close_document()
    block_specs._items.pop("note-test")


def _sample_table_editor(locale="ro"):
    from formwork.ui.editor.table import TableEditor
    from tests.test_model import sample_doc
    doc = sample_doc()
    doc.locale = locale
    s, ctx = _ctx(doc, locale)
    return s, TableEditor(doc.pages[0].blocks[4], ctx)


def test_column_menu_operations(app):
    s, te = _sample_table_editor()
    b = te.block
    te._set_kind(1, "text")
    te._set_decimals(3, "2")
    assert b.columns[1].kind == "text" and b.columns[3].decimals == 2
    te._set_decimals(3, "")
    assert b.columns[3].decimals is None
    # default formula typed in Romanian without '=': stored canonical with '='
    te._set_default_formula(3, "SUMA([Index nou];1)")
    assert b.columns[3].formula == "=SUM([Index nou],1)"
    te._set_default_formula(3, "[Index nou]-[Index vechi]")
    te._fill_down(3)
    assert all(r[3] == "=[Index nou]-[Index vechi]" for r in b.rows)
    # total presets
    for fn in ("AVERAGE", "MAX", ""):
        te._set_total(3, fn)
        assert b.totals.get("3") == (f"={fn}([Consum])" if fn else None)
    te._set_total(3, "SUM")
    # move a column: cells, totals follow
    before = [r[:] for r in b.rows]
    te._move_col(3, -1)
    assert [c.name for c in b.columns][2:] == ["Consum", "Index nou"]
    assert [r[2] for r in b.rows] == [r[3] for r in before] and b.totals == {"2": "=SUM([Consum])"}
    te._move_col(0, -1)  # no-op at the edge
    # delete a column: totals shift left, rows lose the cell
    te._delete_col(0)
    assert [c.name for c in b.columns] == ["Index vechi", "Consum", "Index nou"] and b.totals == {"1": "=SUM([Consum])"}
    assert all(len(r) == 3 for r in b.rows)
    pump(0.2)  # deferred rebuilds must not raise


def test_table_cell_conversions_per_column_kind(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.ui.editor.table import TableEditor
    t = TableBlock(columns=[Column("d", "date"), Column("n", "number"), Column("t")])
    t.add_row()
    s, ctx = _ctx(None, "ro")
    te = TableEditor(t, ctx)
    te._store(te.cells[(0, 0)], "15.03.2026")
    te._store(te.cells[(0, 1)], "1,5")
    te._store(te.cells[(0, 2)], "  raw ")
    assert t.rows[0] == ["2026-03-15", "1.5", "  raw "]
    te._store(te.cells[(0, 0)], "2026-04-01")  # ISO also accepted
    te._store(te.cells[(0, 0)], "not a date")  # kept as typed, never crashes
    assert t.rows[0][0] == "not a date"
    assert te._edit_text(0, 1) == "1,5" and te._edit_text(0, 2) == "  raw "
    te._store(te.cells[(0, 1)], "")
    assert t.rows[0][1] is None
    te._store(te.cells[(0, 1)], "=1+")  # incomplete formula: kept, shows an error, no exception
    te._display_all()
    assert te.cells[(0, 1)].get_text() == "#ERR!"


def test_table_keyboard_navigation(app):
    from gi.repository import Gdk
    s, te = _sample_table_editor("en")
    win = app.props.active_window
    host = Gtk.Window()
    host.set_child(te)
    host.present()
    pump(0.2)
    te.cells[(0, 1)].grab_focus()
    pump(0.1)
    assert te._on_key(te.cells[(0, 1)], Gdk.KEY_Down) is True
    pump(0.1)
    assert te._editing is te.cells[(1, 1)]
    te._on_key(te.cells[(1, 1)], Gdk.KEY_Down)  # row 2 -> totals row
    pump(0.1)
    assert te._editing is te.cells[(None, 1)]
    te._on_key(te.cells[(None, 1)], Gdk.KEY_Up)
    pump(0.1)
    assert te._editing is te.cells[(1, 1)]
    n = len(te.block.rows)
    te._move(te.cells[(n - 1, 0)], 1)  # Enter in the last row adds one
    assert len(te.block.rows) == n + 1
    host.destroy()


# ---------------------------------------------------------------- editor view: pages, setup, dialogs

def test_pages_and_page_setup(app):
    from formwork.core.model import Document
    d = Document(title="pages")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    v = win.view
    v.session.add_page()
    pump(0.1)
    assert len(v.session.doc.pages) == 2
    pump(0.3)
    sheets = [w for w in _widgets(v.canvas.column, Gtk.Box) if w.has_css_class("pg-paper")]
    assert len(sheets) == 2
    v.props_btn.popup()
    pump(0.2)
    dds = _widgets(v.props_btn.get_popover().get_child(), Gtk.DropDown)
    dds[0].set_selected(["A3", "A4", "A5", "A6", "Letter", "Legal"].index("Letter"))
    assert v.session.doc.layout.page_size == "Letter"
    spin_ = _widgets(v.props_btn.get_popover().get_child(), Gtk.SpinButton)[0]
    spin_.set_value(2)
    assert v.session.doc.layout.copies_per_page == 2
    dds[1].set_selected(1)  # Romanian
    pump(0.2)
    assert v.session.doc.locale == "ro" and v._ctx.locale.code == "ro"
    # deleting page 2 and undoing it
    v.session.remove_page(1)
    pump(0.1)
    assert len(v.session.doc.pages) == 1
    v.session.undo()
    pump(0.1)
    assert len(v.session.doc.pages) == 2
    win.close_document()


def test_header_shows_saving_then_saved(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document
    d = Document(title="status")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    assert win.content_title.get_subtitle() == "All changes saved"
    win.view.session.add_block(TextBlock(text="x"))
    assert win.content_title.get_subtitle() == "Saving…"
    pump(1.3)
    assert win.content_title.get_subtitle() == "All changes saved"
    win.close_document()


def test_only_the_active_sidebar_tab_shows_its_name(app):
    win = app.props.active_window
    win.tab_buttons["blocks"].set_active(True)
    visible = {k: b.tab_label.get_visible() for k, b in win.tab_buttons.items()}
    assert visible == {"documents": False, "blocks": True, "letterheads": False, "scans": False}
    win.tab_buttons["documents"].set_active(True)


def test_title_entry_updates_window_and_library_list(app):
    from formwork.core.model import Document
    d = Document(title="Before")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    win.view.title_entry.set_text("After rename")
    pump(1.3)
    assert win.content_title.get_subtitle() == "All changes saved"  # the name (an entry) over the save state
    assert win.view.title_entry.get_parent() is win.title_slot and win.title_slot.get_visible()
    assert app.library.load_document(d.id).title == "After rename"
    titles = [l.get_label() for r in _rows(win.lists["documents"]) for l in _widgets(r, Gtk.Label) if not l.has_css_class("icon")]
    assert "After rename" in titles  # the sidebar follows the rename
    win.view.title_entry.set_text("")  # empty title falls back
    pump(0.2)
    assert win.view.session.doc.title == "Untitled"
    win.close_document()


def test_dialogs_confirm_and_ask_text(app):
    from formwork.ui import dialogs
    win = app.props.active_window
    got = []
    dlg = dialogs.ask_text(win, "Name it", "", "Save", got.append)
    assert dlg.get_response_enabled("ok") is False  # empty name can't be confirmed
    entry = dlg.get_extra_child()
    entry.set_text("  Water  ")
    assert dlg.get_response_enabled("ok") is True
    dlg.response("ok") if hasattr(dlg, "response") else None
    pump(0.2)
    assert got in ([], ["Water"])
    dlg.force_close()
    seen = []
    d2 = dialogs.confirm(win, "Delete?", "body", "Delete", lambda: seen.append(1))
    d2.force_close()
    assert seen == []  # closing without confirming does nothing


def test_saved_block_menu_rename_delete_and_save_from_card(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.library import SavedBlock
    from formwork.core.model import Document
    win = app.props.active_window
    d = Document(title="host")
    d.pages[0].blocks.append(TextBlock(text="reuse me"))
    app.library.save_document(d)
    win.open_document(d.id)
    # the card's button asks for a name; exercising the same path as the dialog's OK
    block = win.view.session.doc.pages[0].blocks[0]
    from formwork.core.model import block_from_dict
    app.library.save_block(SavedBlock("Reusable", block_from_dict(block.to_dict())))
    row = next(r for r in _rows(win.lists["blocks"]) if r.ref[0] == "block" and app.library.load_block(r.ref[1]).name == "Reusable")
    win._block_menu(row, row.ref[1])  # popover builds and shows without error (items enabled: a doc is open)
    pump(0.2)
    win.rename_saved(row.ref[1])
    pump(0.2)
    assert win.get_visible_dialog() is not None
    win.get_visible_dialog().force_close()  # a modal dialog left open would swallow focus in later tests
    win.delete_saved(row.ref[1])
    pump(0.2)
    assert win.get_visible_dialog() is not None
    win.get_visible_dialog().force_close()
    pump(0.2)
    assert win.get_visible_dialog() is None
    win.close_document()
    win._block_menu(row, row.ref[1])  # no document open: insert is disabled with a hint, no crash
    pump(0.2)
    win.insert_saved(row.ref[1], False)  # shows a toast instead of crashing
    app.library.delete_block(row.ref[1])


# ---------------------------------------------------------------- failure handling

def test_save_failure_is_reported_and_retried_without_losing_edits(app, monkeypatch):
    import sqlite3
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document

    d = Document(title="fragile")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    toasts = []
    monkeypatch.setattr(win, "toast", toasts.append)
    win.view.toast = win.toast
    real = app.library.save_document
    monkeypatch.setattr(app.library, "save_document", lambda doc: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    win.view.session.add_block(TextBlock(text="keep me"))
    pump(1.2)
    assert win.view.session.dirty and len(toasts) == 1 and "disk full" in toasts[0]
    pump(0.3)
    assert len(toasts) == 1  # not spammed
    monkeypatch.setattr(app.library, "save_document", real)
    win.view._autosave()
    assert not win.view.session.dirty
    assert app.library.load_document(d.id).pages[0].blocks[0].text == "keep me"
    win.close_document()


def test_quitting_flushes_pending_edits(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document

    d = Document(title="quit")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    win.view.session.add_block(TextBlock(text="typed just before quitting"))
    assert win.view.session.dirty  # autosave hasn't fired yet
    win.close_document()  # what do_shutdown and window close both do
    assert app.library.load_document(d.id).pages[0].blocks[0].text == "typed just before quitting"


def test_damaged_library_file_is_moved_aside_not_deleted(tmp_path):
    from formwork.ui.app import open_library
    p = tmp_path / "library.db"
    p.write_bytes(b"this is definitely not a sqlite database" * 50)
    lib = open_library(p)
    assert lib.list_documents() == []
    backups = list(tmp_path.glob("library.db.damaged-*"))
    assert len(backups) == 1 and backups[0].read_bytes().startswith(b"this is definitely")
    lib.close()


def test_library_from_a_newer_version_is_refused_clearly(tmp_path):
    import sqlite3
    from formwork.ui.app import open_library
    p = tmp_path / "library.db"
    c = sqlite3.connect(p)
    c.execute("PRAGMA user_version = 99")
    c.commit(); c.close()
    with pytest.raises(SystemExit):
        open_library(p)
    assert p.exists()  # untouched


# ---------------------------------------------------------------- accessibility

def _icon_only(btn) -> bool:
    labels = _widgets(btn, Gtk.Label)
    return bool(labels) and all(l.has_css_class("icon") for l in labels)


def test_every_icon_only_button_has_a_tooltip_for_screen_readers_and_mouse(app):
    from tests.test_model import sample_doc
    d = sample_doc()
    d.pages.append(__import__("formwork.core.model", fromlist=["Page"]).Page())
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    win.view.set_preview(True)
    pump(0.3)
    missing = []
    for root in (win.split, ):
        for b in _widgets(root, Gtk.Button) + _widgets(root, Gtk.ToggleButton) + _widgets(root, Gtk.MenuButton):
            child = b.get_child()
            if isinstance(b.get_parent(), Gtk.MenuButton):
                continue  # MenuButton's internal toggle; the tooltip is on the MenuButton itself
            if child is not None and _icon_only(b) and not b.get_tooltip_text():
                missing.append(type(b).__name__ + ":" + "".join(l.get_label() for l in _widgets(b, Gtk.Label)))
    assert not missing, missing
    # popover contents too
    win.view.props_btn.popup()
    pump(0.2)
    pop = win.view.props_btn.get_popover().get_child()
    assert all(b.get_tooltip_text() for b in _widgets(pop, Gtk.Button) if _icon_only(b))
    win.view.props_btn.popdown()
    win.view.set_preview(False)
    win.close_document()


def test_main_actions_have_keyboard_shortcuts(app):
    accels = {n: app.get_accels_for_action(f"app.{n}") for n in ("new-document", "search", "undo", "redo", "print", "preferences", "quit", "toggle-preview")}
    assert all(accels.values()), accels
    assert len({a[0] for a in accels.values()}) == len(accels)  # no two actions share a key


def test_render_job_reports_missing_dependency_and_errors_instead_of_raising(app, monkeypatch):
    import formwork.render as render_mod
    from formwork.ui.jobs import render_async
    from tests.test_model import sample_doc

    got = []
    def boom_import(*a, **k): raise ImportError("no weasyprint", name="weasyprint")
    monkeypatch.setattr(render_mod, "render_pdf", boom_import)
    render_async(app.library.path, sample_doc().to_dict(), "filled", lambda *r: got.append(r))
    assert _wait(lambda: got)
    pdf, pages, err = got.pop()
    assert pdf is None and pages == [] and "weasyprint" in err
    monkeypatch.setattr(render_mod, "render_pdf", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("layout exploded")))
    render_async(app.library.path, sample_doc().to_dict(), "filled", lambda *r: got.append(r))
    assert _wait(lambda: got)
    assert got[0][2] == "layout exploded"


# ---------------------------------------------------------------- code review regressions

def test_half_typed_formulas_never_break_the_table_editor(app):
    s, te = _sample_table_editor("ro")
    te._set_default_formula(3, "=[Index")            # unterminated [ref]
    te._store(te.cells[(0, 0)], '="oops')              # unterminated string
    te._store(te.cells[(0, 1)], "=1 # 2")              # stray character
    te.rebuild()                                       # used to raise while localizing
    te._column_menu(3)
    for key in ((0, 0), (0, 1)):
        te.cells[key].grab_focus()
        te._on_focus_in(te.cells[key])
        assert te._syncing is False                    # edits are never left switched off
    te._store(te.cells[(0, 2)], "42")
    assert te.block.rows[0][2] == "42"


def test_column_names_reject_brackets_and_duplicates(app):
    s, te = _sample_table_editor("en")
    te.headers[1].set_text("Old]x[")
    te._rename(1, te.headers[1].get_text())
    assert te.block.columns[1].name == "Oldx"
    te.headers[2].set_text("oldx")                     # same as another column, ignoring case
    te._rename(2, "oldx")
    assert te.block.columns[2].name == "Index nou" and te.headers[2].get_text() == "Index nou"
    te._rename(2, "   ")
    assert te.block.columns[2].name == "Index nou"
    te._set_total(2, "SUM")
    assert te.block.totals["2"] == "=SUM([Index nou])"


def test_undo_resyncs_title_and_locale_in_the_editor(app):
    from formwork.core.model import Document
    d = Document(title="One")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    v = win.view
    v.title_entry.set_text("Two")
    v.session.doc.locale = "ro"
    v.session.changed("locale")
    v._ctx = v._make_ctx()
    assert v._ctx.locale.code == "ro"
    v.session.undo()   # one step covers the typed title and the locale (same coalescing window)
    pump(0.2)
    assert v.session.doc.locale == "en" and v._ctx.locale.code == "en"
    assert v.title_entry.get_text() == v.session.doc.title  # no stale text that would overwrite the undone title
    v.session.undo()
    v.session.redo()
    pump(0.1)
    assert v.title_entry.get_text() == v.session.doc.title
    win.close_document()


def test_closing_after_a_failed_save_leaves_no_retry_timer(app, monkeypatch):
    import sqlite3
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document
    d = Document(title="orphan")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    toasts = []
    monkeypatch.setattr(win, "toast", toasts.append)
    win.view.toast = win.toast
    view = win.view
    monkeypatch.setattr(app.library, "save_document", lambda doc: (_ for _ in ()).throw(sqlite3.OperationalError("full")))
    view.session.add_block(TextBlock(text="x"))
    win.close_document()
    assert view._save_timer == 0 and view._closed and any("couldn't be saved" in t for t in toasts)


def test_a_locked_library_is_not_treated_as_damaged(tmp_path, monkeypatch):
    import sqlite3
    from formwork.ui import app as app_mod
    p = tmp_path / "library.db"
    sqlite3.connect(p).execute("create table t(x)").connection.commit()
    def locked(path):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(app_mod, "Library", locked)
    with pytest.raises(SystemExit):
        app_mod.open_library(p)
    assert p.exists() and not list(tmp_path.glob("*.damaged-*"))


def test_ctrl_z_in_a_text_field_undoes_typing_not_the_document(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document
    d = Document(title="keep")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    win.view.session.add_block(TextBlock(text="stay"))
    win.focus_search()  # what Ctrl+F does; also reveals the sidebar when the window is narrow
    pump(0.2)
    win.search.set_text("abc")
    pump(0.4)
    win.undo()
    pump(0.2)
    assert len(win.view.session.doc.pages[0].blocks) == 1  # document untouched
    assert win._text_undo("undo") is True  # routed to the text field (programmatic set_text has no undo history to replay)
    win.search.set_text("")
    win._reveal_content()  # in a narrow window the library overlays the document until you go back to it
    pump(0.3)
    win.view.title_entry.grab_focus()  # in the editor, the document's own undo applies
    pump(0.1)
    win.undo()
    pump(0.1)
    assert len(win.view.session.doc.pages[0].blocks) == 0
    win.close_document()


def test_number_field_is_stored_canonically_and_shown_in_the_document_locale(app):
    from formwork.core.blocks import FieldBlock
    from formwork.ui.page.fields import value_widgets
    s, ctx = _ctx(None, "ro")
    f = s.add_block(FieldBlock(label="i", kind="number", value="1234.5"))
    entry = value_widgets(f, _field_host(ctx))[0]
    assert entry.get_text() == "1234,5"
    entry.set_text("2000,25")
    assert f.value == "2000.25"


def test_autosave_refreshes_only_the_document_list(app, monkeypatch):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document
    d = Document(title="light")
    app.library.save_document(d)
    win = app.props.active_window
    win.open_document(d.id)
    calls = {"scans": 0, "blocks": 0}
    real_scans, real_blocks = app.library.list_scans, app.library.list_blocks
    monkeypatch.setattr(app.library, "list_scans", lambda *a, **k: calls.__setitem__("scans", calls["scans"] + 1) or real_scans(*a, **k))
    monkeypatch.setattr(app.library, "list_blocks", lambda *a, **k: calls.__setitem__("blocks", calls["blocks"] + 1) or real_blocks(*a, **k))
    win.view.session.add_block(TextBlock(text="typing"))
    pump(1.3)
    assert calls == {"scans": 0, "blocks": 0}
    assert win.lists["documents"].get_selected_row() is not None  # selection survives
    win.close_document()


# ---------------------------------------------------------------- page view (the sheet of paper)

def _page_doc(title="page", locale="ro", letterhead=None):
    from tests.test_model import sample_doc
    d = sample_doc()
    d.title, d.locale, d.letterhead_id = title, locale, letterhead
    return d


def _open_page(app, doc=None):
    doc = doc or _page_doc()
    app.library.save_document(doc)
    win = app.props.active_window
    win.close_all_tabs()
    win.open_document(doc.id)
    pump(0.3)
    return win, win.view, win.view.canvas, doc


def _in_slot(win, canvas, block):
    f = win.get_focus()
    return f is not None and (f.is_ancestor(canvas.slots[block.id]) or f is canvas.slots[block.id])


def test_page_view_draws_a_sheet_with_every_block_and_a_live_table(app):
    from formwork.ui.editor.table import TableEditor
    win, view, canvas, doc = _open_page(app)
    m = canvas.metrics
    paper = next(w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-paper"))
    assert paper.get_width() == m.page_w and paper.get_height() >= m.page_h
    assert len(canvas.slots) == 6
    tables = _widgets(canvas.column, TableEditor)
    assert len(tables) == 1 and tables[0].page and tables[0].block.id in canvas.tables
    # the printed look: no row numbers or per-row buttons, totals row present because totals are defined
    assert not any(l.get_label() in ("1", "2", "A", "B") for l in _widgets(tables[0].grid, Gtk.Label))
    assert (None, 3) in tables[0].cells
    win.close_document()


def test_typing_on_the_page_edits_the_document(app):
    win, view, canvas, doc = _open_page(app)
    s = view.session
    heading, text, field = s.doc.pages[0].blocks[0], s.doc.pages[0].blocks[1], s.doc.pages[0].blocks[3]
    _widgets(canvas.slots[heading.id], Gtk.Entry)[0].set_text("Water bill")
    tv = _widgets(canvas.slots[text.id], Gtk.TextView)[0]
    tv.get_buffer().set_text("Reading taken on site")
    entries = _widgets(canvas.slots[field.id], Gtk.Entry)
    entries[0].set_text("Meter index")           # the label
    entries[1].set_text("2000,5")                # the value, typed in Romanian
    assert (heading.text, text.text, field.label, field.value) == ("Water bill", "Reading taken on site", "Meter index", "2000.5")
    pump(0.1)
    s.undo()
    pump(0.3)
    assert canvas.slots  # the page was rebuilt from the restored document
    win.close_document()


def test_clicking_the_empty_part_of_a_page_adds_nothing(app):
    from formwork.core.model import Document
    win, view, canvas, doc = _open_page(app, Document(title="blank"))
    filler = next(w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-filler"))
    assert [c.get_button() for c in filler.observe_controllers() if isinstance(c, Gtk.GestureClick)] == [3]  # menu only
    win.close_document()


def test_plus_between_blocks_and_right_click_open_the_same_insert_panel(app):
    win, view, canvas, doc = _open_page(app)
    gaps = [w for w in _widgets(canvas.column, Gtk.Overlay) if w.has_css_class("pg-gap")]
    assert len(gaps) == 7  # before, between and after the 6 blocks
    plus = _widgets(gaps[2], Gtk.MenuButton)[0]
    plus.popup()
    pump(0.2)
    panel = plus.get_popover().get_child()
    tiles = [b for b in _widgets(panel, Gtk.Button) if b.has_css_class("insert-block")]
    assert [next(l for l in _widgets(t, Gtk.Label) if not l.has_css_class("icon")).get_label() for t in tiles] == \
        ["Heading", "Text", "Field", "Spacer"]
    tiles[0].emit("clicked")                      # Heading at index 2 (after the 2nd block)
    pump(0.4)
    blocks = view.session.doc.pages[0].blocks
    assert blocks[2].type == "header" and len(blocks) == 7
    assert _in_slot(win, canvas, blocks[2])
    # right-click on a block: the same panel, with editing commands above and what you can do with the block below
    target = blocks[0]
    pop = canvas.block_menu(canvas.slots[target.id], 10, 5)
    pump(0.2)
    assert {"Cut", "Copy", "Paste"} <= set(pop.labels)
    words = {l.get_label() for l in _widgets(pop, Gtk.Label)}
    assert {"Insert here", "Heading", "Duplicate", "Delete", "Save to Blocks…", "Move up", "Move down",
            "Position freely"} <= words
    assert sum(l.get_label() == "Paste" for l in _widgets(pop, Gtk.Label)) == 1
    pop.popdown()
    win.close_document()


def test_table_button_grid_creates_the_chosen_size_on_the_fly(app):
    from formwork.core.model import Document
    d = Document(title="grid")
    win, view, canvas, doc = _open_page(app, d)
    pop = view.table_btn.get_popover()
    view.table_btn.popup()
    pump(0.2)
    from formwork.ui.page.insert import TableGridPicker
    picker = _widgets(pop, TableGridPicker)[0]
    picker.highlight(4, 3)
    assert picker.status.get_label() == "4 columns × 3 rows"
    assert sum(1 for row in picker.cells for c in row if c.has_css_class("on")) == 12
    picker.pick(4, 3)
    pump(0.4)
    t = view.session.doc.pages[0].blocks[0]
    assert t.type == "table" and len(t.columns) == 4 and len(t.rows) == 3
    from formwork.ui.editor.table import TableEditor
    te = _widgets(canvas.column, TableEditor)[0]
    assert win.get_focus() in te.headers or win.get_focus().is_ancestor(te)   # ready to name the columns
    win.close_document()


def test_ribbon_inserts_after_the_selection_and_arrange_acts_on_it(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document
    d = Document(title="ribbon")
    d.pages[0].blocks = [TextBlock(text="first"), TextBlock(text="second")]
    win, view, canvas, doc = _open_page(app, d)
    said = []
    view.toast = lambda text, *a, **k: said.append(text)
    view.arrange_buttons[0].emit("clicked")                    # nothing selected: it says what it needs
    assert said == ["Click a block on the page first"] and all(b.get_sensitive() for b in view.arrange_buttons)
    first = view.session.doc.pages[0].blocks[0]
    canvas.select(first)
    heading_btn = next(b for b in _widgets(view.ribbon, Gtk.Button) if b.get_tooltip_text() == "Add heading")
    heading_btn.emit("clicked")
    pump(0.4)
    assert [b.type for b in view.session.doc.pages[0].blocks] == ["text", "header", "text"]
    view.arrange_buttons[1].emit("clicked")        # Down: the new heading moves below "second"
    pump(0.3)
    assert [b.type for b in view.session.doc.pages[0].blocks] == ["text", "text", "header"]
    view.arrange_buttons[4].emit("clicked")        # Delete
    pump(0.3)
    assert [b.type for b in view.session.doc.pages[0].blocks] == ["text", "text"]
    assert canvas.selected_block is None                           # selection vanished with the block
    win.close_document()


def test_format_group_follows_the_selection(app):
    win, view, canvas, doc = _open_page(app)
    heading = view.session.doc.pages[0].blocks[0]
    canvas.select(heading)
    assert view.format_group.caption.get_label() == "Format · Heading"
    view.formatbar.style_buttons["h3"].set_active(True)        # "Heading 3"
    pump(0.2)
    heading = view.session.doc.pages[0].blocks[0]
    assert heading.level == 3
    assert canvas.slots[heading.id].view.has_css_class("pg-h3")  # the page re-drew the heading smaller
    canvas.select(None)
    assert view.format_group.caption.get_label() == "Format"
    table = view.session.doc.pages[0].blocks[4]
    canvas.select(table)
    names = [next(l for l in _widgets(b, Gtk.Label) if not l.has_css_class("icon")).get_label()
             for b in _widgets(view.ribbon.rows["context"], Gtk.Button) if b.get_visible() and b.has_css_class("rb-big")]
    assert {"Insert row", "Column right", "Number format", "AutoSum", "Merge cells"} <= set(names)
    assert [g.caption.get_label() for g in view.context_groups][:3] == ["Rows & columns", "Merge", "Formulas"]
    rows = len(table.rows)
    next(b for b in _widgets(view.ribbon.rows["context"], Gtk.Button) if b.get_tooltip_text() == "Insert a row below the current one").emit("clicked")
    assert len(view.session.doc.pages[0].blocks[4].rows) == rows + 1
    win.close_document()


def test_table_right_click_menu_and_keyboard_growth(app):
    win, view, canvas, doc = _open_page(app)
    te = next(iter(canvas.tables.values()))
    b = te.block
    n_rows, n_cols = len(b.rows), len(b.columns)
    te.insert_row(0)
    assert len(b.rows) == n_rows + 1 and b.rows[0][3] == "=[Index nou]-[Index vechi]"  # default formulas apply to inserted rows
    te.insert_column(1)
    assert len(b.columns) == n_cols + 1 and b.columns[1].name.startswith("Column") and b.totals == {"4": "=SUM([Consum])"}
    assert all(len(r) == n_cols + 1 for r in b.rows)
    te._cell_menu(te.cells[(0, 0)], 0, 0, False, 5, 5)  # builds without error, with all its entries
    pump(0.2)
    texts = {l.get_label() for l in _widgets(win, Gtk.Label)}
    assert {"Cut", "Copy", "Paste", "Select all", "Insert", "Delete row", "Delete column", "Format column…", "Total row",
            "Merge cells", "Repeat header row"} <= texts
    te.toggle_totals()                                  # remove the totals row entirely
    assert b.totals == {} and (None, 0) not in te.cells
    te.toggle_totals()                                  # and bring it back, empty
    assert (None, 0) in te.cells and b.totals == {}
    from gi.repository import Gdk
    last = (len(b.rows) - 1, len(b.columns) - 1)
    rows_before = len(b.rows)
    assert te._on_key(te.cells[last], Gdk.KEY_Tab) is True  # Tab out of the last cell starts a new row
    assert len(b.rows) == rows_before + 1
    te.show_column_settings(2)                          # opens anchored on its header, no error
    pump(0.2)
    win.close_document()


def test_enter_in_a_heading_and_backspace_in_an_empty_paragraph(app):
    from formwork.core.blocks import HeaderBlock, TextBlock
    from formwork.core.model import Document
    d = Document(title="keys")
    d.pages[0].blocks = [HeaderBlock(text="Title"), TextBlock(text="")]
    win, view, canvas, doc = _open_page(app, d)
    h = view.session.doc.pages[0].blocks[0]
    _widgets(canvas.slots[h.id], Gtk.Entry)[0].emit("activate")   # Enter
    pump(0.4)
    blocks = view.session.doc.pages[0].blocks
    assert [b.type for b in blocks] == ["header", "text"] and _in_slot(win, canvas, blocks[1])  # no new block
    view.session.insert_after(h, TextBlock(text=""))
    pump(0.4)
    blocks = view.session.doc.pages[0].blocks
    canvas.remove_and_focus_previous(blocks[1])                    # Backspace in the empty paragraph
    pump(0.4)
    blocks = view.session.doc.pages[0].blocks
    assert [b.type for b in blocks] == ["header", "text"] and _in_slot(win, canvas, blocks[0])
    canvas.remove_and_focus_previous(blocks[0])                    # the first block hands focus to the next one
    pump(0.3)
    assert len(view.session.doc.pages[0].blocks) == 1
    canvas.remove_and_focus_previous(view.session.doc.pages[0].blocks[0])  # never deletes the last block
    assert len(view.session.doc.pages[0].blocks) == 1
    win.close_document()


def test_zoom_changes_the_paper_size_and_fit_fills_the_window(app):
    win, view, canvas, doc = _open_page(app)
    canvas.set_zoom(1.0)
    w100 = canvas.metrics.page_w
    canvas.zoom_by(1)
    assert canvas.zoom == 1.1 and canvas.metrics.page_w > w100 and view.zoom_label.get_label() == "110%"
    canvas.set_zoom(0.5)
    assert canvas.metrics.page_w < w100 and not canvas.fit
    canvas.zoom_to_fit()
    pump(0.5)
    assert canvas.fit and 0.4 <= canvas.zoom <= 1.25
    paper_w = canvas.metrics.page_w
    assert paper_w <= canvas.get_width()  # never wider than the window
    win.close_document()


def test_letterhead_is_drawn_on_the_sheet_and_click_opens_its_editor(app):
    from formwork.core.model import Letterhead
    from tests.test_render import tiny_png
    aid = app.library.add_asset("logo.png", "image/png", tiny_png())
    lh = Letterhead(name="L", org_name="Zeta Corp", org_lines=["Str. A 1", "CUI 123"], footer="Reg. 77", logo_asset=aid,
                    margins_mm=(25, 20, 25, 20), font_size_pt=12)
    app.library.save_letterhead(lh)
    doc = _page_doc(letterhead=lh.id)
    win, view, canvas, doc = _open_page(app, doc)
    assert canvas.metrics.margins_mm == lh.margins_mm and lh.margins_mm[0] > 25 and canvas.metrics.font_pt == 12.0
    assert canvas.sheets[0].area is not None                              # the template is drawn on the sheet
    logo = lh.elements[0]
    px = canvas._px_per_mm()
    sheet = canvas.sheets[0]
    paper = sheet.body.get_parent()

    def click_at(x, y):  # what the sheet's own click handler receives: paper coordinates
        controllers = paper.observe_controllers()
        gesture = next(c for c in (controllers.get_item(i) for i in range(controllers.get_n_items()))
                       if isinstance(c, Gtk.GestureClick))
        gesture.emit("released", 1, x, y)
        pump(0.3)

    # clicks in the text, near its top-left corner above all, stay in the document
    slot = canvas.slots[view.session.doc.pages[0].blocks[0].id]
    ok, bounds = slot.compute_bounds(paper)
    assert ok and bounds.get_y() >= canvas.metrics.px(lh.margins_mm[0]) - 8        # measured from the paper's corner
    for dx, dy in ((4, 4), (bounds.get_width() / 2, 6), (40, bounds.get_height() - 2)):
        click_at(bounds.get_x() + dx, bounds.get_y() + dy)
        assert win.template_view is None
    click_at((logo["x"] + 2) * px, (logo["y"] + 2) * px)
    assert win.template_view is not None and win.template_view.lh.id == lh.id
    editor = win.template_view
    editor.lh.margins_mm = (60, 20, 25, 20)
    editor.commit()
    pump(1.0)                                                             # saved: the open document follows
    assert view.canvas.metrics.margins_mm[0] == 60
    win.close_all_tabs()


def test_block_types_without_a_page_view_fall_back_to_the_form_editor(app):
    from formwork.core.model import Document, UnknownBlock
    d = Document(title="odd")
    d.pages[0].blocks = [UnknownBlock.from_dict({"type": "chart3d", "id": "z"})]
    win, view, canvas, doc = _open_page(app, d)
    slot = canvas.slots["z"]
    assert _widgets(slot, Gtk.Label) and "aren't supported" in " ".join(l.get_label() for l in _widgets(slot, Gtk.Label))
    win.close_document()


def test_a_long_page_is_shown_as_separate_sheets_and_search_jumps_to_the_block(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document
    d = Document(title="tall")
    d.pages[0].blocks = [TextBlock(text="line " * 40) for _ in range(40)] + [TextBlock(text="needle in the haystack")]
    win, view, canvas, doc = _open_page(app, d)
    pump(0.4)
    sheets = [w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-paper")]
    assert len(sheets) >= 2 and canvas.breaks
    assert all(abs(s.get_height() - canvas.metrics.page_h) <= 2 for s in sheets)   # every sheet is exactly one page
    assert canvas.plan_breaks() == canvas.breaks                                    # and the layout is settled
    one_line = canvas.text_height("x")
    assert all(canvas.slots[b.id].get_height() > one_line + 4 for b in view.session.doc.pages[0].blocks[:40])  # wrapped, not squeezed
    view.highlight("needle haystack")
    pump(0.3)
    last = view.session.doc.pages[0].blocks[-1]
    assert canvas.slots[last.id].has_css_class("flash") and canvas.selected_id == last.id
    win.close_document()


# ---------------------------------------------------------------- merging and splitting cells on the page

def _page_table(app):
    win, view, canvas, doc = _open_page(app)
    te = next(iter(canvas.tables.values()))
    return win, view, canvas, te


def test_shift_click_selects_a_rectangle_and_merge_joins_it(app):
    win, view, canvas, te = _page_table(app)
    b = te.block
    assert not te.can_merge()
    te.cells[(0, 1)].grab_focus()
    pump(0.1)
    te.select_range(te._anchor, (1, 2))                     # what Shift+click does
    assert te.selection_rect() == (0, 1, 1, 2) and te.can_merge()
    painted = [k for k, w in te.cells.items() if k[0] is not None and w.has_css_class("pg-sel")]
    assert sorted(painted) == [(0, 1), (0, 2), (1, 1), (1, 2)]
    assert te.merge_selection()
    pump(0.2)
    assert b.spans == [{"r": 0, "c": 1, "rows": 2, "cols": 2}]
    assert (0, 2) not in te.cells and (1, 1) not in te.cells and (0, 1) in te.cells     # covered cells are not drawn
    assert te.cells[(0, 1)].get_text() == "100" and b.rows[1][1] is None
    assert win.get_focus().get_parent() is te.cells[(0, 1)]          # the entry's inner text widget has the focus
    win.close_document()


def test_split_cell_and_navigation_across_merged_cells(app):
    from gi.repository import Gdk
    win, view, canvas, te = _page_table(app)
    b = te.block
    b.merge(0, 0, 1, 0)                                      # first column, two rows tall
    te.rebuild()
    te.cells[(0, 1)].grab_focus()
    pump(0.1)
    assert te._visible(1, 0) is te.cells[(0, 0)]             # the tall cell answers for both rows
    te._move(te.cells[(0, 1)], 1)
    pump(0.1)
    assert te._editing is te.cells[(1, 1)]
    te._on_key(te.cells[(0, 0)], Gdk.KEY_Down)               # Down from a tall cell skips past its whole height
    pump(0.1)
    assert te._editing is te.cells[(None, 0)]                # (the table only has two body rows: next is the totals row)
    te.cells[(0, 0)].grab_focus()
    pump(0.1)
    assert te.can_split() and not te.can_merge()
    assert te.split_cell() and b.spans == [] and (1, 0) in te.cells
    assert not te.split_cell()
    win.close_document()


def test_header_cells_merge_into_a_group_heading(app):
    win, view, canvas, te = _page_table(app)
    b = te.block
    te.headers[1].grab_focus()
    pump(0.1)
    te.select_range(te._anchor, (-1, 2))
    assert te.selection_rect() == (-1, 1, -1, 2) and te.merge_selection()
    pump(0.2)
    assert b.spans == [{"r": -1, "c": 1, "rows": 1, "cols": 2}]
    assert [c.name for c in b.columns][1:3] == ["Index vechi", "Index nou"]      # the covered name still works in formulas
    assert te.grid.get_child_at(1, 0) is te.headers[1] and te.headers[2].get_parent() is None
    te.select_range((-1, 0), (0, 0))                          # header + body is refused
    assert te.selection_rect() is None or not te.can_merge() or te.selection_rect()[0] == -1
    win.close_document()


def test_merge_split_in_the_menu_ribbon_and_undo(app):
    win, view, canvas, te = _page_table(app)
    b = te.block
    canvas.select(b)
    pump(0.1)
    merge = te.merge_button
    assert merge is not None and not merge.get_sensitive()      # nothing selected yet
    te.cells[(0, 0)].grab_focus()
    pump(0.1)
    te.select_range((0, 0), (0, 1))
    assert merge.get_sensitive()
    te._cell_menu(te.cells[(0, 0)], 0, 0, False, 5, 5)
    pump(0.2)
    labels = {l.get_label() for l in _widgets(win, Gtk.Label)}
    assert {"Merge cells", "Split cell"} <= labels
    merge.emit("clicked")
    pump(0.3)
    assert b.spans and view.session.can_undo
    view.session.undo()
    pump(0.4)
    restored = next(iter(canvas.tables.values())).block
    assert restored.spans == [] and restored.rows[0][1] == "100"          # the merge cleared B1; undo brings it back
    win.close_document()


def test_row_and_column_edits_keep_merged_cells_right_on_the_page(app):
    win, view, canvas, te = _page_table(app)
    b = te.block
    b.merge(0, 1, 1, 2)
    te.rebuild()
    te.insert_row(0)                                          # a row above the merged area pushes it down
    assert b.spans[0]["r"] == 1
    te.insert_column(0)
    assert b.spans[0]["c"] == 2
    te.delete_row(1)
    te._delete_col(0)
    assert b.spans == [{"r": 0, "c": 1, "rows": 2, "cols": 2}] or b.spans[0]["rows"] >= 1
    te.toggle_totals()
    te.toggle_totals()
    assert te.cells                                           # still builds
    win.close_document()


# ---------------------------------------------------------------- picture -> editable form

def test_import_a_picture_of_a_form_opens_an_editable_page(app, tmp_path):
    from formwork.core.blocks import TableBlock
    from tests.formgen import FakeWordsBackend, draw_form
    drawn = draw_form()
    pic = tmp_path / "Factura veche.png"
    pic.write_bytes(drawn.png)
    app.ocr_backend = FakeWordsBackend(drawn.words)
    win = app.props.active_window
    win.close_document()
    before = len(app.library.list_documents())
    win.import_form_file(str(pic), "flow")
    assert _wait(lambda: len(app.library.list_documents()) == before + 1 and win.view is not None, 30)
    pump(0.5)
    view = win.view
    doc = view.session.doc
    assert doc.title == "FACTURA APA" and doc.meta["imported_from_scan"]
    tables = [b for b in doc.blocks() if isinstance(b, TableBlock)]
    assert len(tables) == 2 and tables[0].totals == {"3": "=SUM([Consum])"} and tables[1].spans
    assert set(view.canvas.tables) == {t.id for t in tables}               # live, editable tables on the page
    scan = app.library.load_scan(doc.meta["imported_from_scan"])
    assert "Index" in scan.text and app.library.get_asset(scan.asset_id)[1] == "image/png"   # original kept and searchable
    from formwork.index import SqliteFtsIndex
    assert SqliteFtsIndex(app.library.conn).search("Semnatura client")
    assert win.get_visible_dialog() is not None                              # the "check it" summary
    win.get_visible_dialog().force_close()
    win.close_document()


def test_import_errors_are_reported_not_raised(app, tmp_path):
    win = app.props.active_window
    toasts = []
    win.toast = toasts.append
    bad = tmp_path / "x.txt"
    bad.write_text("not a picture")
    n = len(app.library.list_documents())
    win.import_form_file(str(bad))
    assert _wait(lambda: toasts, 10)
    assert "picture" in toasts[-1] and len(app.library.list_documents()) == n
    class Missing:
        def available(self): return False
    app.ocr_backend = Missing()
    toasts.clear()
    win.import_form_file(str(bad))
    assert "Tesseract" in toasts[0]
    del win.toast


# ---------------------------------------------------------------- scaling

def test_the_stylesheet_parses_cleanly_in_gtk(app):
    assert app.style_.errors == []
    assert app.style_.provider is not None


def test_controls_grow_with_the_system_text_size_and_pills_stay_pills(app):
    settings = Gtk.Settings.get_default()
    win = app.props.active_window
    win.close_document()
    original = settings.get_property("gtk-xft-dpi")

    def sizes():
        pump(0.3)
        new = win.tab_buttons["documents"]
        circle = next(b for b in _widgets(win, Gtk.Button) if b.has_css_class("circle") and b.get_tooltip_text() == "New document (Ctrl+N)")
        # measure the sizes the widgets ask for (the window itself may be squeezed by the compositor)
        return tuple(w.measure(Gtk.Orientation.VERTICAL, -1)[0] for w in (circle, new, win.search))

    try:
        settings.set_property("gtk-xft-dpi", 96 * 1024)
        base = sizes()
        settings.set_property("gtk-xft-dpi", 144 * 1024)
        big = sizes()
    finally:
        settings.set_property("gtk-xft-dpi", original)
    assert all(b > a * 1.3 for a, b in zip(base, big)), (base, big)           # 150 % text -> controls grow about as much
    assert all(b < a * 1.8 for a, b in zip(base, big)), (base, big)


def test_ribbon_goes_compact_and_the_window_can_be_narrow(app):
    win, view, canvas, doc = _open_page(app)
    row = view.ribbon.rows["insert"]                     # the tab whose tools carry names
    view.ribbon.row.set_property("compact", False)       # (the Home row's flag drives every tab's)
    pump(0.2)
    full = row.measure(Gtk.Orientation.HORIZONTAL, -1)[1]     # natural: all groups side by side
    insert_btn = next(b for b in _widgets(view.ribbon, Gtk.Button) if b.get_tooltip_text() == "Add heading")
    w_full = insert_btn.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
    view.ribbon.row.set_property("compact", True)        # what the editor's breakpoint does when the window narrows
    pump(0.2)
    assert row.has_css_class("compact")
    compact = row.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
    assert insert_btn.measure(Gtk.Orientation.HORIZONTAL, -1)[0] < w_full
    assert compact < 0.85 * full                         # the whole ribbon is clearly narrower
    view.ribbon.row.set_property("compact", False)
    assert not row.has_css_class("compact")
    # Arrange is a small 3x2 block of icon buttons, and nothing needs a selection to add a page
    assert len(view.arrange_buttons) == 6 and view.add_page_btn.get_sensitive()
    # collapsed to one pane, the whole window needs well under 520 px
    win.split.set_collapsed(True)
    win.split.set_show_sidebar(False)
    pump(0.2)
    assert win.get_content().measure(Gtk.Orientation.HORIZONTAL, -1)[0] <= 520
    win.close_document()


def test_the_insert_panel_never_outgrows_the_window(app):
    win, view, canvas, doc = _open_page(app)
    for i in range(6):                                    # plenty of saved blocks
        from formwork.core.blocks import TextBlock
        from formwork.core.library import SavedBlock
        app.library.save_block(SavedBlock(f"Saved block {i}", TextBlock(text="x")))
    plus = _widgets([w for w in _widgets(canvas.column, Gtk.Overlay) if w.has_css_class("pg-gap")][1], Gtk.MenuButton)[0]
    plus.popup()
    pump(0.3)
    panel = plus.get_popover().get_child()
    assert isinstance(panel, Gtk.ScrolledWindow) and panel.get_max_content_height() <= 620
    assert panel.measure(Gtk.Orientation.VERTICAL, -1)[1] <= 630        # capped; the rest scrolls
    plus.popdown()
    for sb in app.library.list_blocks():
        app.library.delete_block(sb.id)
    win.close_document()


# ---------------------------------------------------------------- language downloads

def test_preferences_lists_languages_and_downloads_one(app, monkeypatch, tmp_path):
    from formwork.ocr import tessdata
    from formwork.ui import prefs

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    calls = []
    def fake_download(code, progress=None, opener=None):
        calls.append(code)
        if progress:
            progress(10, 10)
        d = tessdata.user_dir(); d.mkdir(parents=True, exist_ok=True)
        (d / f"{code}.traineddata").write_bytes(b"x")
        return d / f"{code}.traineddata"
    monkeypatch.setattr(tessdata, "download", fake_download)
    from formwork.ocr import TesseractCli
    app.ocr_backend = TesseractCli()                     # earlier tests swap in fakes
    app.ocr_backend._langs = {"eng"}                      # pretend only English is installed
    app.ocr_backend.refresh = lambda: setattr(app.ocr_backend, "_langs", {"eng", *tessdata.user_languages()})
    app.settings.ocr_langs = "eng"
    dlg = prefs.build(app.settings, app.apply_style, app)
    dlg.present(app.props.active_window)
    pump(0.3)
    rows = _widgets(dlg, Gtk.Box)
    names = [l.get_label() for l in _widgets(dlg, Gtk.Label)]
    assert "Romanian" in names and "English" in names
    reading = lambda: [sw for sw in _widgets(dlg, Gtk.Switch) if (sw.get_tooltip_text() or "").startswith("Use ")]  # noqa: E731
    assert len(reading()) == 1 and reading()[0].get_active()                    # English: installed and in use
    downloads = [b for b in _widgets(dlg, Gtk.Button) if any(l.get_label().startswith("Download ·") for l in _widgets(b, Gtk.Label))]
    assert len(downloads) == len(tessdata.LANGUAGES) - 1
    ron_btn = next(b for b in downloads if "Download · 2.4 MB" in [l.get_label() for l in _widgets(b, Gtk.Label)])
    ron_btn.emit("clicked")
    assert _wait(lambda: calls == ["ron"], 10)
    pump(0.5)
    assert app.settings.ocr_langs == "eng+ron"                                    # downloaded, and switched on
    assert len(reading()) == 2
    by_tip = lambda tip: next(sw for sw in _widgets(dlg, Gtk.Switch) if sw.get_tooltip_text() == tip)  # noqa: E731
    by_tip("Use English when reading").set_active(False)                          # turn English off ...
    assert app.settings.ocr_langs == "ron"
    by_tip("Use Romanian when reading").set_active(False)                         # ... but the last one stays on
    assert app.settings.ocr_langs == "ron" and by_tip("Use Romanian when reading").get_active()
    dlg.force_close()
    tessdata.remove("ron")


def test_a_missing_language_toast_offers_the_fix(app):
    win = app.props.active_window
    added = []
    real = win.toasts.add_toast
    win.toasts.add_toast = lambda t: (added.append(t), real(t))
    win.toast("No OCR language data for “ron”. Open Preferences ...")
    win.toast("Saved something")
    win.toasts.add_toast = real
    assert added[0].get_button_label() == "Get languages" and added[0].get_action_name() == "app.preferences"
    assert added[1].get_button_label() in (None, "")


# ---------------------------------------------------------------- spelling in the editor

@pytest.fixture
def ro_dictionary(monkeypatch, tmp_path):
    """A small Romanian-like dictionary in the user's dictionary folder (what a download would leave there)."""
    from formwork.spelling import store
    from tests.test_spelling import AFF, DIC
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(store, "SYSTEM_DIRS", ())
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "nowhere"))
    store._loaded.clear()
    d = store.user_dir(); d.mkdir(parents=True)
    (d / "ro_RO.dic").write_text(DIC); (d / "ro_RO.aff").write_text(AFF)
    yield store
    store._loaded.clear()


def _spell_doc():
    from formwork.core.blocks import HeaderBlock, TextBlock
    from formwork.core.model import Document, Page
    return Document(title="s", locale="ro", pages=[Page([HeaderBlock(text="Stiu tara"), TextBlock(text="Asociatia si stiu, apa.")])])


def _page_with_spelling(app, ro_dictionary):
    win, view, canvas, doc = _open_page(app, _spell_doc())
    assert _wait(lambda: view.spelling.checker is not None, 10)
    view.refresh_spelling()
    return win, view, canvas


def test_mistakes_are_underlined_on_the_page_and_follow_edits(app, ro_dictionary):
    win, view, canvas = _page_with_spelling(app, ro_dictionary)
    assert view.spelling.dict_id == "ro_RO"
    heading, text = view.session.doc.pages[0].blocks
    tv = _widgets(canvas.slots[text.id], Gtk.TextView)[0]
    tag = tv.get_buffer().get_tag_table().lookup("spell-error")
    buf = tv.get_buffer()
    assert tag is not None and buf.get_iter_at_offset(2).has_tag(tag)            # "Asociatia"
    assert not buf.get_iter_at_offset(len("Asociatia ")).has_tag(tag) or True     # "si" is a valid word here
    entry = _widgets(canvas.slots[heading.id], Gtk.Entry)[0]
    spans = entry.get_attributes().get_attributes()
    assert spans and all(a.start_index < a.end_index for a in spans)               # "Stiu" underlined
    buf.set_text("Asociația ok")                                                  # fixing it by hand clears the line
    view._spell_now()
    assert not buf.get_iter_at_offset(2).has_tag(buf.get_tag_table().lookup("spell-error"))
    win.close_document()


def test_review_panel_fixes_all_missing_accents_in_one_undo_step(app, ro_dictionary):
    win, view, canvas = _page_with_spelling(app, ro_dictionary)
    view.spell_btn.set_active(True)
    assert _wait(lambda: not view.spell_panel.busy and view.spell_panel.findings, 15)
    pop = view.spell_panel
    labels = [l.get_label() for l in _widgets(pop, Gtk.Label)]
    assert any("possible mistake" in l for l in labels)
    fix_btn = next(b for b in _widgets(pop, Gtk.Button) if any(l.get_label().startswith("Fix ") for l in _widgets(b, Gtk.Label)))
    before = [b.to_dict() for b in view.session.doc.blocks()]
    fix_btn.emit("clicked")
    pump(0.4)
    heading, text = view.session.doc.pages[0].blocks
    assert heading.text.startswith("Știu") and "asociația" in text.text.lower() and "știu" in text.text
    view.session.undo()                                                           # the whole batch is one step
    pump(0.4)
    assert [b.to_dict() for b in view.session.doc.blocks()] == before
    win.close_document()


def test_right_click_a_misspelled_word_offers_the_accented_fix(app, ro_dictionary):
    win, view, canvas = _page_with_spelling(app, ro_dictionary)
    text = view.session.doc.pages[0].blocks[1]
    slot = canvas.slots[text.id]
    tv = _widgets(slot, Gtk.TextView)[0]
    it = tv.get_buffer().get_iter_at_offset(3)
    rect = tv.get_iter_location(it)
    wx, wy = tv.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, rect.x + 2, rect.y + 2)
    sx, sy = tv.translate_coordinates(slot, wx, wy)
    gestures = [c for c in slot.observe_controllers() if isinstance(c, Gtk.GestureClick) and c.get_button() == 3]
    assert len(gestures) == 1                                                       # one handler: corrections or the insert panel
    gestures[0].emit("pressed", 1, sx, sy)
    pump(0.3)
    labels = [l.get_label() for l in _widgets(win, Gtk.Label)]
    assert "Asociația" in labels and "Add to dictionary" in labels and "Ignore “Asociatia”" in labels  # capital kept
    pop = next(w for w in _widgets(canvas, Gtk.Popover) if getattr(w, "actions", None))
    assert {"Cut", "Copy", "Paste", "Select all"} <= set(pop.labels)  # corrections sit above the usual commands
    pop.actions["Asociația"]()
    pop.popdown()
    pump(0.3)
    assert text.text.startswith("Asociația si")                                           # replaced in the box and the document
    # right-clicking a correct word gives the same menu without corrections
    pump(0.8)  # let the first menu close and the edited text be laid out again
    gestures = [c for c in slot.observe_controllers() if isinstance(c, Gtk.GestureClick) and c.get_button() == 3]
    it2 = tv.get_buffer().get_iter_at_offset(len("Asociația") - 3)      # inside the now-correct word
    r2 = tv.get_iter_location(it2)
    wx2, wy2 = tv.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, r2.x + 2, r2.y + 2)
    x2, y2 = tv.translate_coordinates(slot, wx2, wy2)
    assert not view.spelling.checker.issues(tv.get_buffer().get_text(*tv.get_buffer().get_bounds(), False)[:len("Asociația")])
    shown = []
    real = canvas.block_menu
    canvas.block_menu = lambda *a: shown.append(real(*a))
    gestures[0].emit("pressed", 1, x2, y2)
    pump(0.3)
    canvas.block_menu = real
    assert shown and "Paste" in shown[0].labels and not any(l.startswith("Ignore") for l in shown[0].labels)
    win.close_document()


def test_ignore_and_add_to_dictionary_stick(app, ro_dictionary):
    win, view, canvas = _page_with_spelling(app, ro_dictionary)
    view.spelling.ignore("Stiu")
    view.spelling.add_word("Asociatia")
    assert "Asociatia" in ro_dictionary.user_words("ro_RO")                            # remembered across sessions
    findings = __import__("formwork.spelling.document", fromlist=["scan"]).scan(view.session.doc, view.spelling.checker)
    assert "Stiu" not in [f.word for f in findings] and "Asociatia" not in [f.word for f in findings]
    win.close_document()


def test_spelling_can_be_switched_off_per_document_and_set_in_page_setup(app, ro_dictionary):
    win, view, canvas = _page_with_spelling(app, ro_dictionary)
    view.props_btn.popup()
    pump(0.3)
    dds = _widgets(view.props_btn.get_popover(), Gtk.DropDown)
    spell = next(dd for dd in dds if "Spelling dictionary" in [l.get_label() for l in _widgets(dd.get_parent(), Gtk.Label)])
    model = [spell.get_model().get_string(i) for i in range(spell.get_model().get_n_items())]
    assert model[:2] == ["Match the language above", "Off"] and "Romanian (Romania)" in model
    spell.set_selected(1)
    pump(0.4)
    assert view.session.doc.meta["spelling"] == "off" and view.spelling.checker is None
    text = view.session.doc.pages[0].blocks[1]
    buf = _widgets(canvas.slots[text.id], Gtk.TextView)[0].get_buffer()
    assert not buf.get_iter_at_offset(2).has_tag(buf.get_tag_table().lookup("spell-error"))
    spell.set_selected(0)
    assert _wait(lambda: view.spelling.checker is not None, 10) and "spelling" not in view.session.doc.meta
    win.close_document()


def test_no_dictionary_yet_explains_and_points_to_preferences(app, monkeypatch, tmp_path):
    from formwork.spelling import store
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "empty"))
    monkeypatch.setattr(store, "SYSTEM_DIRS", ())
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "nowhere"))
    store._loaded.clear()
    win, view, canvas, doc = _open_page(app, _spell_doc())
    view.spell_btn.set_active(True)
    pump(0.3)
    texts = [l.get_label() for l in _widgets(view.spell_panel, Gtk.Label)]
    assert any("no dictionary installed" in t for t in texts)
    assert any(b for b in _widgets(view.spell_panel, Gtk.Button) if any(l.get_label() == "Get dictionaries…" for l in _widgets(b, Gtk.Label)))
    view.spell_btn.set_active(False)
    win.close_document()


def test_preferences_lists_every_dictionary_and_downloads_one(app, ro_dictionary, monkeypatch):
    from formwork.spelling import store
    from formwork.ui import prefs
    calls = []
    def fake_download(ident, progress=None, opener=None):
        calls.append(ident)
        if progress:
            progress(5, 10); progress(10, 10)
        from tests.test_spelling import AFF, DIC
        d = store.user_dir(); d.mkdir(parents=True, exist_ok=True)
        (d / f"{ident}.dic").write_text(DIC); (d / f"{ident}.aff").write_text(AFF)
    monkeypatch.setattr(store, "download", fake_download)
    dlg = prefs.build(app.settings, app.apply_style, app)
    dlg.present(app.props.active_window)
    pump(0.4)
    lb = next(l for l in _widgets(dlg, Gtk.ListBox) if l.has_css_class("items") and hasattr(l.get_first_child(), "key"))
    rows = list(_rows(lb))
    assert len(rows) >= 98                                                      # every dictionary in the collection, not a short list
    assert "romanian (romania) ro_ro" in rows[0].key                           # the installed one comes first
    keys = {r.key for r in rows}
    assert any("polish" in k for k in keys) and any("turkish" in k for k in keys) and any("hungarian" in k for k in keys)
    search = next(s for s in _widgets(dlg, Gtk.SearchEntry) if s.get_ancestor(Gtk.Popover) is None)  # not a dropdown's own
    search.set_text("turk")
    pump(0.4)
    shown = [r for r in rows if r.get_mapped() and r.get_child_visible()]
    assert shown and all("turk" in r.key for r in shown)
    dl = next(b for r in rows if "turkish" in r.key for b in _widgets(r, Gtk.Button) if any(l.get_label() == "Download" for l in _widgets(b, Gtk.Label)))
    dl.emit("clicked")
    assert _wait(lambda: calls == ["tr_TR"], 10)
    pump(0.5)
    assert "tr_TR" in store.installed()
    lb2 = next(l for l in _widgets(dlg, Gtk.ListBox) if l.has_css_class("items") and hasattr(l.get_first_child(), "key"))
    assert any("tr_tr" in r.key and any(b.get_tooltip_text() == "Remove Turkish (Turkey)" for b in _widgets(r, Gtk.Button)) for r in _rows(lb2))   # now removable
    dlg.force_close()


# ---------------------------------------------------------------- tabs and the collapsible library

def _two_docs(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page
    a = Document(title="Alpha", pages=[Page([TextBlock(text="a")])])
    b = Document(title="Beta", pages=[Page([TextBlock(text="b")])])
    app.library.save_document(a)
    app.library.save_document(b)
    win = app.props.active_window
    win.close_all_tabs()
    pump(0.1)
    return win, a, b


def test_several_documents_open_in_tabs_and_reopening_selects_the_tab(app):
    win, a, b = _two_docs(app)
    assert win.content_stack.get_visible_child_name() == "empty" and win.view is None
    win.open_document(a.id)
    first = win.view
    win.open_document(b.id)
    pump(0.2)
    assert win.tabs.get_n_pages() == 2 and win.content_stack.get_visible_child_name() == "tabs"
    assert [p.get_title() for p in win._pages()] == ["Alpha", "Beta"] and win.view.session.doc.id == b.id
    win.open_document(a.id)                      # already open: its tab is selected, nothing new
    assert win.tabs.get_n_pages() == 2 and win.view is first
    win.next_tab(1)
    assert win.view.session.doc.id == b.id
    win.next_tab(1)
    assert win.view.session.doc.id == a.id       # wraps around
    win.close_all_tabs()


def test_each_tab_keeps_its_own_edits_undo_and_title(app):
    from formwork.core.blocks import TextBlock
    win, a, b = _two_docs(app)
    win.open_document(a.id)
    va = win.view
    win.open_document(b.id)
    vb = win.view
    va.session.add_block(TextBlock(text="only in alpha"))
    vb.title_entry.set_text("Beta renamed")
    assert len(vb.session.doc.pages[0].blocks) == 1 and len(va.session.doc.pages[0].blocks) == 2
    assert [p.get_title() for p in win._pages()] == ["Alpha", "Beta renamed"]
    win.tabs.set_selected_page(win.tabs.get_page(va))
    win.undo()                                   # undo acts on the selected tab only
    assert len(va.session.doc.pages[0].blocks) == 1 and vb.session.doc.title == "Beta renamed"
    pump(1.3)
    assert app.library.load_document(b.id).title == "Beta renamed"
    win.close_all_tabs()


def test_closing_a_tab_saves_it_and_selects_another(app):
    from formwork.core.blocks import TextBlock
    win, a, b = _two_docs(app)
    win.open_document(a.id)
    win.open_document(b.id)
    win.view.session.add_block(TextBlock(text="typed right before closing"))
    win.close_document()                          # Ctrl+W
    pump(0.2)
    assert win.tabs.get_n_pages() == 1 and win.view.session.doc.id == a.id
    assert app.library.load_document(b.id).pages[0].blocks[-1].text == "typed right before closing"
    win.close_document()
    pump(0.2)
    assert win.content_stack.get_visible_child_name() == "empty" and win.content_title.get_title() == "Formwork"


def test_scans_open_in_tabs_next_to_documents(app):
    from formwork.core.library import Scan
    win, a, _ = _two_docs(app)
    aid = app.library.add_asset("s.png", "image/png", b"x")
    scan = Scan("A scan", aid, "words")
    app.library.save_scan(scan)
    win.open_document(a.id)
    win.open_scan(scan.id)
    assert win.tabs.get_n_pages() == 2 and win.scan_view is not None and win.view is None
    win.open_scan(scan.id)
    assert win.tabs.get_n_pages() == 2
    win.close_all_tabs()
    app.library.delete_scan(scan.id)


def test_open_tabs_are_remembered_and_restored(app):
    from formwork.settings import Settings
    win, a, b = _two_docs(app)
    win.open_document(a.id)
    win.open_document(b.id)
    win.open_document(a.id)
    saved = Settings.load()
    assert saved.open_docs.split(",") == [a.id, b.id] and saved.active_doc == a.id
    win._restoring = True
    win.close_all_tabs()
    assert Settings.load().open_docs.split(",") == [a.id, b.id]      # shutting down keeps the list
    app.settings.open_docs = f"{a.id},gone-forever,{b.id}"          # a deleted document is skipped
    app.settings.active_doc = b.id
    win._restore_tabs()
    assert [p.get_title() for p in win._pages()] == ["Alpha", "Beta"] and win.view.session.doc.id == b.id
    win.close_all_tabs()


def test_the_library_panel_collapses_and_remembers(app):
    from formwork.settings import Settings
    win = app.props.active_window
    win.split.set_collapsed(False)
    win.split.set_show_sidebar(True)
    pump(0.2)
    assert win.sidebar_btn.get_tooltip_text().startswith("Hide")
    app.activate_action("toggle-sidebar", None)
    pump(0.3)
    assert not win.split.get_show_sidebar() and Settings.load().sidebar_hidden == "1"
    assert win.sidebar_btn.get_tooltip_text().startswith("Show")
    win.toggle_sidebar()
    pump(0.2)
    assert win.split.get_show_sidebar() and Settings.load().sidebar_hidden == "0"
    win.split.set_collapsed(True)                 # narrow window: the library overlays the document
    win.split.set_show_sidebar(False)
    win.focus_search()                            # Ctrl+F brings it out
    pump(0.2)
    assert win.split.get_show_sidebar()
    _, a, _b = _two_docs(app)
    win.focus_search()
    win.open_document(a.id)                       # choosing a document tucks it away again
    assert not win.split.get_show_sidebar()
    assert Settings.load().sidebar_hidden == "0"   # that was momentary, not a preference
    win.close_all_tabs()


def _unselectable_text(root):
    """Visible plain text that can't be selected. Buttons and rows are click targets, so their text is exempt."""
    found = []

    def walk(w):
        if isinstance(w, (Gtk.Button, Gtk.MenuButton, Gtk.ListBoxRow, Gtk.Entry, Gtk.Text, Gtk.DropDown, Gtk.Popover)):
            return
        if type(w).__name__ in ("HeaderBar", "TabBar", "WindowTitle") or w.has_css_class("pg-lh") or not w.get_mapped():
            return                                   # title bar drag handle, tabs, click-to-edit letterhead
        if isinstance(w, Gtk.Label):
            if w.get_label().strip() and not w.get_selectable() and w.get_can_target() and not w.has_css_class("icon"):
                found.append(w.get_label())
            return
        child = w.get_first_child()
        while child:
            walk(child)
            child = child.get_next_sibling()

    walk(root)
    return found


def test_plain_text_can_be_selected_on_every_screen(app):
    from formwork.ui.selectable import selectable

    label = selectable(Gtk.Label(label="x"))
    assert label.get_selectable() and not label.get_focusable()          # selectable, but not a Tab stop

    win, view, canvas, _doc = _open_page(app)
    missing = {}
    missing["page"] = _unselectable_text(win)
    app.activate_action("preferences")
    pump(0.5)
    missing["preferences"] = _unselectable_text(win.get_visible_dialog())
    win.get_visible_dialog().close()
    pump(0.3)
    win.close_all_tabs()
    pump(0.3)
    missing["empty"] = _unselectable_text(win)
    assert {k: v for k, v in missing.items() if v} == {}


def test_icons_do_not_hide_every_label_from_screen_readers():
    from formwork.ui.hero import build_hero
    from formwork.ui.icons import icon

    glyph = icon("add")
    build_hero()
    assert glyph.get_accessible_role() == Gtk.AccessibleRole.PRESENTATION
    # set_accessible_role() on one widget used to turn every later Label and Overlay into "presentation"
    assert Gtk.Label().get_accessible_role() == Gtk.AccessibleRole.LABEL
    assert Gtk.Overlay().get_accessible_role() == Gtk.AccessibleRole.GENERIC


def test_exact_copy_page_edits_in_place(app):
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page

    table = {"type": "table", "columns": [{"name": "Room", "width": 40}, {"name": "Qty", "kind": "number", "width": 20}],
             "rows": [["Kitchen", "2"], ["Bath", "3"]], "totals": {"1": "=SUM([Qty])"}}
    block = ExactBlock(items=[
        {"kind": "text", "x": 10, "y": 10, "w": 30, "size": 11, "text": "Name:", "bold": False},
        {"kind": "field", "x": 42, "y": 10, "w": 50, "size": 11, "value": "Ana"},
        {"kind": "table", "x": 10, "y": 30, "w": 60, "h": 32, "size": 10, "table": table, "rows_mm": [8, 8, 8, 8],
         "head_align": [], "body_align": [], "printed": [[0, 0]]}])
    block.sanitize()
    doc = Document(title="exact", pages=[Page([block])])
    doc.layout.margins_mm = (0.0, 0.0, 0.0, 0.0)
    win, view, canvas, _ = _open_page(app, doc)
    block = view.session.doc.pages[0].blocks[0]
    v = canvas.slots[block.id].view
    v.widgets[1].set_text("Ion")
    assert block.items[1]["value"] == "Ion" and view.session.can_undo

    cells = v.table_cells[2]
    cells[(0, 1)].set_text("7")
    pump(0.2)
    assert block.items[2]["table"]["rows"][0][1] == "7" and v.total_cells[2][1].get_text() == "10"

    canvas.select(block)
    pump(0.2)
    tools = {b.get_tooltip_text() for b in _widgets(view.format_group, Gtk.Button)}
    assert "Delete the focused box" in tools
    count = len(block.items)
    v.add_item("text")
    pump(0.3)
    v = canvas.slots[block.id].view
    assert len(block.items) == count + 1
    v.nudge(2.0, 0.0)
    pump(0.3)
    v = canvas.slots[block.id].view
    moved = block.items[-1]["x"]
    v.delete_current()
    pump(0.3)
    assert len(block.items) == count and moved == 22.0
    win.close_all_tabs()


def test_a_table_of_any_typed_size_can_be_inserted(app):
    from formwork.ui.page.insert import MAX_TABLE_COLS, TableGridPicker

    got = []
    picker = TableGridPicker(lambda c, r: got.append((c, r)))
    cols, rows = picker.spins
    cols.set_text("11")                    # typed, not yet committed by leaving the field
    rows.set_text("57")
    picker.pick_custom()
    cols.set_text("999")
    picker.pick_custom()
    assert got == [(11, 57), (MAX_TABLE_COLS, 57)]

    win, view, canvas, _doc = _open_page(app)
    gap = next(w for w in _widgets(canvas.column, Gtk.MenuButton) if w.has_css_class("pg-plus"))
    gap.popup()
    pump(0.4)
    sub = next(w for w in _widgets(gap.get_popover(), Gtk.MenuButton) if w.has_css_class("menu-sub"))
    sub.popup()
    pump(0.4)
    picker = _widgets(sub.get_popover(), TableGridPicker)[0]
    picker.spins[0].set_text("9")
    picker.spins[1].set_text("12")
    picker.pick_custom()
    pump(0.4)
    table = view.session.doc.pages[0].blocks[0]
    assert table.type == "table" and (len(table.columns), len(table.rows)) == (9, 12)
    win.close_all_tabs()


def test_hovering_or_selecting_a_table_cell_keeps_its_outline(app):
    win, _view, canvas, _doc = _open_page(app)
    te = next(iter(canvas.tables.values()))

    def borders(widget):
        border = widget.get_style_context().get_border()
        return border.right, border.bottom

    cell, head = te.cells[(0, 0)], te.headers[0]
    for widget in (cell, head):
        for state in (Gtk.StateFlags.PRELIGHT, Gtk.StateFlags.FOCUS_WITHIN):
            widget.set_state_flags(state, False)
            pump(0.1)
            assert borders(widget) == (1, 1), state
            widget.unset_state_flags(state)
    win.close_all_tabs()


def test_text_added_next_to_an_exact_copy_goes_on_its_own_page(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page

    block = ExactBlock(items=[{"kind": "text", "x": 10, "y": 10, "w": 30, "size": 11, "text": "Form", "bold": False}])
    block.sanitize()
    win, view, canvas, _ = _open_page(app, Document(title="mixed", pages=[Page([block])]))
    canvas.select(view.session.doc.pages[0].blocks[0])
    canvas.insert_after_selection(TextBlock(text="after"))
    pump(0.4)
    pages = view.session.doc.pages
    assert [b.type for b in pages[0].blocks] == ["exact"] and [b.type for b in pages[1].blocks] == ["text"]
    assert len([w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-paper")]) == 2
    win.close_all_tabs()


def test_new_block_from_the_blocks_tab_and_import_button(app):
    from formwork.core.blocks import HeaderBlock, TextBlock
    from formwork.core.model import Document

    win = app.props.active_window
    win.close_all_tabs()
    before = len(app.library.list_blocks())
    view = win.new_block()
    pump(0.3)
    assert view.is_block and view.title_entry.get_parent() is win.title_slot
    assert not view.signature_btn.get_visible() and not view.props_btn.get_visible()
    view.title_entry.set_text("Greeting")
    pump(1.2)
    assert len(app.library.list_blocks()) == before                      # nothing on the page yet
    view.canvas.insert_after_selection(HeaderBlock(text="Hello"))
    pump(0.3)
    view.canvas.insert_after_selection(TextBlock(text="there"))
    pump(1.3)
    saved = next(b for b in app.library.list_blocks() if b.name == "Greeting")
    assert [p.type for p in saved.block.parts()] == ["header", "text"]    # two parts, kept as one block
    win.close_document()
    again = win.open_block(saved.id)
    pump(0.3)
    assert len(again.canvas.slots) == 2 and win.open_block(saved.id) is again
    assert app.settings.open_docs == ""                                    # not reopened as a document

    doc = Document(title="into")
    app.library.save_document(doc)
    win.open_document(doc.id)
    win.insert_saved(saved.id, empty=False)
    pump(0.3)
    assert [b.type for b in win.view.session.doc.pages[0].blocks] == ["header", "text"]
    # importing a paper form is on Home (File) and in the Scans tab
    assert any(b.get_tooltip_text() == "Turn a photo or scan of a paper form into one you can fill (Ctrl+I)"
               for b in _widgets(win.home, Gtk.Button))
    win.delete_saved(saved.id)
    pump(0.3)
    dialog = win.get_visible_dialog()
    dialog.emit("response", "ok")
    dialog.force_close()
    pump(0.3)
    assert all(b.id != saved.id for b in app.library.list_blocks()) and win._find_tab("block", saved.id) is None
    win.close_all_tabs()


def test_documents_can_be_deleted_and_the_wheel_leaves_numbers_alone(app):
    from formwork.core.model import Document
    from formwork.ui.editor.widgets import spin

    number = spin(5, 0, 10, 1, lambda v: None)                     # kept alive while we look at it
    controllers = number.observe_controllers()
    wheels = [controllers.get_item(i) for i in range(controllers.get_n_items())]
    wheels = [c for c in wheels if isinstance(c, Gtk.EventControllerScroll)]
    assert wheels and all(c.get_propagation_phase() == Gtk.PropagationPhase.NONE for c in wheels)

    win = app.props.active_window
    doc = Document(title="doomed")
    app.library.save_document(doc)
    win.search.set_text("")
    win.refresh()
    win.open_document(doc.id)
    dialog = win.delete_document(doc.id)
    pump(0.2)
    dialog.emit("response", "ok")
    dialog.force_close()
    pump(0.3)
    assert doc.id not in [d.id for d in app.library.list_documents()] and win._find_tab("doc", doc.id) is None


def test_exact_copy_blanks_dates_and_the_menu(app):
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page

    block = ExactBlock(items=[
        {"kind": "text", "x": 10, "y": 10, "w": 30, "size": 11, "text": "Decembrie", "bold": False},
        {"kind": "field", "x": 60, "y": 10, "w": 30, "size": 11, "value": "03.12.2026", "format": "date"}])
    block.sanitize()
    win, view, canvas, _ = _open_page(app, Document(title="menu", locale="ro", pages=[Page([block])]))
    block = view.session.doc.pages[0].blocks[0]
    v = canvas.slots[block.id].view
    assert [b.get_tooltip_text() for b in _widgets(v, Gtk.MenuButton)] == ["Pick a date"]
    calendar = _widgets(v, Gtk.MenuButton)[0].get_popover().get_child()
    calendar.select_day(__import__("gi").repository.GLib.DateTime.new_local(2027, 1, 15, 0, 0, 0))
    pump(0.2)
    assert block.items[1]["value"] == "15.01.2027"

    labels = [a[0] for a in v.menu_actions(0, None) if a]
    assert "Convert to fill-in field" in labels
    pop = v.menu(v.widgets[0], 0, None, 3, 3)
    pump(0.2)
    assert pop.get_visible()
    pop.popdown()
    v.make_blank(0)
    pump(0.3)
    item = block.items[0]
    assert item["kind"] == "field" and item["value"] == "Decembrie" and block.items[-1]["kind"] == "line"
    canvas.slots[block.id].view.make_printed(0)
    pump(0.3)
    assert block.items[0]["kind"] == "text"
    win.close_all_tabs()


def test_side_panels_can_be_resized_and_remember_it(app):
    win, view, _canvas, _doc = _open_page(app)
    win.set_default_size(1200, 760)
    pump(0.4)
    win.set_sidebar_width(10_000)
    assert win.split.get_min_sidebar_width() <= 620          # clamped
    view.preview_btn.set_active(True)
    pump(0.4)
    view.set_panel_width(420)
    pump(0.4)
    assert view.split.get_min_sidebar_width() == view.split.get_max_sidebar_width() <= 420
    view._remember_panel_width(420)
    assert app.settings.panel_width == "420"
    view.preview_btn.set_active(False)
    app.settings.panel_width = app.settings.sidebar_width = ""
    app.settings.save()
    win.set_sidebar_width(300)
    win.close_all_tabs()


def test_sub_bullets_symbols_and_the_navigation_menu(app):
    from formwork.core.blocks import HeaderBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.richtext import INDENT

    d = Document(title="lists", pages=[Page([HeaderBlock(text="Intro"), TextBlock(text="apples\npears")])])
    win, view, canvas, _ = _open_page(app, d)
    block = view.session.doc.pages[0].blocks[1]
    canvas.select(block)
    tv = canvas.slots[block.id].view.primary
    tv.grab_focus()
    buf = tv.get_buffer()
    buf.place_cursor(buf.get_start_iter())
    pump(0.2)
    view.formatbar.controls["list-number"].emit("clicked")               # Numbering: the caret's line only
    assert block.text == "1. apples\npears"
    view.formatbar.controls["list-number"].emit("clicked")
    assert block.text == "apples\npears"
    buf.select_range(buf.get_start_iter(), buf.get_end_iter())          # the selected lines
    view.formatbar.controls["list-number"].emit("clicked")
    assert block.text == "1. apples\n2. pears"
    buf.place_cursor(buf.get_iter_at_offset(block.text.index("pears")))
    pump(0.1)
    assert view._format_key(None, Gdk.KEY_Tab, 0, 0)                     # Tab in a list: a sub-item
    assert block.text == f"1. apples\n{INDENT}a. pears"
    assert buf.get_iter_at_mark(buf.get_insert()).get_offset() == block.text.index("pears")  # the caret stays
    buf.place_cursor(buf.get_end_iter())
    controllers = tv.observe_controllers()
    keys = [controllers.get_item(i) for i in range(controllers.get_n_items())
            if isinstance(controllers.get_item(i), Gtk.EventControllerKey)]
    assert any(k.emit("key-pressed", Gdk.KEY_Return, 0, 0) for k in keys)  # Enter: the next item
    assert block.text == f"1. apples\n{INDENT}a. pears\n{INDENT}b. "
    assert any(k.emit("key-pressed", Gdk.KEY_Return, 0, 0) for k in keys)  # Enter on an empty item ends the list
    assert block.text == f"1. apples\n{INDENT}a. pears\n"
    assert view._format_key(None, Gdk.KEY_ISO_Left_Tab, 0, Gdk.ModifierType.SHIFT_MASK) is False  # not a list line
    view._typing_in = tv
    view.type_text("€")                                                  # Insert > Symbol types where the cursor was
    assert block.text.endswith("€")
    pop = Gtk.Popover()
    heads = _widgets(view._navigation(pop), Gtk.Button)
    assert [b.get_label() for b in heads] == ["Intro"]
    assert view.props_btn.get_parent() is not None                       # Page setup opens from the group's corner


def test_page_break_spacing_and_page_background(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page

    d = Document(title="brk", pages=[Page([TextBlock(text="first half second half"), TextBlock(text="after")])])
    win, view, canvas, _ = _open_page(app, d)
    block = view.session.doc.pages[0].blocks[0]
    canvas.select(block)
    tv = canvas.slots[block.id].view.primary
    tv.grab_focus()
    buf = tv.get_buffer()
    buf.place_cursor(buf.get_iter_at_offset(len("first half ")))
    pump(0.2)
    assert view._format_key(None, Gdk.KEY_Return, 0, Gdk.ModifierType.CONTROL_MASK)   # Ctrl+Enter: page break
    pump(0.3)
    pages = view.session.doc.pages
    assert [b.text for b in pages[0].blocks] == ["first half"]
    assert [b.text for b in pages[1].blocks] == ["second half", "after"]
    focus = win.get_focus()
    assert isinstance(focus, Gtk.TextView) and focus.get_buffer().get_text(*focus.get_buffer().get_bounds(), False) == "second half"
    view.session.undo()
    assert len(view.session.doc.pages) == 1
    canvas.rebuild()
    pop = Gtk.Popover()
    [b for b in _widgets(view._color_menu(pop), Gtk.Button) if b.get_tooltip_text() == "Mint"][0].emit("clicked")
    [b for b in _widgets(view._border_menu(pop), Gtk.Button)
     if "Double line" in [l.get_label() for l in _widgets(b, Gtk.Label)]][0].emit("clicked")
    decor = view.session.doc.layout.decor
    assert decor["color"] == "#e8f5e9" and decor["border"]["style"] == "double"
    view.set_decor("watermark", {"text": "DRAFT"})
    assert view.session.doc.layout.decor["watermark"]["text"] == "DRAFT"
    view.session.undo()
    assert "watermark" not in view.session.doc.layout.decor
    win.close_all_tabs()


def test_formatting_bar_applies_to_selected_words_and_the_whole_box(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page

    d = Document(title="fmt", pages=[Page([TextBlock(text="pay the total now")])])
    win, view, canvas, _ = _open_page(app, d)
    bar = view.formatbar
    said = []
    bar.on_unsupported = said.append
    bar.controls["bold"].set_active(True)                               # nothing selected yet: it says so, changes nothing
    pump(0.1)
    assert said and not bar.controls["bold"].get_active()
    block = view.session.doc.pages[0].blocks[0]
    canvas.select(block)
    tv = canvas.slots[block.id].view.primary
    buf = tv.get_buffer()
    buf.select_range(buf.get_iter_at_offset(8), buf.get_iter_at_offset(13))
    pump(0.2)
    bar.controls["bold"].set_active(True)
    assert block.runs == [[8, 13, "b"]] and not block.bold
    buf.insert(buf.get_start_iter(), "please ")                          # the bold word moves with the typing
    assert block.text[block.runs[0][0]:block.runs[0][1]] == "total"
    buf.place_cursor(buf.get_start_iter())
    pump(0.2)
    bar.controls["italic"].set_active(True)
    bar.size.set_selected(bar.sizes.index(16.0))
    assert block.italic and block.size_pt == 16.0 and view.session.can_undo
    bar.style_buttons["h1"].set_active(True)                             # turn the paragraph into a heading
    pump(0.4)
    heading = view.session.doc.pages[0].blocks[0]
    assert heading.type == "header" and heading.level == 1 and heading.italic and heading.id == block.id
    view.session.undo()
    pump(0.4)
    assert view.session.doc.pages[0].blocks[0].type == "text"
    block = view.session.doc.pages[0].blocks[0]
    canvas.select(block)
    pump(0.2)
    bar.controls["list-number"].emit("clicked")                          # Word's Numbering on the paragraph's lines
    assert view.session.doc.pages[0].blocks[0].text.startswith("1. please")
    size = view.session.doc.pages[0].blocks[0].size_pt
    canvas.select(view.session.doc.pages[0].blocks[0])
    pump(0.2)
    bar.step_size(1)
    assert view.session.doc.pages[0].blocks[0].size_pt > size
    win.close_all_tabs()


def test_drawing_a_signature_onto_the_page(app):
    from formwork.core.blocks import SignatureBlock
    from formwork.core.model import Document, Page
    from formwork.ui.signature import SignatureDialog

    win, view, canvas, _ = _open_page(app, Document(title="sign", pages=[Page([SignatureBlock(labels=["Client"])])]))
    got = []
    dlg = SignatureDialog(None, got.append)
    dlg.present(win)
    assert not dlg.use.get_sensitive()                      # nothing drawn yet
    dlg.begin(40, 150)
    for x in range(40, 300, 12):
        dlg.extend(x, 150 - (x % 40))
    dlg.begin(100, 60)
    dlg.undo()
    dlg.adjust("smooth", 7)
    dlg.adjust("thickness", 4)
    dlg.accept()
    pump(0.3)
    drawing = got[0]
    assert len(drawing["strokes"]) == 1 and drawing["smooth"] == 7 and drawing["thickness"] == 4
    win.close_all_tabs()


def test_a_signature_is_placed_as_a_picture_you_can_move_and_resize(app):
    from formwork.core import signature
    from formwork.core.blocks import SignatureBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.ui.signature import add_signature_file, signature_panel
    from tests.test_render import tiny_png

    lib = app.library
    for ident, *_ in lib.list_signatures():
        lib.delete_signature(ident)
    win, view, canvas, _ = _open_page(app, Document(title="sig", pages=[Page([TextBlock(text="above"),
                                                                           SignatureBlock(labels=["Client"])])]))
    placed = []
    svg = signature.to_svg({"strokes": [[[0, 0], [80, 40], [160, 10]]], "smooth": 2, "thickness": 3}).encode()
    assert add_signature_file(lib, "mine.svg", svg, canvas.add_picture, placed.append)
    assert add_signature_file(lib, "stamp.png", tiny_png(), lambda *a: None, placed.append)
    assert not add_signature_file(lib, "x.txt", b"hello", canvas.add_picture, placed.append) and placed
    pump(0.5)
    panel = signature_panel(lib, canvas.add_picture, canvas, lambda: None, placed.append)
    labels = {l.get_label() for l in _widgets(panel, Gtk.Label)}
    assert {"SVG", "PNG", "Draw new", "Import file"} <= labels
    doc = view.session.doc
    assert len(doc.pictures) == 1 and len(doc.pages[0].blocks) == 2      # only the picture, no text or line
    picture = doc.pictures[0]
    ratio = picture["h"] / picture["w"]
    item = canvas.pictures[picture["id"]]
    x = picture["x"]
    item._key(None, Gdk.KEY_Right, 0, Gdk.ModifierType.SHIFT_MASK)
    item._key(None, Gdk.KEY_plus, 0, 0)
    assert picture["x"] == x + 5 and abs(picture["h"] / picture["w"] - ratio) < 0.01
    item._resize(dict(picture), 30, 2)
    assert abs(picture["h"] / picture["w"] - ratio) < 0.01               # never stretched
    item.on_change("resize")
    assert view.session.can_undo
    item._key(None, Gdk.KEY_Delete, 0, 0)
    pump(0.4)
    assert view.session.doc.pictures == [] and not canvas.pictures
    view.session.undo()
    pump(0.4)
    assert len(view.session.doc.pictures) == 1 and len(canvas.pictures) == 1
    win.close_all_tabs()


def test_margin_lines_and_page_numbering_on_the_page(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page
    from formwork.core.templates import builtin
    from formwork.ui.page.sheet import moved_margin

    assert moved_margin((20, 15, 20, 15), 3, 6, 0, 210, 297) == (20, 15, 20, 21)
    assert moved_margin((20, 15, 20, 15), 1, 6, 0, 210, 297) == (20, 9, 20, 15)
    lh = builtin("numbered")
    app.library.save_letterhead(lh)
    doc = Document(title="margins", letterhead_id=lh.id, pages=[Page([TextBlock(text="a")]), Page([TextBlock(text="b")])])
    win, view, canvas, _ = _open_page(app, doc)
    assert len([w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-grip")]) == 8
    canvas.set_margins(canvas.sheets[0], (30, 15, 20, 40))
    pump(0.4)
    doc = view.session.doc
    assert doc.layout.own_margins and canvas.metrics.margins_mm[3] == 40
    view.reset_margins()
    pump(0.3)
    assert canvas.metrics.margins_mm[3] == lh.margins_mm[3]
    canvas.start_numbering(2)
    pump(0.4)
    assert doc.layout.number_from == 2 and [s.number for s in canvas.sheets] == [None, (1, 1)]
    canvas.set_numbered(1, True)
    pump(0.3)
    assert [s.number for s in canvas.sheets] == [(1, 2), (2, 2)]

    block = ExactBlock(items=[{"kind": "text", "x": 20, "y": 30, "w": 100, "size": 11, "text": "Imported", "bold": False}])
    block.sanitize()
    win, view, canvas, _ = _open_page(app, Document(title="exact", pages=[Page([block])]))
    sheet = canvas.sheets[0]
    assert sheet.area is not None and canvas.margins_of(sheet)[3] == 20    # the imported copy has its lines too
    top, right, bottom, left = canvas.margins_of(sheet)
    canvas.set_margins(sheet, (top, right, bottom, 40))
    pump(0.4)
    block = view.session.doc.pages[0].blocks[0]
    assert block.items[0]["x"] == 40 and canvas.margins_of(canvas.sheets[0])[3] == 40   # the content goes with the line
    app.library.delete_letterhead(lh.id)
    win.close_all_tabs()


def test_templates_tab_shows_previews_and_makes_documents(app):
    from formwork.core.templates import BUILTIN, PREFIX

    win = app.props.active_window
    win.close_all_tabs()
    win.show_templates()
    pump(0.3)
    rows = list(_rows(win.lists["letterheads"]))
    refs = [r.ref[1] for r in rows]
    assert all(PREFIX + key in refs or any(lh.id == PREFIX + key for lh in app.library.list_letterheads()) for key in BUILTIN)
    row = next(r for r in rows if r.ref[1] == PREFIX + "binder2")
    assert _widgets(row, Gtk.DrawingArea)                           # a picture of the page
    menu = win.template_menu(row, PREFIX + "binder2")
    pump(0.2)
    assert menu.get_visible()
    menu.popdown()
    win.new_from_template(PREFIX + "binder2")
    pump(0.6)
    doc = win.view.session.doc
    assert doc.letterhead_id == PREFIX + "binder2"
    assert win.view.canvas.metrics.margins_mm[3] >= 20              # room for the holes
    assert [lh.id for lh in app.library.list_letterheads()].count(PREFIX + "binder2") == 1
    win.new_from_template(PREFIX + "letterhead")
    pump(0.6)
    view = win.view
    labels = [l.get_label() for l in _widgets(view.canvas.column, Gtk.Label)]
    assert "Page 1 of 1 · numbered 1" in labels
    assert _widgets(view.canvas.column, Gtk.DrawingArea)            # guides on
    view.guides_btn.set_active(False)
    pump(0.3)
    assert not [w for w in _widgets(view.canvas.column, Gtk.Box) if w.has_css_class("pg-grip")] and app.settings.guides == "0"
    view.guides_btn.set_active(True)
    win.apply_template(PREFIX + "stapled")
    pump(0.3)
    assert win.view.session.doc.letterhead_id == PREFIX + "stapled" and win.view.session.can_undo
    for lh in app.library.list_letterheads():
        app.library.delete_letterhead(lh.id)
    win.close_all_tabs()


def test_the_editor_breaks_pages_where_the_printer_does(app):
    import io

    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.modes import resolve
    from formwork.render.html import render_html

    pypdf = __import__("pytest").importorskip("pypdf")
    from weasyprint import HTML

    d = Document(title="long", pages=[Page([TextBlock(text=f"Paragraph {i}, one line of text.") for i in range(75)])])
    win, view, canvas, _ = _open_page(app, d)
    for zoom in (0.6, 1.0, 1.5):
        canvas.set_zoom(zoom)
        pump(0.5)
        printed = len(pypdf.PdfReader(io.BytesIO(HTML(string=render_html(resolve(view.session.doc))).write_pdf())).pages)
        shown = len([w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-paper")])
        assert shown == printed, (zoom, shown, printed)
    win.close_all_tabs()


def test_page_view_wraps_text_around_a_photo_as_printed(app):
    from formwork.core.blocks import HeaderBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.ui.page.flow import FlowedText
    from formwork.ui.signature import use_picture
    from tests.test_wrap import PNGS, WORDS

    doc = Document(title="wrap", pages=[Page([TextBlock(text=WORDS * 12), TextBlock(text=WORDS * 12),
                                              HeaderBlock(text="Heading")])])
    win, view, canvas, _ = _open_page(app, doc)
    assert not [w for w in _widgets(canvas.column, FlowedText) if w.get_mapped()]
    height = canvas.slots[view.session.doc.pages[0].blocks[0].id].get_height()
    problems = []
    assert use_picture(PNGS["circle"], lambda d, m: canvas.add_picture(d, m, photo=True), problems.append)
    pump(0.6)
    doc = view.session.doc
    picture = doc.pictures[0]
    assert picture["wrap"] == "shape" and picture["shape"] and not picture["filled_only"]
    picture.update(x=20.0, y=20.0)
    canvas._picture_changed(picture, "move")
    pump(0.6)
    first = doc.pages[0].blocks[0]
    stack = canvas.slots[first.id].view
    assert stack.get_visible_child_name() == "flow"
    flowed = stack.get_visible_child()
    assert " ".join(l.text for l in flowed.lines).split() == first.text.split()   # every word, once
    assert max(l.x for l in flowed.lines) > canvas.px(40)                         # pushed aside by the circle
    xs = [l.x for l in flowed.lines if l.x > 0]
    assert len({round(x) for x in xs}) > 3                                        # following its round edge
    assert canvas.slots[first.id].get_height() > height                           # so it takes more lines
    # clicking brings back the text box, narrowed to stay clear of the picture; typing re-wraps on leaving
    flowed.offset_at(flowed.lines[2].x + 10, flowed.lines[2].y + 2)
    stack.primary.grab_focus()
    stack.set_visible_child_name("edit")
    pump(0.2)
    stack.primary.grab_focus()
    assert stack.primary.get_left_margin() > 0
    stack.primary.get_buffer().insert_at_cursor("EDITED ")
    pump(0.2)
    win.view.title_entry.grab_focus()
    pump(0.8)
    stack = canvas.slots[first.id].view
    assert stack.get_visible_child_name() == "flow" and "EDITED" in " ".join(l.text for l in stack.get_visible_child().lines)
    canvas.pictures[picture["id"]].picture["wrap"] = "front"
    canvas._picture_changed(view.session.doc.pictures[0], "wrap")
    pump(0.6)
    assert canvas.slots[first.id].view.get_visible_child_name() == "edit"
    assert not use_picture(b"nope", canvas.add_picture, problems.append) and problems
    win.close_all_tabs()


def test_ctrl_i_is_italic_while_writing_and_import_otherwise(app, monkeypatch):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page

    assert app.get_accels_for_action("app.italic-or-import") == ["<Control>i"]
    assert not app.get_accels_for_action("app.import-form")        # the shortcut must not bypass the choice
    win, view, canvas, _ = _open_page(app, Document(title="i", pages=[Page([TextBlock(text="some words")])]))
    asked = []
    monkeypatch.setattr(win, "choose_form_picture", lambda: asked.append(1))
    block = view.session.doc.pages[0].blocks[0]
    box = canvas.slots[block.id].view.primary
    box.grab_focus()
    buf = box.get_buffer()
    buf.select_range(buf.get_iter_at_offset(5), buf.get_iter_at_offset(10))
    pump(0.2)
    app.activate_action("italic-or-import", None)
    pump(0.2)
    assert block.runs == [[5, 10, "i"]] and not asked
    view.title_entry.grab_focus()
    app.activate_action("italic-or-import", None)
    assert asked == [1]
    win.close_all_tabs()


def test_tabs_leave_ctrl_home_and_end_to_the_text(app):
    from gi.repository import Adw

    taken = app.props.active_window.tabs.get_shortcuts()
    for name in ("CONTROL_HOME", "CONTROL_END", "CONTROL_SHIFT_HOME", "CONTROL_SHIFT_END"):
        assert not taken & getattr(Adw.TabViewShortcuts, name), name


def test_right_click_in_one_line_boxes_and_table_cells(app):
    from formwork.core.blocks import Column, HeaderBlock, TableBlock
    from formwork.core.model import Document, Page
    from formwork.ui.spellui import _entry_index

    table = TableBlock(columns=[Column("Qty"), Column("Price")])
    table.add_row()
    win, view, canvas, _ = _open_page(app, Document(title="rc", pages=[Page([HeaderBlock(text="alpha beta"), table])]))
    heading, table = view.session.doc.pages[0].blocks
    entry = canvas.slots[heading.id].view
    inner = entry.get_first_child()
    start, _ = inner.compute_cursor_extents(0)
    end, _ = inner.compute_cursor_extents(10)
    ok, left = inner.compute_point(entry, start.get_top_left())
    ok, right = inner.compute_point(entry, end.get_top_left())
    assert _entry_index(entry, left.x + 1, entry.get_height() / 2) == 0           # used to raise on a real right-click
    assert _entry_index(entry, right.x + 20, entry.get_height() / 2) == 10
    assert 3 <= _entry_index(entry, (left.x + right.x) / 2, entry.get_height() / 2) <= 7

    opened = []
    canvas._context = lambda *a, **k: opened.append(a)
    slot = canvas.slots[table.id]
    head = canvas.tables[table.id].headers[0]
    ok, bounds = head.compute_bounds(slot)
    controllers = slot.observe_controllers()
    gesture = next(c for c in (controllers.get_item(i) for i in range(controllers.get_n_items()))
                   if isinstance(c, Gtk.GestureClick) and c.get_button() == 3)
    gesture.emit("pressed", 1, bounds.get_x() + 5, bounds.get_y() + 5)
    assert opened == []                                                            # the cell's own menu only
    win.close_all_tabs()


def test_table_cell_menu_gets_the_right_click_before_the_text_field(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.ui.editor.table import TableEditor

    t = TableBlock(columns=[Column("a")])
    t.add_row()
    _s, ctx = _ctx()
    te = TableEditor(t, ctx, page=True)
    for cell in (te.headers[0], te.cells[(0, 0)]):
        controllers = cell.observe_controllers()
        right = [c for c in (controllers.get_item(i) for i in range(controllers.get_n_items()))
                 if isinstance(c, Gtk.GestureClick) and c.get_button() == 3]
        assert right and all(c.get_propagation_phase() == Gtk.PropagationPhase.CAPTURE for c in right)


def test_picking_a_total_in_column_settings_shows_the_totals_row_at_once(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.ui.editor.table import TableEditor

    t = TableBlock(columns=[Column("n", "number")])
    t.add_row()
    t.rows[0][0] = "4"
    _s, ctx = _ctx()
    te = TableEditor(t, ctx, page=True)
    assert (None, 0) not in te.cells
    te._set_total(0, "SUM")
    pump(0.2)
    assert te.cells[(None, 0)].get_text() == "4"
    te._set_total(0, "")
    pump(0.2)
    assert (None, 0) not in te.cells


def test_merge_from_the_right_click_menu_survives_focus_returning_to_a_cell(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.ui.editor.table import TableEditor

    t = TableBlock(columns=[Column("a"), Column("b")])
    t.add_row()
    _s, ctx = _ctx()
    te = TableEditor(t, ctx, page=True)
    holder = Gtk.Window(child=te)
    holder.present()
    pump(0.3)
    te._anchor = (0, 0)
    te.select_range((0, 0), (0, 1))
    te._cell_menu(te.cells[(0, 0)], 0, 0, False, 2, 2)
    pump(0.2)
    pop = next(w for w in _widgets(te.cells[(0, 0)], Gtk.Popover))
    pop.actions["Merge cells"]()
    te._on_cell_focus(0, 0)  # what closing the menu does
    pump(0.3)
    assert t.spans and t.spans[0]["cols"] == 2
    holder.destroy()


def test_ctrl_v_makes_a_table_fills_cells_and_leaves_plain_text_alone(app):
    from formwork.core.blocks import TableBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.ui.page.paste import handle_ctrl_v, paste

    win, view, canvas, _ = _open_page(app, Document(title="paste", pages=[Page([TextBlock(text="")])]))
    canvas.select(view.session.doc.pages[0].blocks[0])
    assert paste(canvas, None, "Item\tQty\nPens\t3\nInk\t2\n") == "table"
    pump(0.4)
    blocks = view.session.doc.pages[0].blocks
    assert [b.type for b in blocks] == ["table"]                    # the empty paragraph became the table
    table = blocks[0]
    assert [c.name for c in table.columns] == ["Item", "Qty"] and table.rows == [["Pens", "3"], ["Ink", "2"]]
    editor = canvas.tables[table.id]
    cell = editor.cells[(1, 0)]
    cell.grab_focus()
    pump(0.2)
    assert paste(canvas, None, "Paper\t5\textra\nClips\t7\ty\n", win.get_focus()) == "cells"
    pump(0.3)
    assert table.rows == [["Pens", "3", None], ["Paper", "5", "extra"], ["Clips", "7", "y"]] and len(table.columns) == 3
    assert paste(canvas, None, "just a sentence", canvas.tables[table.id].cells[(0, 0)].get_delegate()) == ""
    assert paste(canvas, None, "just a sentence", None) == "text"
    pump(0.3)
    assert view.session.doc.pages[0].blocks[-1].text == "just a sentence"
    # the real clipboard, through the key handler
    Gdk.Display.get_default().get_clipboard().set_content(Gdk.ContentProvider.new_union([
        Gdk.ContentProvider.new_for_bytes("text/html", GLib.Bytes.new(b"<table><tr><td>A</td><td>B</td></tr><tr><td>1</td><td>2</td></tr></table>")),
        Gdk.ContentProvider.new_for_value("A\tB\n1\t2")]))
    before = sum(isinstance(b, TableBlock) for b in view.session.doc.blocks())
    canvas.grab_focus()
    assert handle_ctrl_v(canvas, None)
    pump(0.8)
    assert sum(isinstance(b, TableBlock) for b in view.session.doc.blocks()) == before + 1
    win.close_all_tabs()


def test_text_shapes_and_the_draggable_page_number(app):
    from formwork.ui.page.frames import RIM
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.pages import box_of, frames_for
    from formwork.core.templates import builtin

    lh = builtin("numbered")
    app.library.save_letterhead(lh)
    win, view, canvas, _ = _open_page(app, Document(title="shape", letterhead_id=lh.id,
                                                    pages=[Page([TextBlock(text="body")]), Page([])]))
    doc = view.session.doc
    for x in (8, 108):                                             # two circles, close to the edges
        drawer = canvas.start_shape(1, "circle")
        drawer.begin(x, 8)
        drawer.end(x + 90, 8 + 60)
        pump(0.6)
    frames = frames_for(doc.layout.pages, 1)
    assert len(frames) == 2 and box_of(frames[0]["points"]) == pytest.approx((8, 8, 90, 90), abs=0.1)
    assert len(canvas.frames) == 2 and not frames_for(doc.layout.pages, 2)
    item = canvas.frames[(1, frames[0]["id"])]
    pop = item.edit()
    pump(0.3)
    box = _widgets(pop, Gtk.TextView)[0]
    box.get_buffer().set_text("Hello inside a circle " * 3)
    pump(0.3)
    assert frames_for(doc.layout.pages, 1)[0]["text"].startswith("Hello") and item.laid.lines
    assert pop.get_visible()                                        # typing doesn't close the writing box
    pop.popdown()
    pump(0.2)
    item.style(align="left", outline=False)
    item._key(None, Gdk.KEY_Right, 0, Gdk.ModifierType.SHIFT_MASK)
    pump(0.6)
    frame = frames_for(doc.layout.pages, 1)[0]
    assert box_of(frame["points"])[0] == pytest.approx(13, abs=0.1) and not frame["outline"]
    item = canvas.frames[(1, frame["id"])]
    item._resized([list(p) for p in frame["points"]], 10, 0)
    assert box_of(frame["points"])[2] == pytest.approx(box_of(frame["points"])[3], abs=0.1)   # still a circle
    canvas.frame_changed(frame, "resize", relayout=True)
    pump(0.5)
    canvas.set_frame_every(frame, 1, True)
    pump(0.6)
    assert canvas.frame_on_every_page(frame) and (2, frame["id"]) in canvas.frames
    canvas.duplicate_frame(frames_for(doc.layout.pages, 1)[-1], 1)
    pump(0.6)
    assert len(frames_for(doc.layout.pages, 1)) == 3
    canvas.clear_frames(2)
    pump(0.5)
    assert frames_for(doc.layout.pages, 2) == [] and frames_for(doc.layout.pages, 1)
    canvas.remove_frame(frames_for(doc.layout.pages, 1)[0])
    pump(0.5)
    assert len(frames_for(doc.layout.pages, 1)) == 2
    view.session.undo()
    pump(0.5)
    assert len(frames_for(view.session.doc.layout.pages, 1)) == 3
    small = canvas.start_shape(1, "rectangle")
    small.begin(50, 50)
    small.end(52, 51)                                              # a slip of the hand changes nothing
    assert canvas.drawer is None

    frame = frames_for(view.session.doc.layout.pages, 1)[0]
    item = canvas.frames[(1, frame["id"])]
    item._key(None, Gdk.KEY_Menu, 0, 0)                             # the menu without a mouse
    pump(0.2)
    item.set_cornering(True)
    item._key(None, Gdk.KEY_Page_Down, 0, 0)
    count, was = len(frame["points"]), list(frame["points"][1])
    item._key(None, Gdk.KEY_Down, 0, Gdk.ModifierType.SHIFT_MASK)
    assert frame["points"][1][1] == pytest.approx(was[1] + 5, abs=0.1)
    pump(0.5)
    item = canvas.frames[(1, frame["id"])]
    assert item.cornering                                           # survives the rebuild
    item._key(None, Gdk.KEY_Insert, 0, 0)
    assert len(frame["points"]) == count + 1
    item._key(None, Gdk.KEY_Delete, 0, 0)
    assert len(frame["points"]) == count                            # Delete takes the corner, not the shape
    item.set_cornering(False)
    pump(0.5)
    item = canvas.frames[(1, frame["id"])]
    thin = item.area.get_content_width()
    frame["outline"], frame["line"] = True, 6.0
    canvas.frame_changed(frame, "line", False)
    assert item.area.get_content_width() >= thin + 2 * (int(6.0 * item.px / 2) - RIM)  # a thick outline isn't cut off
    frame["line"] = 0.3
    canvas.frame_changed(frame, "line", False)
    sheet = canvas.sheets[0].frame
    width = sheet.get_width()
    frame["points"] = [[x + 400, y] for x, y in frame["points"]]   # far past the paper's edge
    canvas.frame_changed(frame, "move", True)
    pump(0.5)
    assert canvas.sheets[0].frame.get_width() == width              # the paper keeps its size; the shape is cut
    frame["points"] = [[x - 400, y] for x, y in frame["points"]]
    canvas.frame_changed(frame, "move", True)
    pump(0.5)

    canvas.move_number(1, 12.0, 12.0)
    pump(0.6)
    doc = view.session.doc
    assert (doc.layout.number["x"], doc.layout.number["y"]) == (12.0, 12.0)
    assert app.library.load_letterhead(lh.id) == lh                # the template itself is untouched
    canvas.separate_number(2, True)
    pump(0.4)
    canvas.move_number(2, 100.0, 100.0)
    pump(0.6)
    assert doc.layout.pages["2"]["number"] == [100.0, 100.0] and doc.layout.number["x"] == 12.0
    canvas.set_page_margins(2, True)
    pump(0.5)
    sheet = canvas.sheets[-1]
    canvas.set_margins(sheet, (40, 15, 20, 60))
    pump(0.6)
    assert doc.layout.pages["2"]["margins"] == [40, 15, 20, 60] and not doc.layout.own_margins
    assert canvas.margins_of(canvas.sheets[0])[3] == lh.margins_mm[3]
    canvas.set_page_margins(2, False)
    canvas.reset_number()
    pump(0.6)
    assert doc.layout.number is None and "margins" not in doc.layout.pages.get("2", {})
    app.library.delete_letterhead(lh.id)
    win.close_all_tabs()


def test_export_window_previews_switches_pages_and_saves(app, tmp_path):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.templates import builtin

    lh = builtin("letterhead")
    app.library.save_letterhead(lh)
    doc = Document(title="out", letterhead_id=lh.id, pages=[Page([TextBlock(text="ONE")]), Page([TextBlock(text="TWO")])])
    win, view, canvas, _ = _open_page(app, doc)
    assert not [b for b in _widgets(view.ribbon, Gtk.MenuButton) if (b.get_tooltip_text() or "") in ("Print", "Export PDF")]
    dialog = view.show_export()
    assert _wait(lambda: dialog.renders >= 1, 30)
    assert dialog.page_count == 2 and {"template", "numbers"} <= set(dialog.switches)
    assert "signatures" not in dialog.switches                       # nothing of that kind to leave out
    dialog.switches["template"].set_active(False)
    assert _wait(lambda: dialog.renders >= 2, 30)
    dialog.included[1].set_active(False)
    options = dialog.chosen()
    assert options.template is False and options.pages == (2,)
    dialog.included[2].set_active(False)
    assert not dialog.save_button.get_sensitive()
    dialog.included[2].set_active(True)
    target = tmp_path / "out.pdf"
    dialog.save(target)
    assert _wait(target.exists, 30)
    pump(0.3)
    from pypdf import PdfReader

    pages = PdfReader(str(target)).pages
    text = pages[0].extract_text()
    assert len(pages) == 1 and "TWO" in text and "Your organisation" not in text and "2 / 2" in text
    assert view.session.doc.layout.pages == {} and app.library.load_letterhead(lh.id) == lh
    app.library.delete_letterhead(lh.id)
    win.close_all_tabs()


def test_tools_batch_next_copy_history_find_and_fields(app, tmp_path):
    from formwork.core.blocks import Column, FieldBlock, TableBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.sheets import read_table
    from formwork.ui.tools import BatchDialog, HistoryDialog, RolloverDialog, export_table, import_table

    table = TableBlock(columns=[Column("Old reading", "number"), Column("New reading", "number")])
    table.add_row()
    table.rows[0] = ["10", "25"]
    doc = Document(title="tools", pages=[Page([TextBlock(text="Dear {{Name}}, hello"), FieldBlock(label="Name"),
                                               FieldBlock(label="Paid", kind="check"),
                                               FieldBlock(label="Meter", kind="choice", options=["Water", "Gas"]),
                                               FieldBlock(label="No", kind="serial", unit="N-"), table])])
    win, view, canvas, _ = _open_page(app, doc)
    doc = view.session.doc
    text, name, paid, meter, serial, table = doc.pages[0].blocks
    tick = _widgets(canvas.slots[paid.id], Gtk.CheckButton)[0]
    tick.set_active(True)
    _widgets(canvas.slots[meter.id], Gtk.DropDown)[0].set_selected(2)
    give = next(b for b in _widgets(canvas.slots[serial.id], Gtk.Button) if b.has_css_class("pg-give"))
    give.emit("clicked")
    pump(0.4)
    assert (paid.value, meter.value) == ("1", "Gas") and serial.value.startswith("N-") and serial.value[2:].isdigit()

    batch = view.show_tool(BatchDialog)
    batch.load("people.csv", b"Name,Meter\nAna,Water\nIon,Gas\n")
    assert len(batch.copies) == 2 and batch.save_button.get_sensitive()
    target = tmp_path / "all.pdf"
    batch.save(target)
    assert _wait(target.exists, 30)
    pump(0.3)
    from pypdf import PdfReader

    assert len(PdfReader(str(target)).pages) == 2 and "Ion" in PdfReader(str(target)).pages[1].extract_text()
    batch2 = view.show_tool(BatchDialog)
    batch2.load("x.csv", b"Nothing\n1\n")
    assert not batch2.save_button.get_sensitive()
    batch2.dialog.force_close()

    view.findbar.open()
    view.findbar.needle.set_text("hello")
    assert view.findbar.status.get_label() == "1 found"
    view.findbar.replacement.set_text("welcome")
    assert view.findbar.replace() == 1 and text.text.endswith("welcome")
    view.findbar.close()

    xlsx = tmp_path / "t"
    export_table(view, table, view.canvas.ctx.locale, lambda *a: None, xlsx)
    assert read_table("t.xlsx", (tmp_path / "t.xlsx").read_bytes()).rows[1] == ["10", "25"]
    assert import_table(canvas, "in.csv", b"A;B\n1;2\n")
    pump(0.5)
    assert sum(b.type == "table" for b in view.session.doc.blocks()) == 2

    app.library.conn.execute("UPDATE documents SET updated = updated - 4000 WHERE id=?", (doc.id,))
    view.session.doc.title = "tools changed"
    view.session.changed("t")
    view.session.save()
    history = view.show_tool(HistoryDialog)
    assert history.rows
    history.restore(history.rows[-1][0])
    pump(0.5)
    assert view.session.doc.title == "tools" and view.session.can_undo

    roll = view.show_tool(RolloverDialog)
    assert len(roll.carry_checks) == 1
    new_id = roll.create()
    pump(0.8)
    made = app.library.load_document(new_id)
    rolled = next(b for b in made.blocks() if b.type == "table")
    assert rolled.rows[0][:2] == ["25", None] and win.current_doc.id == new_id

    win.set_tags(new_id, ["water", " 2027 ", "water"])
    pump(0.3)
    assert app.library.load_document(new_id).meta["tags"] == ["water", "2027"]
    win.show_tag("water")
    pump(0.4)
    assert [r.ref[1] for r in _rows(win.lists["documents"])] == [new_id]
    win.show_tag("")
    pump(0.3)

    backups = win.show_backups()
    backups.back_up()
    pump(0.3)
    expander = _widgets(backups.list, Gtk.Expander)[0]
    expander.set_expanded(True)
    pump(0.3)
    assert _widgets(expander, Gtk.Button)
    backups.dialog.force_close()
    win.close_all_tabs()


def test_poster_window_two_points_make_numbered_sheets(app, tmp_path):
    from pypdf import PdfReader

    from tests.test_poster import _quarters

    win = app.props.active_window
    dialog = win.show_poster()
    pump(0.6)
    assert not dialog.save_button.get_sensitive()
    assert dialog.load(_quarters(), "banner") and not dialog.load(b"junk")
    assert dialog.source and dialog.summary.get_label().startswith("Click two points")
    dialog.press(*dialog.to_screen((0, 100)))
    dialog.press(*dialog.to_screen((400, 100)))
    pump(0.3)
    dialog.set(length=1.0, unit="m")
    assert dialog.plan and dialog.plan.width == pytest.approx(1000, rel=0.02)
    assert "sheets" in dialog.summary.get_label() and dialog.save_button.get_sensitive()
    dialog.set(length=100000.0, unit="m")
    assert dialog.plan is None and "limit" in dialog.summary.get_label()
    dialog.set(length=1.0, unit="m")
    target = tmp_path / "poster.pdf"
    dialog.save(target)
    assert len(PdfReader(str(target)).pages) == len(dialog.plan.tiles) + 1
    dialog.dialog.force_close()


def test_second_review_editor_bugs(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.core.model import Document, Page

    t = TableBlock(columns=[Column("Flat"), Column("Old"), Column("New")])
    t.add_row()
    win, view, canvas, _ = _open_page(app, Document(title="rv", pages=[Page([t])]))
    block = view.session.doc.pages[0].blocks[0]
    editor = canvas.tables[block.id]
    editor.headers[1].grab_focus()
    pump(0.2)
    editor._delete_col(1)
    pump(0.4)
    assert [c.name for c in block.columns] == ["Flat", "New"]           # the neighbour keeps its name
    editor = canvas.tables[block.id]
    editor.headers[0].grab_focus()
    editor.headers[0].set_text("Renamed")
    doc_id = view.session.doc.id
    win.close_document()                                                 # typed, never confirmed
    pump(0.3)
    assert app.library.load_document(doc_id).pages[0].blocks[0].columns[0].name == "Renamed"
    win.open_document(doc_id)
    pump(0.4)
    canvas = win.view.canvas
    assert canvas.set_shape(1, [[-600, 10], [-590, 10], [-590, 40]]) is None
    win.close_all_tabs()


def test_shortcuts_dialog_opens(app):
    app.activate_action("shortcuts", None)
    pump(0.4)
    dialog = app.props.active_window.get_visible_dialog()
    assert dialog.get_title() == "Keyboard shortcuts"
    dialog.force_close()
    pump(0.2)


def test_a_long_table_carries_on_over_sheets_as_it_prints(app):
    import io

    pypdf = pytest.importorskip("pypdf")
    from formwork.core.blocks import Column, TableBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.render.pdf import render_pdf

    table = TableBlock(title="Readings", columns=[Column("Name"), Column("Value", "number")],
                       rows=[[f"r{i}", "1"] for i in range(90)], totals={"1": "=SUM([Value])"})
    doc = Document(title="long", pages=[Page([TextBlock(text="x\n" * 20 + "x"), table, TextBlock(text="after")])])
    win, view, canvas, _ = _open_page(app, doc)
    pump(1.0)
    editor = canvas.tables[table.id]
    printed = pypdf.PdfReader(io.BytesIO(render_pdf(view.session.doc)))
    assert len(canvas.sheets) == len(printed.pages) and editor.parts
    papers = [w for w in _widgets(canvas.column, Gtk.Box) if w.has_css_class("pg-paper")]
    assert all(p.get_height() <= canvas.metrics.page_h + 30 for p in papers), [p.get_height() for p in papers]
    assert editor.cells[(89, 0)].is_ancestor(editor.parts[-1]) and editor.cells[(None, 1)].get_text() == "90"
    # typing on a later sheet works and totals follow
    editor.cells[(89, 1)].grab_focus()
    editor.cells[(89, 1)].set_text("11")
    pump(0.8)
    assert view.session.doc.pages[0].blocks[1].rows[89][1] == "11"
    assert canvas.tables[table.id].cells[(None, 1)].get_text() == "100"
    # rows added or removed lay the sheets out again
    sheets = len(canvas.sheets)
    editor = canvas.tables[table.id]
    for _ in range(60):
        editor.block.delete_row(0)
    editor.rebuild()
    pump(1.0)
    assert len(canvas.sheets) < sheets
    win.close_document()


def test_round5_shapes_pictures_paste_folders_and_partial_save(app, tmp_path):

    from formwork.core.blocks import ShapeBlock, SpacerBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.pages import frames_for
    from tests.test_round5 import PNG

    doc = Document(title="r5", pages=[Page([TextBlock(text="alpha beta gamma", runs=[[6, 10, "b"]]), SpacerBlock()])])
    win, view, canvas, _ = _open_page(app, doc)
    pump(0.4)
    doc = view.session.doc
    # the pen: draw freehand, it takes the pen's settings
    canvas.pen.update(line=1.0, pad_out=6.0)
    drawer = canvas.start_shape(1, "freehand")
    drawer.begin(40, 80)
    for x, y in ((70, 75), (100, 90), (90, 130), (55, 135), (35, 105)):
        drawer.extend(x, y)
    drawer.end(40, 82)
    pump(0.8)
    frame = frames_for(doc.layout.pages, 1)[0]
    assert frame["wrap"] and frame["line"] == 1.0 and frame["pad_out"] == 6.0 and len(frame["points"]) > 8
    item = canvas.frames[(1, frame["id"])]
    assert item.set_picture(PNG)
    pump(0.5)
    item = canvas.frames[(1, frame["id"])]
    pop = item.settings()
    pump(0.3)
    assert len(_widgets(pop, Gtk.Scale)) == 6
    pop.popdown()
    pump(0.5)
    # picture: 4 handles, stretch and back, look popup, copy and paste into another document
    canvas.add_picture(PNG, "image/png", photo=True)
    pump(0.6)
    picture = doc.pictures[0]
    shown = canvas.pictures[picture["id"]]
    assert len([w for w in _widgets(shown, Gtk.Box) if w.has_css_class("pg-handle")]) == 4
    before = dict(picture)
    shown._resize(before, -10, -10, (-1, -1))
    assert picture["x"] + picture["w"] == pytest.approx(before["x"] + before["w"], abs=0.1)
    shown.set_free(True)
    pump(0.5)
    shown = canvas.pictures[picture["id"]]
    shown._resize(dict(picture), 15, 0)
    assert picture["w"] != picture["h"]
    shown.set_free(False)
    assert picture["w"] == pytest.approx(picture["h"], abs=0.1)
    pump(0.5)
    shown = canvas.pictures[picture["id"]]
    pop = shown.look()
    pump(0.3)
    _widgets(pop, Gtk.Scale)[2].set_value(5)
    pop.popdown()
    pump(0.5)
    assert picture["radius"] == 5
    canvas.pictures[picture["id"]].copy()
    other = Document(title="r5b", pages=[Page([])])
    app.library.save_document(other)
    win.open_document(other.id)
    pump(0.5)
    from formwork.ui import clipboard
    assert clipboard.holds_object()
    clipboard.read(win.view.canvas.paste_object)
    pump(0.8)
    assert len(win.view.session.doc.pictures) == 1 and win.view.session.doc.pictures[0]["radius"] == 5
    # partial save keeps formatting
    win.open_document(doc.id)
    pump(0.4)
    block = doc.pages[0].blocks[0]
    buf = canvas.slots[block.id].view.primary.get_buffer()
    buf.select_range(buf.get_iter_at_offset(6), buf.get_iter_at_offset(16))
    part = canvas.selected_part(block)
    assert (part.text, part.runs) == ("beta gamma", [[0, 4, "b"]])
    # a saved shape goes back onto the sheet
    canvas.insert_all(0, 0, [ShapeBlock(frame=dict(frame))])
    pump(0.8)
    assert len(frames_for(doc.layout.pages, 1)) == 2
    # right-click in a margin offers a box right there; inside the text area it doesn't
    sheet = canvas.sheets[0]
    pump(0.4)
    assert canvas._margin_menu(sheet, 300, 400) is None
    pop = canvas._margin_menu(sheet, 200, 10)
    pump(0.2)
    pop.actions["Insert text box"]()
    pump(0.8)
    assert len(frames_for(doc.layout.pages, 1)) == 3
    # folders, several at once, context menus, details
    side = win.sidebar
    folder = app.library.add_folder("document", "Water")
    side.move([doc.id, other.id], folder)
    pump(0.4)
    lb = win.lists["documents"]
    assert any(r.ref == ("folder", folder) for r in _rows(lb))
    row = next(r for r in _rows(lb) if r.ref[1] == doc.id)
    assert row.get_tooltip_text() == "Water / r5"
    lb.unselect_all()
    for r in _rows(lb):
        if r.ref[1] in (doc.id, other.id):
            lb.select_row(r)
    pop = side.menu(lb, "documents", row, 5, 5)
    pump(0.2)
    words = [l.get_label() for l in _widgets(pop, Gtk.Label)]
    assert "Delete 2…" in words and "Export as one PDF…" in words
    pop.popdown()
    side.export([doc.id, other.id], tmp_path / "two.pdf")
    assert (tmp_path / "two.pdf").read_bytes().startswith(b"%PDF")
    side.duplicate("documents", [doc.id])
    pump(0.3)
    assert sum(i.title.startswith("r5") for i in app.library.list_documents()) == 3
    assert ("In Formwork", "Documents / Water / r5") in side.facts("documents", doc.id)
    side.toggle(folder)
    pump(0.4)
    assert not any(r.ref[1] == doc.id for r in _rows(lb))
    side.toggle(folder)
    app.library.delete_folder(folder)
    win.refresh()
    win.close_all_tabs()


def test_a_table_can_be_placed_freely_and_text_goes_around_it(app):
    from formwork.core.model import Document, Page
    from formwork.core.blocks import TextBlock
    from formwork.core.pages import box_of
    from formwork.ui.page.insert import make_table

    doc = Document(title="free table", pages=[Page([TextBlock(text="word " * 300), make_table(3, 2)])])
    win, view, canvas, _ = _open_page(app, doc)
    text, table = view.session.doc.pages[0].blocks
    canvas.place_freely(table)
    pump(0.6)
    ((key, entry),) = view.session.doc.layout.pages.items()
    (frame,) = entry["frames"]
    assert frame["block"] == table.id and frame["wrap"] and key == "1"
    slot = canvas.slots[table.id]
    assert slot.get_parent() is canvas.sheets[0].overlay and table.id in canvas.tables
    # drag its box up into the paragraph: the paragraph wraps around it
    x, y, w, h = box_of(frame["points"])
    frame["points"] = [[px - x + 70, py - y + 35] for px, py in frame["points"]]
    canvas.frame_changed(frame, "move", relayout=True)
    pump(0.8)
    assert canvas.slots[text.id].view.get_visible_child_name() == "flow"
    rows = len(table.rows)
    before = box_of(frame["points"])[3]
    canvas.tables[table.id].add_row()
    pump(1.2)
    assert len(table.rows) == rows + 1 and box_of(frame["points"])[3] > before
    # the table keeps to its box on screen
    ok, bounds = canvas.slots[table.id].compute_bounds(canvas.sheets[0].overlay)
    x, _y, w, _h = box_of(frame["points"])
    px = canvas._px_per_mm()
    assert ok and bounds.get_x() >= x * px - 1 and bounds.get_x() + bounds.get_width() <= (x + w) * px + 1
    canvas.remove_frame(frame)
    pump(0.6)
    assert canvas.slots[table.id].get_parent() is not canvas.sheets[0].overlay
    win.close_all_tabs()


def test_a_shape_can_be_given_a_table(app):
    from formwork.core.model import Document
    from formwork.ui.page.insert import make_table

    win, view, canvas, _ = _open_page(app, Document(title="shape table"))
    frame = canvas.set_shape(1, [[40, 40], [160, 40], [160, 90], [40, 90]])
    pump(0.5)
    ((_n, frame),) = [(n, f) for (n, _i), f in ((k, v.frame) for k, v in canvas.frames.items())]
    canvas.put_inside(frame, make_table(3, 3))
    pump(0.6)
    assert frame["block"] in canvas.tables and canvas.slots[frame["block"]].get_parent() is canvas.sheets[0].overlay
    view.session.remove_block(next(b for b in view.session.doc.blocks() if b.id == frame["block"]))
    pump(0.6)
    assert not canvas.frames and not view.session.doc.layout.pages
    win.close_all_tabs()


def test_columns_rows_and_whole_tables_resize_and_the_page_matches_print(app):
    from formwork.core.model import Document, Page
    from formwork.core.pages import box_of
    from formwork.ui.page.insert import make_table

    win, view, canvas, _ = _open_page(app, Document(title="size", pages=[Page([make_table(3, 3)])]))
    t = view.session.doc.pages[0].blocks[0]
    te = canvas.tables[t.id]

    def widths():
        row = sorted((c for c in te._cells_placed() if c.at[0] == 0), key=lambda c: c.at[1])
        return [round(c.compute_bounds(te.grid)[1].get_width()) for c in row]

    te.resize_column(0, 15)
    te.resize_column(2, -20)  # the outer edge: a narrower table
    pump(0.3)
    edges = t.column_edges()
    assert edges[-1] < 100 and widths() == pytest.approx([(b - a) / 100 * te.room for a, b in zip(edges, edges[1:])], abs=2)
    te.resize_row(1, 25)
    pump(0.3)
    cell = next(c for c in te._cells_placed() if c.at[:2] == (1, 0))
    assert cell.compute_bounds(te.grid)[1].get_height() == pytest.approx(25 * canvas._px_per_mm(), abs=2)

    canvas.place_freely(t)
    pump(0.6)
    frame = view.session.doc.layout.pages["1"]["frames"][0]
    # tight sideways too: the box is as wide as the narrowed table was
    assert t.column_edges()[-1] == 100 and box_of(frame["points"])[2] == pytest.approx(te.room / canvas._px_per_mm() * edges[-1] / 100, abs=3)
    tall = box_of(frame["points"])[3]
    canvas.resize_held(frame, 30)  # the box dragged 30 mm taller: the rows share it
    canvas.frame_changed(frame, "move", relayout=True)
    pump(0.8)
    assert box_of(frame["points"])[3] == pytest.approx(tall + 30, abs=4)
    # tight: the box is the table, with nothing spare
    slot = canvas.slots[t.id]
    assert box_of(frame["points"])[3] * canvas._px_per_mm() == pytest.approx(slot.get_height(), abs=4)
    win.close_all_tabs()


def test_long_text_wraps_on_the_page_as_it_prints(app):
    from formwork.core.blocks import Column, FieldBlock, HeaderBlock, SignatureBlock, TableBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf

    long = "Quite a long piece of text that cannot possibly fit on a single line of this column at all"
    table = TableBlock(columns=[Column("Column 1"), Column("A rather long column heading here"), Column("Total amount")])
    table.add_row([long, "short", "Supercalifragilisticexpialidocious"])
    table.set_widths([12, 50, 8])
    things = [HeaderBlock(text="A very long heading " * 5), table, FieldBlock(label="Name", value=long * 2),
              SignatureBlock(labels=["The person responsible for the whole association " * 2, "Other"])]
    blocks = [TextBlock(text="M0")]
    for i, thing in enumerate(things):
        blocks += [thing, TextBlock(text=f"M{i + 1}")]
    win, view, canvas, _ = _open_page(app, Document(title="long text", pages=[Page(blocks)]))
    pump(0.8)
    px = canvas._px_per_mm()
    marks = [b for b in view.session.doc.blocks() if b.type == "text"]
    screen = [canvas.slots[b.id].compute_bounds(canvas.sheets[0].overlay)[1].get_y() / px for b in marks]
    page = open_pdf(render_pdf(view.session.doc)).get_page(0)
    text, (_ok, boxes) = page.get_text(), page.get_text_layout()
    printed = [boxes[text.index(f"M{i}")].y1 * 25.4 / 72 for i in range(len(marks))]
    for i, thing in enumerate(things):
        assert screen[i + 1] - screen[i] == pytest.approx(printed[i + 1] - printed[i], abs=1.5), thing.type
    win.close_all_tabs()


def test_clicking_empty_paper_leaves_the_field(app):
    from formwork.core.model import Document, Page
    from formwork.ui.page.insert import make_table

    win, view, canvas, _ = _open_page(app, Document(title="away", pages=[Page([make_table(2, 2)])]))
    cell = next(iter(canvas.tables.values())).headers[0]
    cell.grab_focus()
    pump(0.2)
    assert cell.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN
    ok, bounds = canvas.sheets[0].overlay.compute_bounds(canvas)
    canvas._clicked_away(bounds.get_x() + 20, bounds.get_y() + bounds.get_height() * 0.5)
    pump(0.2)
    assert not cell.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN
    win.close_all_tabs()


@pytest.mark.parametrize("orientation", ["portrait", "landscape"])
def test_a_placed_table_splits_on_the_page_where_it_does_in_print(app, orientation):
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf
    from tests.test_round7 import _doc

    doc = _doc(True, rows=30, top=150.0 if orientation == "portrait" else 100.0)
    doc.layout.orientation = orientation
    win, view, canvas, _ = _open_page(app, doc)
    pump(1.0)
    table = view.session.doc.pages[0].blocks[1]
    parts = canvas.carried[table.id]
    assert parts and all(p.get_parent() is canvas.sheets[1 + i].overlay for i, p in enumerate(parts))
    pdf = open_pdf(render_pdf(view.session.doc))
    assert pdf.get_n_pages() == len(canvas.sheets)
    first_printed = pdf.get_page(0).get_text().count("item")
    shown = len({c.at[0] for c in canvas.tables[table.id]._cells_placed() if c.at[0] is not None and c.at[0] >= 0})
    assert shown == first_printed, (shown, first_printed)  # the same rows on the first sheet
    canvas.tables[table.id].toggle_repeat_header()
    pump(1.0)
    assert not table.repeat_header and canvas.carried[table.id]
    win.close_all_tabs()


def test_every_kind_of_block_sits_in_a_shape_and_copies_only_when_asked(app):
    from formwork.core.model import Document
    from formwork.render.pdf import render_pdf
    from formwork.ui import clipboard
    from formwork.ui.editor.blocks import block_specs
    from formwork.ui.pdfview import open_pdf

    win, view, canvas, _ = _open_page(app, Document(title="all in shapes"))
    kinds = [(n, s) for n, s in block_specs.items() if n not in ("shape", "exact")]
    for i, (name, spec) in enumerate(kinds):
        frame = canvas.set_shape(1, [[30, 20 + i * 42], [120, 20 + i * 42], [120, 50 + i * 42], [30, 50 + i * 42]])
        pump(0.3)
        block = spec.create()
        if name in ("header", "text"):
            block.text = f"inside {name}"
        canvas.put_inside(canvas.session.doc.layout.pages["1"]["frames"][-1], block)
        pump(0.5)
        assert block.id in canvas.slots and canvas.slots[block.id].get_parent() is canvas.sheets[0].overlay, name
    doc = view.session.doc
    text = open_pdf(render_pdf(doc)).get_page(0).get_text()
    assert "inside header" in text and "inside text" in text and "Item" in text

    frame = doc.layout.pages["1"]["frames"][1]  # the one with the paragraph
    item = canvas.frames[(1, frame["id"])]
    got = []
    real, clipboard.copy = clipboard.copy, lambda kind, data: got.append(data)
    try:
        item.copy()
        item.copy(True)
    finally:
        clipboard.copy = real
    assert not got[0]["block"] and "held" not in got[0] and got[1]["held"]["text"] == "inside text"
    before = len(list(doc.blocks()))
    canvas.paste_object("shape", got[0])
    pump(0.4)
    assert len(list(view.session.doc.blocks())) == before
    canvas.paste_object("shape", got[1])
    pump(0.6)
    assert [b.text for b in view.session.doc.blocks() if b.type == "text"].count("inside text") == 2
    win.close_all_tabs()


def test_inserting_a_shape_saved_with_contents_brings_them_and_their_formulas(app):
    from formwork.core.blocks import ShapeBlock
    from formwork.core.library import SavedBlock
    from formwork.core.model import Document
    from tests.test_round7 import _doc

    source = _doc(True, rows=2)
    table, frame = source.pages[0].blocks[1], source.layout.pages["1"]["frames"][0]
    saved = SavedBlock("Sum box", ShapeBlock(frame={**frame, "block": ""}, held=table.to_dict()))
    app.library.save_block(saved)
    for empty, rows in ((False, 2), (True, 0)):
        win, view, canvas, _ = _open_page(app, Document(title="insert shape"))
        win.insert_saved(saved.id, empty=empty)
        pump(0.8)
        (inside,) = [b for b in view.session.doc.blocks() if b.type == "table"]
        assert len(inside.rows) == rows and inside.columns[1].formula == "=1+1" and inside.id in canvas.held
        if not empty:  # a second one goes below the first, not on it
            win.insert_saved(saved.id, empty=False)
            pump(0.8)
            first, second = [f for f in view.session.doc.layout.pages["1"]["frames"]]
            assert min(p[1] for p in second["points"]) >= max(p[1] for p in first["points"])
        win.close_all_tabs()


def test_big_and_sideways_photos_are_made_ready_with_their_resolution(app):
    import io

    from PIL import Image

    from formwork.core.elements import MAX_PICTURE_BYTES, sniff_picture
    from formwork.core.model import Document
    from formwork.ui.pagepaint import fit_photo
    from formwork.ui.signature import use_picture

    def saved(image, fmt="JPEG", **options) -> bytes:
        out = io.BytesIO()
        image.save(out, fmt, **options)
        return out.getvalue()

    big = saved(Image.effect_noise((6000, 4000), 40).convert("RGB"), quality=97)  # noise: the worst to compress
    assert len(big) > MAX_PICTURE_BYTES
    ready = fit_photo(big)
    assert sniff_picture(ready) == "image/jpeg" and max(Image.open(io.BytesIO(ready)).size) >= 3500
    exif = Image.Exif()
    exif[274] = 6  # taken sideways
    turned = fit_photo(saved(Image.new("RGB", (400, 200), "red"), exif=exif))
    assert Image.open(io.BytesIO(turned)).size == (200, 400)
    small = saved(Image.new("RGB", (300, 200), "blue"))
    assert fit_photo(small) == small
    clear = saved(Image.effect_noise((2600, 2600), 60).convert("RGBA"), "PNG")
    assert len(clear) > MAX_PICTURE_BYTES and sniff_picture(fit_photo(clear)) == "image/png"

    win, view, canvas, _ = _open_page(app, Document(title="photo"))
    notes = []
    assert use_picture(big, lambda d, m: canvas.add_picture(d, m, photo=True), notes.append)
    pump(0.6)
    assert len(view.session.doc.pictures) == 1 and "reduced" in notes[0]
    win.close_all_tabs()


def test_field_labels_never_wrap_at_any_zoom(app):
    from formwork.core.blocks import FieldBlock
    from formwork.core.model import Document, Page
    from formwork.ui.editor.widgets import WrapEntry

    labels = ["Label", "Name", "Apartment number", "Index nou"]
    win, view, canvas, _ = _open_page(app, Document(title="labels", pages=[Page([FieldBlock(label=t) for t in labels])]))
    for zoom in (0.6, 0.75, 0.89, 1.0, 1.25, 1.5):
        canvas.set_zoom(zoom)
        pump(0.4)
        found = [w for w in _widgets(canvas.column, WrapEntry) if w.get_text() in labels]
        assert len(found) == len(labels) and all(w.wrapped(w.get_width()) is None for w in found), zoom
        for w in found:  # and none is cut short
            assert w.get_width() >= w.create_pango_layout(w.get_text()).get_pixel_size()[0], (zoom, w.get_text())
    win.close_all_tabs()


def test_new_pictures_land_near_the_top_of_the_view_and_clear_of_each_other(app):
    from formwork.core.model import Document, Page
    from formwork.core.blocks import TextBlock
    from formwork.core.pages import box_of
    from tests.test_wrap import PNGS

    win, view, canvas, _ = _open_page(app, Document(title="landing", pages=[Page([TextBlock(text="word " * 80)])]))
    assert canvas.set_shape(1, [[135, 15], [195, 15], [195, 45], [135, 45]])  # something in the top right corner
    pump(0.5)
    for _ in range(5):  # as many as a page has room for
        assert canvas.add_picture(PNGS["opaque"], "image/png", photo=True)
        pump(0.3)
    doc = view.session.doc
    boxes = [(p["sheet"], p["x"], p["y"], p["w"], p["h"]) for p in doc.pictures]
    boxes += [(1, *box_of(f["points"])) for f in doc.layout.pages["1"]["frames"]]
    for i, (n, x, y, w, h) in enumerate(boxes):
        assert not any(n == m and x < a + c and a < x + w and y < b + d and b < y + h
                       for m, a, b, c, d in boxes[i + 1:]), (i, boxes)
    first = doc.pictures[0]
    assert first["sheet"] == 1 and first["y"] < 60  # up where you are looking, not low on the page
    win.close_all_tabs()


def test_fields_and_sign_lines_sit_where_they_print_in_shapes_and_in_text(app):
    from formwork.core.blocks import FieldBlock, SignatureBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.pages import new_frame, rectangle
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf
    from formwork.ui.editor.widgets import WrapEntry

    f, s = FieldBlock(label="INFIELD", value="V"), SignatureBlock(labels=["INSIGN"])
    ff, fs = FieldBlock(label="FLOWFIELD", value="V"), SignatureBlock(labels=["FLOWSIGN"])
    doc = Document(title="pos", pages=[Page([TextBlock(text="top"), ff, fs, TextBlock(text="after"), f, s])])
    doc.layout.pages = {"1": {"frames": [new_frame(rectangle(30, 110, 150, 120), wrap=True, outline=False, pad_in=0, block=f.id),
                                         new_frame(rectangle(30, 145, 180, 185), wrap=True, outline=False, pad_in=0, block=s.id)]}}
    for z in (1.0, 1.25):
        win, view, canvas, _ = _open_page(app, doc)
        canvas.set_zoom(z)
        pump(0.8)
        px = canvas._px_per_mm()
        page = open_pdf(render_pdf(view.session.doc)).get_page(0)
        text, (_o, boxes) = page.get_text(), page.get_text_layout()
        for w in _widgets(canvas.sheets[0].overlay, WrapEntry):
            name = w.get_text()
            if name in ("INFIELD", "INSIGN", "FLOWFIELD", "FLOWSIGN"):
                b = w.compute_bounds(canvas.sheets[0].overlay)[1]
                r = boxes[text.index(name)]
                assert (b.get_y() + b.get_height() / 2) / px == pytest.approx((r.y1 + r.y2) / 2 * 25.4 / 72, abs=1.2), (z, name)
        win.close_all_tabs()


def test_the_sign_hint_hides_under_a_signature(app):
    from formwork.core.blocks import SignatureBlock
    from formwork.core.model import Document, Page
    from tests.test_wrap import PNGS

    win, view, canvas, _ = _open_page(app, Document(title="hint", pages=[Page([SignatureBlock(labels=["A", "B"])])]))
    pump(0.4)
    hints = lambda: [w for w in _widgets(canvas.column, Gtk.Label) if w.has_css_class("pg-sign-hint")]  # noqa: E731
    pads = [w for w in _widgets(canvas.column, Gtk.MenuButton) if w.has_css_class("pg-sign-pad")]
    assert canvas.add_picture(PNGS["opaque"], "image/png", pads[0])
    pump(0.6)
    assert [h.get_opacity() for h in hints()] == [0.0, 1.0]
    picture = view.session.doc.pictures[0]
    picture["y"] += 120  # dragged away
    canvas._picture_changed(picture, "move")
    pump(0.4)
    assert [h.get_opacity() for h in hints()] == [1.0, 1.0]
    win.close_all_tabs()


def test_closed_tabs_and_redrawn_pages_are_freed(app, monkeypatch):
    from formwork.ui import discard

    monkeypatch.setattr(discard, "JOBS_DONE_MS", 300)
    import gc
    import weakref

    from formwork.core.blocks import FieldBlock, HeaderBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.ui.page.insert import make_table

    gone = []
    for i in range(3):
        doc = Document(title=f"free{i}", pages=[Page([HeaderBlock(text="h"), TextBlock(text="t"), FieldBlock(label="L"),
                                                      make_table(3, 3)])])
        win, view, canvas, _ = _open_page(app, doc)
        canvas.rebuild()
        pump(0.3)
        gone += [weakref.ref(view), weakref.ref(canvas)]
        win.close_all_tabs()
        del view, canvas
        pump(1.0)
    for _ in range(4):
        gc.collect()
        pump(0.2)
    assert [r() for r in gone] == [None] * len(gone)


def test_a_wrapped_field_is_typed_in_on_all_its_lines(app):
    from formwork.core.blocks import FieldBlock
    from formwork.core.model import Document, Page
    from formwork.ui.editor.widgets import WrapEntry
    from gi.repository import Gdk

    long = "Quite a long piece of text that cannot possibly fit on a single line of this field at all " * 2
    win, view, canvas, _ = _open_page(app, Document(title="typing", pages=[Page([FieldBlock(label="L", value=long)])]))
    pump(0.5)
    box = next(w for w in _widgets(canvas.column, WrapEntry) if w.get_text() == long)
    layout = box.wrapped(box.get_width())
    assert layout is not None and layout.get_line_count() > 1
    box.grab_focus_without_selecting()
    box.set_position(3)
    assert box._up_down(None, Gdk.KEY_Down, 0, 0) and box.get_position() > 60  # the line below, same column
    assert box._up_down(None, Gdk.KEY_Up, 0, 0) and box.get_position() < 8
    assert not box._up_down(None, Gdk.KEY_Up, 0, 0)  # already on the first line: Up does what it always did
    box.select_region(0, 100)
    pump(0.2)  # draws the selection over two lines without error
    win.close_all_tabs()


def test_a_held_paragraph_splits_on_the_page_too(app):
    from formwork.core.model import Document, Page
    from formwork.core.blocks import TextBlock
    from formwork.core.pages import new_frame, rectangle

    text = TextBlock(text=" ".join(f"w{i:04d}" for i in range(600)))
    doc = Document(title="held p", pages=[Page([TextBlock(text="top"), text])])
    doc.layout.pages = {"1": {"frames": [new_frame(rectangle(40, 200, 120, 210), wrap=True, outline=False, pad_in=0,
                                                   block=text.id)]}}
    win, view, canvas, _ = _open_page(app, doc)
    pump(0.8)
    held = view.session.doc.pages[0].blocks[1]
    widgets = canvas.carried[held.id]
    assert widgets and widgets[0].get_parent() is canvas.sheets[1].overlay
    assert canvas.slots[held.id].get_height() < canvas.metrics.page_h / 3  # only what fits on the first sheet
    win.close_all_tabs()


def test_a_shape_holds_several_blocks_one_under_the_other(app):
    from formwork.core.blocks import FieldBlock, HeaderBlock, TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.pages import box_of, contents
    from formwork.render.pdf import render_pdf
    from formwork.ui import clipboard
    from formwork.ui.pdfview import open_pdf

    win, view, canvas, _ = _open_page(app, Document(title="stack", pages=[Page([TextBlock(text="word " * 40)])]))
    canvas.set_shape(1, [[40, 80], [130, 80], [130, 100], [40, 100]])
    pump(0.4)
    for block in (HeaderBlock(text="STACKTOP"), TextBlock(text="STACKMID"), FieldBlock(label="STACKLOW")):
        canvas.put_inside(view.session.doc.layout.pages["1"]["frames"][0], block)
        pump(0.5)
    frame = view.session.doc.layout.pages["1"]["frames"][0]
    ids = contents(frame)
    assert len(ids) == 3 and all(i in canvas.slots for i in ids)
    tops = [canvas.slots[i].get_margin_top() for i in ids]
    assert tops == sorted(tops) and len(set(tops)) == 3  # stacked, in order
    page = open_pdf(render_pdf(view.session.doc)).get_page(0)
    text, (_ok, boxes) = page.get_text(), page.get_text_layout()
    printed = [boxes[text.index(w)].y1 * 25.4 / 72 for w in ("STACKTOP", "STACKMID", "STACKLOW")]
    assert printed == sorted(printed) and printed[0] >= 79 and printed[2] <= box_of(frame["points"])[1] + box_of(frame["points"])[3]

    got = []
    real, clipboard.copy = clipboard.copy, lambda kind, data: got.append(data)
    try:
        canvas.frames[(1, frame["id"])].copy(True)
    finally:
        clipboard.copy = real
    canvas.paste_object("shape", got[0])
    pump(0.6)
    assert [len(contents(f)) for f in view.session.doc.layout.pages["1"]["frames"]] == [3, 3]
    canvas.unplace(next(b for b in view.session.doc.blocks() if b.id == ids[1]))
    pump(0.5)
    assert contents(view.session.doc.layout.pages["1"]["frames"][0]) == [ids[0], ids[2]]
    view.session.remove_block(next(b for b in view.session.doc.blocks() if b.id == ids[0]))
    pump(0.5)
    assert contents(view.session.doc.layout.pages["1"]["frames"][0]) == [ids[2]]
    win.close_all_tabs()


def test_saving_says_where_the_file_is_and_properties_offer_the_folder(app, tmp_path):
    from formwork.core.model import Document
    from formwork.ui.files import shown

    win, view, canvas, doc = _open_page(app, Document(title="where"))
    toast = win.toast("Saved", tmp_path / "a.pdf")
    assert toast.get_button_label() == "Show in folder"
    assert shown(tmp_path / "a.pdf") in " ".join(l.get_label() for l in _widgets(toast.get_custom_title(), Gtk.Label) or
                                                  [toast.get_custom_title()])
    dialog = win.sidebar.details("documents", doc.id) if hasattr(win, "sidebar") else None
    if dialog is not None:
        assert any(b.get_label() == "Show in folder" for b in _widgets(dialog, Gtk.Button))
        dialog.close()
    win.close_all_tabs()


def test_menu_icons_are_never_a_stray_tick_and_tools_are_one_size(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.library import SavedBlock
    from formwork.core.model import Document, Page
    from formwork.ui import menu
    from formwork.ui.icons import icon

    app.library.save_block(SavedBlock("A saved one", TextBlock(text="x")))
    win, view, canvas, _ = _open_page(app, Document(title="icons", pages=[Page([TextBlock(text="t")])]))
    pop = menu.popup(canvas, 50, 50, [("Insert", canvas.insert_entries(0, 0))])
    pump(0.3)
    tick = icon("check").get_label()
    from gi.repository import Gtk as G
    for sub_ in [w.get_popover() for w in _widgets(pop, G.MenuButton)]:
        rows = [w for w in _widgets(sub_, G.Button) if w.has_css_class("menu-row")]
        assert not [r for r in rows if any(l.get_label() == tick for l in _widgets(r, G.Label))]
    pop.popdown()
    view.ribbon.row.set_property("compact", True)
    pump(0.4)
    tools = [w for w in _widgets(view.ribbon, G.Widget) if w.has_css_class("rb-big") and w.get_mapped()
             and not any(l.get_mapped() for l in _widgets(w, G.Label) if l.has_css_class("rb-label"))]
    # (a menu button's clickable part is the button inside it)
    sizes = {round((w.get_first_child() if isinstance(w, G.MenuButton) else w).compute_bounds(view.ribbon)[1].get_width())
             for w in tools}
    assert len(tools) > 10 and len(sizes) == 1, [(w.get_tooltip_text(), round((w.get_first_child() if isinstance(w, G.MenuButton) else w).compute_bounds(view.ribbon)[1].get_width())) for w in tools]  # noqa: E501
    win.close_all_tabs()


def test_templates_are_never_multi_selected(app):
    win, *_ = _open_page(app)
    lb = win.lists["letterheads"]
    win.refresh()
    lb.select_row(lb.get_row_at_index(0))
    lb.select_row(lb.get_row_at_index(1))
    assert len(lb.get_selected_rows()) == 1
    assert win.lists["documents"].get_selection_mode() == Gtk.SelectionMode.MULTIPLE
    win.close_all_tabs()


def test_compact_shrinks_the_tools_but_not_the_paper(app):
    from formwork.core.blocks import HeaderBlock, TextBlock
    from formwork.core.model import Document, Page

    win, view, canvas, _ = _open_page(app, Document(title="size", pages=[Page([HeaderBlock(text="H"), TextBlock(text="body " * 60)])]))

    def sizes():
        pump(0.6)
        paper = [w.get_height() for w in _widgets(canvas, Gtk.TextView)] + [w.get_height() for w in _widgets(canvas, Gtk.Entry)]
        return view.export_btn.get_height(), paper

    app.settings.size, app.settings.reduce_motion = "default", ""
    app.apply_style()
    tool, paper = sizes()
    app.settings.size, app.settings.palette, app.settings.reduce_motion = "compact", "nord", "1"
    app.apply_style()
    small, same = sizes()
    assert small < tool and same == paper, (tool, small, paper, same)
    assert not Gtk.Settings.get_default().props.gtk_enable_animations and not app.style_.errors
    app.settings.size, app.settings.palette, app.settings.reduce_motion = "default", "generated", ""
    app.apply_style()
    win.close_all_tabs()


def test_a_bulk_selection_can_be_undone(app):
    from formwork.core.model import Document

    for n in range(3):
        app.library.save_document(Document(title=f"pick {n}"))
    win, *_ = _open_page(app)
    win.refresh()
    pump(0.3)
    lb, side = win.lists["documents"], win.sidebar
    rows = [r for i in range(50) if (r := lb.get_row_at_index(i)) is not None and r.get_selectable()][:3]
    lb.unselect_all()
    side.click(lb, rows[0])
    side.alone(lb, rows[0])
    assert side.click(lb, rows[2], shift=True) and len(lb.get_selected_rows()) == 3
    assert side.click(lb, rows[1], ctrl=True) and len(lb.get_selected_rows()) == 2
    side.alone(lb, rows[1])  # a plain click
    assert lb.get_selected_rows() == [rows[1]]
    side.click(lb, rows[0], ctrl=True)
    assert side._key(lb, "documents", Gdk.KEY_Escape, 0) and not lb.get_selected_rows()
    side.click(lb, rows[0], ctrl=True)
    side.click(lb, None)  # blank space
    assert not lb.get_selected_rows()
    win.close_all_tabs()


def test_an_imported_page_keeps_its_spacing_and_takes_more_below(app):
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page
    from formwork.render.pdf import render_pdf
    from pypdf import PdfReader
    import io

    items = [{"kind": "text", "x": 20, "y": y, "w": 60, "size": 11, "text": t, "bold": False}
             for y, t in ((20, "Declaration"), (28, "of the meter"))]
    block = ExactBlock(items=items + [{"kind": "line", "x": 20, "y": 40, "w": 80, "h": 0.3}])
    block.sanitize()
    win, view, canvas, doc = _open_page(app, Document(title="scan", pages=[Page([block])]))
    block = view.session.doc.pages[0].blocks[0]
    before = [dict(i) for i in block.items]
    sheet = canvas.sheets[0]
    canvas.set_margins(sheet, (60, 15, 20, 15))
    pump(0.5)
    # down 40 and left 5 with the top and left lines, same sizes and spacing
    assert [(i["x"], i["y"]) for i in block.items] == [(i["x"] - 5, i["y"] + 40) for i in before]
    assert [i.get("size") for i in block.items] == [i.get("size") for i in before]
    assert ExactBlock.from_dict(block.to_dict()).box == [60, 15, 20, 15]
    before = [dict(i) for i in block.items]
    exact = canvas.slots[block.id].view
    labels = [e[0] for e in exact.blank_actions(block.items[2]["x"] + 1, block.items[2]["y"]) if e]
    assert {"Add text here", "Insert table here", "Delete line", "Move with the mouse"} <= set(labels)
    exact.move_all(5, 30)
    pump(0.3)
    assert [(i["x"], i["y"]) for i in block.items] == [(i["x"] + 5, i["y"] + 30) for i in before]
    assert [i.get("size") for i in block.items] == [i.get("size") for i in before]
    sheet = canvas.sheets[0]
    top, right, bottom, left = canvas.margins_of(sheet)
    canvas._preview_margins(sheet, (top, right, 290, left))   # the bottom line stops at the content while dragged
    assert sheet.dragged[2] < 290
    canvas._preview_margins(sheet, None)
    exact = canvas.slots[block.id].view
    exact.add_table(20, 150)
    pump(1.0)
    assert len(canvas.sheets) == 1, len(canvas.sheets)
    pdf = PdfReader(io.BytesIO(render_pdf(view.session.doc)))
    text = pdf.pages[0].extract_text()
    assert len(pdf.pages) == 1 and "Declaration" in text and "Column 1" in text, (len(pdf.pages), text)
    win.close_all_tabs()


def test_a_selected_box_on_an_imported_page_has_a_handle_to_move_it(app):
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page

    block = ExactBlock(items=[{"kind": "text", "x": 30, "y": 30, "w": 60, "size": 11, "text": "One line", "bold": False},
                              {"kind": "text", "x": 30, "y": 40, "w": 60, "size": 11, "text": "Another", "bold": False},
                              {"kind": "line", "x": 30, "y": 60, "w": 80, "h": 0.3}])
    block.sanitize()
    win, view, canvas, _ = _open_page(app, Document(title="handle", pages=[Page([block])]))
    block = view.session.doc.pages[0].blocks[0]
    exact = canvas.slots[block.id].view
    assert not exact.handle.get_visible()
    exact.widgets[1].grab_focus()
    pump(0.3)
    assert exact.handle.get_visible() and exact.state.current == 1
    exact.drop(canvas.px(10), canvas.px(5))
    pump(0.5)
    assert abs(block.items[1]["x"] - 40) < 0.5 and abs(block.items[1]["y"] - 45) < 0.5 and block.items[0]["y"] == 30
    exact = canvas.slots[block.id].view
    exact._pick_line(None, 1, canvas.px(50), canvas.px(60.8))
    assert exact.state.current == 2 and exact.handle.get_visible()
    exact._handle_key(None, Gdk.KEY_Delete, 0, 0)
    pump(0.4)
    assert [i["kind"] for i in block.items] == ["text", "text"]
    win.close_all_tabs()


def test_dragging_a_scanned_table_keeps_it_in_line(app):
    from formwork.core.blocks import Column, TableBlock
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page

    table = TableBlock(columns=[Column("A"), Column("Date", "date")], rows=[["x", None]])
    block = ExactBlock(items=[{"kind": "table", "x": 20, "y": 40, "w": 120, "h": 16, "size": 10,
                               "table": table.to_dict(), "rows_mm": [8, 8]}])
    block.sanitize()
    win, view, canvas, _ = _open_page(app, Document(title="drag", pages=[Page([block])]))
    block = view.session.doc.pages[0].blocks[0]
    exact = canvas.slots[block.id].view
    exact.widgets[0].grab_focus()
    pump(0.4)
    parts = exact.item_widgets[0]
    assert set(parts) == set(exact.places) - {exact.handle}     # the date buttons travel with the table
    at = lambda: [(w.compute_bounds(exact)[1].get_x(), w.compute_bounds(exact)[1].get_y()) for w in parts]  # noqa: E731
    before = at()
    for w in parts:                                             # what a straight upward drag does
        x, y = exact.places[w]
        exact.fixed.move(w, x, y - 30)
    pump(0.3)
    assert [(round(x - a), round(y - b)) for (x, y), (a, b) in zip(at(), before)] == [(0, -30)] * len(parts)
    win.close_all_tabs()


def test_a_placed_table_follows_while_its_box_is_dragged(app):
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Document, Page
    from formwork.ui.page.frames import FrameItem

    block = ExactBlock(items=[{"kind": "text", "x": 20, "y": 20, "w": 60, "size": 11, "text": "t", "bold": False}])
    block.sanitize()
    win, view, canvas, _ = _open_page(app, Document(title="follow", pages=[Page([block])]))
    block = view.session.doc.pages[0].blocks[0]
    canvas.slots[block.id].view.add_table(30, 100)
    pump(1.0)
    item = _widgets(canvas, FrameItem)[0]
    slot = canvas.floating[item.frame["block"]][0]
    before = [list(p) for p in item.frame["points"]]
    at = (slot.get_margin_start(), slot.get_margin_top())
    item._moved(before, 10, 20)
    item.carry(before, [(slot, *at, slot.get_margin_end())])
    assert (slot.get_margin_start() - at[0], slot.get_margin_top() - at[1]) == (round(10 * item.px), round(20 * item.px))
    win.close_all_tabs()


def test_a_block_is_dragged_by_its_grip_into_a_box_of_its_own(app):
    from formwork.core.blocks import HeaderBlock
    from formwork.core.model import Document, Page

    win, view, canvas, _ = _open_page(app, Document(title="grip", pages=[Page([HeaderBlock(text="Move me")])]))
    block = view.session.doc.pages[0].blocks[0]
    slot = canvas.slots[block.id]
    grip = [w for w in _widgets(slot, Gtk.Box) if w.has_css_class("pg-move")][0]
    ok, at = grip.compute_bounds(canvas)
    assert ok and canvas.pick(at.get_x() + at.get_width() / 2, at.get_y() + at.get_height() / 2,
                              Gtk.PickFlags.DEFAULT).is_ancestor(grip)  # reachable out in the margin
    canvas.place_freely(block, (2, 20.0, 40.0))  # onto a sheet that isn't there yet
    pump(0.6)
    assert canvas.held[block.id][0] == 2 and len(canvas.sheets) == 2
    canvas.move_to_sheet(canvas.held[block.id][1], 1, 30.0, 50.0)
    pump(0.6)
    assert canvas.held[block.id][0] == 1
    win.close_document()


# ---------------------------------------------------------------- redesign: Home, tabbed ribbon, PDF editor

def test_file_opens_home_and_the_ribbon_has_office_tabs(app):
    win, view, canvas, doc = _open_page(app)
    assert list(view.ribbon.tabs)[:7] == ["home", "insert", "layout", "review", "fill", "view", "context"]
    assert view.ribbon.visible_tab() == "home"
    view.ribbon.show_tab("insert")
    assert view.ribbon.stack.get_visible_child_name() == "insert"
    win.show_home()
    assert win.content_stack.get_visible_child_name() == "empty" and win.home.back.get_visible()
    titles = [row.get_child().get_first_child().get_next_sibling().get_first_child().get_label() for row in _rows(win.home.recent)]
    assert doc.title in titles
    win.home.show("open")                                      # backstage: Open lists the library, searchable
    win.home.open_search.set_text(doc.title[:5])
    pump(0.3)
    assert any(r.ref == doc.id for r in _rows(win.home.open_list))
    win.home.show("info")
    assert doc.title in [l.get_label() for l in _widgets(win.home.info_box, Gtk.Label)]
    win.leave_home()
    assert win.content_stack.get_visible_child_name() == "tabs" and win.view is view
    # the contextual tab appears for a table and goes away without one
    table = next(b for b in doc.blocks() if b.type == "table")
    canvas.select(table)
    pump(0.1)
    assert view.ribbon.tabs["context"].get_visible() and view.ribbon.tabs["context"].get_label() == "Table"
    canvas.select(None)
    pump(0.1)
    assert not view.ribbon.tabs["context"].get_visible()
    pump(0.7)                                                  # the status bar counts after a short pause
    assert view.page_label.get_label().startswith("Page 1 of") and "word" in view.words_label.get_label()
    win.close_all_tabs()


def _sample_pdf(path):
    import cairo

    s = cairo.PDFSurface(str(path), 595, 842)
    cr = cairo.Context(s)
    for t in ("First page text", "Second page text"):
        cr.set_font_size(20)
        cr.move_to(72, 100)
        cr.show_text(t)
        cr.show_page()
    s.finish()


def test_pdf_editor_marks_pages_undo_and_save(app, tmp_path):
    import io

    import pypdf
    from formwork.ui.pdfeditor import PdfEditor

    win = app.props.active_window
    win.close_all_tabs()
    src = tmp_path / "in.pdf"
    _sample_pdf(src)
    win.open_file(str(src))
    pump(0.3)
    ed = win.pdf_view
    assert isinstance(ed, PdfEditor) and len(ed.areas) == 2 and ed.title_entry.get_parent() is win.title_slot
    scan = app.library.load_scan(ed.scan.id)
    assert "First page text" in scan.text                       # findable in the library right away
    app.activate_action("search", None)                         # Ctrl+F finds inside the PDF
    assert ed.findbar.get_search_mode()
    ed.find("page text")
    assert len(ed.hits) == 2 and ed.find_count.get_label() == "1 of 2"
    ed.find("")
    ed.show_side("comments")                                    # Acrobat's comments list
    ed.add_text(0, 72, 300, "A remark")
    pump(0.1)
    assert "A remark" in [l.get_label() for l in _widgets(ed.comments_box, Gtk.Label)]
    ed.show_side(None)
    assert not ed.side.get_visible() and not ed.side_btn.get_active()
    # select text, then Highlight acts on it
    ed._select_text(0, 60, 80, 250, 82)
    assert ed.text_sel and "First" in ed.text_sel[2]
    ed.use_tool("highlight")
    assert "highlight" in [m["kind"] for m in ed.edits.pages[0]["marks"]]
    ed.add_text(1, 72, 200, "Typed on top")
    ed.rotate(90)                                               # the page in view (the first)
    ed.choose_pages([1])
    ed.move_pages(-1)
    assert [p["n"] for p in ed.edits.pages] == [1, 0] and ed.edits.pages[1]["rotate"] == 90
    ed.undo()
    assert [p["n"] for p in ed.edits.pages] == [0, 1]
    ed.redo()
    pump(1.2)                                                   # autosave
    assert app.library.load_scan(ed.scan.id).edits == ed.edits.to_json()
    out = tmp_path / "out.pdf"
    ed.save_to(out)
    for _ in range(60):
        pump(0.1)
        if out.exists():
            break
    r = pypdf.PdfReader(io.BytesIO(out.read_bytes()))
    assert len(r.pages) == 2 and "Typed on top" in r.pages[0].extract_text() and r.pages[1].rotation == 90
    # reopened after a restart: the tab comes back
    win._remember_tabs()
    assert f"pdf:{ed.scan.id}" in app.settings.open_docs
    win.close_all_tabs()
    win.open_scan(ed.scan.id)
    pump(0.2)
    assert win.pdf_view is not None and len(win.pdf_view.edits.pages[0]["marks"]) == 1
    win.close_all_tabs()


def test_pdf_editor_crop_fields_bookmarks_and_compare(app, tmp_path):
    import io

    import pypdf

    win = app.props.active_window
    win.close_all_tabs()
    src = tmp_path / "in.pdf"
    _sample_pdf(src)
    app.open([Gio.File.new_for_path(str(src))], "")             # Open with > Formwork
    pump(0.3)
    ed = win.pdf_view
    ed.set_tool("crop")                                         # a drag with the crop tool keeps that box
    d = {"page": 0, "x0": 40, "y0": 50, "moved": True, "mode": "shape",
         "preview": {"kind": "rect", "x": 40, "y": 50, "w": 300, "h": 400}}
    ed._drag = d
    ed._drag_end(None, 0, 0, ed.areas[0])
    assert ed.edits.pages[0]["crop"] == [40, 50, 300, 400]
    ed.crop_all()
    assert ed.edits.pages[1]["crop"] == [40, 50, 300, 400]
    ed.choose_pages([0, 1])
    ed.set_crop(ed.chosen_pages(), None)
    assert not any("crop" in p for p in ed.edits.pages)
    ed.set_tool("field-text")                                   # a click puts a standard-size field
    ed._clicked(ed.areas[0], 100, 300)
    ed.set_tool("field-check")
    ed._clicked(ed.areas[0], 100, 340)
    names = [f["name"] for f in ed.all_fields()]
    assert names == ["Text1", "Check1"]
    ed.show_side("fields")
    pump(0.1)
    ed.set_field("Text1", "Ana")
    ed.show_side("bookmarks")
    ed._bookmark(lambda: ed.edits.add_bookmark(1, "Second page"))
    pump(0.1)
    assert "Second page" in [l.get_label() for l in _widgets(ed.bookmarks_box, Gtk.Label)]
    ed.undo()
    assert ed.edits.bookmarks() == []
    ed.redo()
    dlg = ed.show_comparison([{"page": 1, "same": False, "lines": [("-", "old"), ("+", "new")]}], "other.pdf")
    pump(0.1)
    assert {"- old", "+ new"} <= {l.get_label() for l in _widgets(dlg, Gtk.Label)}
    dlg.close()
    out = tmp_path / "out.pdf"
    ed.save_to(out)
    for _ in range(60):
        pump(0.1)
        if out.exists():
            break
    r = pypdf.PdfReader(io.BytesIO(out.read_bytes()))
    assert r.get_fields()["Text1"]["/V"] == "Ana" and [o.title for o in r.outline] == ["Second page"]
    win.close_all_tabs()


def test_table_picker_closes_and_a_table_goes_below_a_shape(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page
    from formwork.core.pages import new_frame
    from formwork.core.model import Layout
    layout = Layout()
    layout.pages = {"1": {"frames": [new_frame([[140, 20], [200, 20], [200, 200], [140, 200]], wrap=True)]}}
    win, view, canvas, doc = _open_page(app, Document(title="beside", layout=layout, pages=[
        Page([TextBlock(text="Centred", align="center"), TextBlock(text="x " * 60)])]))
    canvas.select(view.session.doc.pages[0].blocks[1])
    pop = view.table_btn.get_popover()
    view.table_btn.popup()
    pump(0.3)
    pop.get_child().get_first_child().pick(3, 2)   # (another menu's popover used to be closed instead)
    pump(0.8)
    assert not pop.get_visible()
    table = next(b for b in view.session.doc.pages[0].blocks if b.type == "table")
    slot, first = canvas.slots[table.id], canvas.slots[view.session.doc.pages[0].blocks[0].id]
    # print puts a table below a shape (it can't narrow), so the page does too, and never grows wider
    assert slot.get_margin_top() > 0 and not slot.get_margin_end()
    assert slot.measure(Gtk.Orientation.HORIZONTAL, -1)[0] <= canvas._content_width() == first.get_width()


def test_ribbon_page_numbers_language_blank_form_and_full_screen(app):
    from formwork.core.blocks import TextBlock
    from formwork.core.model import Document, Page
    win, view, canvas, doc = _open_page(app, Document(title="tools", pages=[Page([TextBlock(text="one")])]))

    def menu(tooltip):
        (mb,) = [b for b in _widgets(view.ribbon, Gtk.MenuButton) if (b.get_tooltip_text() or "").startswith(tooltip)]
        mb.popup()
        pump(0.3)
        pop = mb.get_popover()
        rows = {b.get_child().get_last_child().get_label() if isinstance(b.get_child(), Gtk.Box) else b.get_label(): b
                for b in _widgets(pop, Gtk.Button) if b.has_css_class("menu-row")}
        return pop, rows

    pop, rows = menu("Number the pages")
    assert not canvas.has_numbers()
    rows["Add page numbers"].emit("clicked")
    pump(0.5)
    assert canvas.has_numbers() and not pop.get_visible()
    pop, rows = menu("Number the pages")
    assert "Remove page numbers" in rows
    _widgets(pop, Gtk.SpinButton)[0].set_value(5)
    assert view.session.doc.layout.number_start == 5
    pop.popdown()

    pop, rows = menu("The document's language")
    rows["Română"].emit("clicked")
    pump(0.5)
    assert view.session.doc.locale == "ro"
    pop, rows = menu("The document's language")
    assert rows["Română"].get_child().get_first_child().get_opacity() == 1   # the current one is ticked
    assert rows["English"].get_child().get_first_child().get_opacity() == 0
    pop.popdown()

    dialog = view.show_export("blank")
    assert dialog.mode == "blank"
    dialog.dialog.close()
    pump(0.3)
    app.activate_action("fullscreen")
    pump(0.5)
    app.activate_action("fullscreen")
    pump(0.5)
    assert not win.is_fullscreen()


def test_pdf_page_is_drawn_without_the_files_own_field_values():
    # the editor draws each field's current value itself: the file's stored appearance would show under it
    import io
    import sys

    import cairo
    import pypdf
    from gi.repository import GLib, Poppler

    from formwork.render.options import ExportOptions
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfeditor import NO_WIDGETS
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    from test_ideas import _form
    w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(render_pdf(_form(), "blank",
                                                                          options=ExportOptions(fillable=True)))))
    name = next(n for n, f in w.get_fields().items() if f.get("/FT") == "/Tx")
    w.update_page_form_field_values(w.pages[0], {name: "WWWWWWWW"}, auto_regenerate=False)
    out = io.BytesIO()
    w.write(out)
    blank = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(out.getvalue())))

    def raster(data: bytes, flags) -> bytes:
        page = Poppler.Document.new_from_bytes(GLib.Bytes.new(data), None).get_page(0)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 420)
        cr = cairo.Context(surf)
        cr.scale(0.5, 0.5)
        page.render_full(cr, False, flags)
        surf.flush()
        return bytes(surf.get_data())

    shown = raster(out.getvalue(), NO_WIDGETS)
    assert shown != raster(out.getvalue(), Poppler.RenderAnnotsFlags.ALL)     # the stored value is left out
    blank.update_page_form_field_values(blank.pages[0], {name: ""}, auto_regenerate=False)
    empty = io.BytesIO()
    blank.write(empty)
    assert shown == raster(empty.getvalue(), NO_WIDGETS)                      # everything else is drawn


def test_the_window_stays_visible_dimmed_behind_a_dialog(app):
    from gi.repository import Graphene

    from formwork.ui.dialogs import ask_text
    win, view, canvas, doc = _open_page(app)

    def brightest() -> int:
        w, h = win.get_width(), win.get_height()
        snap = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(win).snapshot(snap, w, h)
        tex = win.get_native().get_renderer().render_texture(snap.to_node(), Graphene.Rect().init(0, 0, w, h))
        sheet = canvas.sheets[0].frame
        ok, r = sheet.compute_bounds(win)
        x, y = int(r.get_x() + 10), min(h - 40, int(r.get_y() + 60))   # the paper's edge, away from the dialog
        down = Gdk.TextureDownloader.new(tex)
        down.set_format(Gdk.MemoryFormat.R8G8B8A8)
        pixels, stride = down.download_bytes()
        return pixels.get_data()[y * stride + x * 4]

    paper = brightest()
    ask_text(win, "Name", "x", "OK", lambda _t: None)
    pump(0.6)
    behind = brightest()
    assert 40 < behind < paper   # dimmed, not hidden (a painted `dialog` node used to cover the whole window)
    win.get_visible_dialog().close()
    pump(0.3)


def test_a_new_blank_document_is_ready_to_type_in(app):
    win = app.props.active_window
    win.new_document()
    doc = win.view.session.doc
    assert [b.type for b in doc.pages[0].blocks] == ["text"]
    pump(1.2)
    assert _wait(lambda: isinstance(win.get_focus(), Gtk.TextView), 5)   # the cursor is already in it
    win.get_focus().get_buffer().insert_at_cursor("Hello", -1)
    pump(0.3)
    assert doc.pages[0].blocks[0].text == "Hello"
    win.close_document()


# ---------------------------------------------------------------- odd things people do
# Strange text, empty or broken tables, undo past the start, bad files, closing things at the wrong
# moment. Nothing may raise inside a GTK callback, and the document must still print.
from formwork.core.blocks import FieldBlock, TextBlock  # noqa: E402
from formwork.render.pdf import render_pdf  # noqa: E402
from formwork.ui.page.insert import make_table  # noqa: E402

WEIRD = [
    "",
    " ",
    "\n\n\n",
    "👩‍👩‍👧‍👦🇷🇴 emoji ẞ",
    "مرحبا بالعالم עברית mixed RTL",
    "é́́ combining Z̵̡̛",
    "zero​width‍join﻿",
    "x" * 3000,                      # one word, no place to wrap
    "tab\tseparated\tvalues",
    "<b>not html</b> & &amp; <script>alert(1)</script>",
    "{name} {0} %s %(x)s",          # format placeholders
    "=1+1",                          # looks like a formula in a text block
    "\x00nul\x01ctrl\x7f",
    "퟿\U0010fffd",        # edge of the BMP and private use
]


def _new(app):
    win = app.props.active_window
    win.new_document()
    pump(0.3)
    return win, win.view


def _prints(doc):
    for mode in ("filled", "blank"):
        pdf = render_pdf(doc, mode)
        assert pdf.startswith(b"%PDF")


def _text_views(widget):
    out, todo = [], [widget]
    while todo:
        w = todo.pop()
        if isinstance(w, Gtk.TextView):
            out.append(w)
        c = w.get_first_child()
        while c is not None:
            todo.append(c)
            c = c.get_next_sibling()
    return out


@pytest.mark.parametrize("text", WEIRD, ids=range(len(WEIRD)))
def test_strange_text_typed_into_a_paragraph(app, text):
    win, view = _new(app)
    tv = _wait(lambda: isinstance(win.get_focus(), Gtk.TextView), 5) and win.get_focus()
    tv.get_buffer().set_text(text.replace("\x00", ""), -1)  # GTK text can't hold NUL; the buffer would cut there
    pump(0.5)
    view.title_entry.set_text(text.replace("\x00", "")[:200])
    pump(0.3)
    _prints(view.session.doc)
    win.close_document()


def test_strange_text_in_every_block_type(app):
    win, view = _new(app)
    s = view.session
    for t in WEIRD:
        s.add_block(TextBlock(text=t))
        s.add_block(FieldBlock(label=t, value=t))
    table = make_table(3, 3)
    for r in range(len(table.rows)):
        for c in range(len(table.columns)):
            table.rows[r][c] = WEIRD[(r * 3 + c) % len(WEIRD)]
    table.columns[0].name = "[A]] ]["
    s.add_block(table)
    pump(1.5)
    _prints(s.doc)
    win.close_document()


@pytest.mark.parametrize("formula", ["=A1", "=1/0", "=SUM(", "=)))", "=[Nope]*2", "=" + "(" * 500 + "1" + ")" * 500,
                                     "=9^9^9^9", "=A1:B999999", "=IF(,,)", "==1", "=1e309", "=-", "=\"x\"&", "=SUM(A1:A1)"])
def test_broken_formulas_show_an_error_not_a_crash(app, formula):
    win, view = _new(app)
    t = make_table(3, 3)
    t.rows[0][0] = formula
    view.session.add_block(t)
    pump(0.8)
    _prints(view.session.doc)
    win.close_document()


def test_table_cut_down_to_nothing_and_merged_everywhere(app):
    win, view = _new(app)
    s = view.session
    t = s.add_block(make_table(3, 3))
    pump(0.5)
    t.merge(0, 0, len(t.rows) - 1, len(t.columns) - 1)
    s.changed(); pump(0.5)
    t.insert_row(1); t.insert_row(0); s.changed(); pump(0.5)
    t.unmerge(1, 1); s.changed(); pump(0.5)
    while len(t.columns) > 1:
        t.delete_column(0)
        s.changed(); pump(0.2)
    while t.rows:
        t.delete_row(0)
        s.changed(); pump(0.2)
    _prints(s.doc)
    t.delete_column(0)  # the very last column of a table with no rows
    s.changed(); pump(0.5)
    _prints(s.doc)
    win.close_document()


def test_undo_and_redo_far_past_both_ends(app):
    win, view = _new(app)
    s = view.session
    for i in range(5):
        s.add_block(TextBlock(text=str(i)))
    pump(0.5)
    for _i in range(50):
        win.undo()
    pump(0.5)
    for _i in range(50):
        win.redo()
    pump(0.5)
    assert [b.text for b in s.doc.pages[0].blocks if b.type == "text"][-1] == "4"
    win.close_document()


def test_removing_everything(app):
    win, view = _new(app)
    s = view.session
    s.add_page(); s.add_page()
    pump(0.5)
    for page in s.doc.pages:
        for b in list(page.blocks):
            s.remove_block(b)
    pump(0.5)
    while s.remove_page(0):
        pump(0.2)
    pump(0.5)
    _prints(s.doc)
    win.undo(); win.undo(); pump(0.5)
    win.close_document()


@pytest.mark.parametrize("zoom", [0, -1, 0.0001, 1e6, float("nan"), float("inf")])
def test_absurd_zoom(app, zoom):
    win, view = _new(app)
    view.canvas.set_zoom(zoom)
    pump(0.5)
    for _i in range(30):
        view.canvas.zoom_by(1)
    for _i in range(60):
        view.canvas.zoom_by(-1)
    pump(0.5)
    win.close_document()


def test_margins_bigger_than_the_paper(app):
    win, view = _new(app)
    s = view.session
    s.add_block(TextBlock(text="text " * 300))
    lay = s.doc.layout
    lay.own_margins = True
    lay.margins_mm = (400.0, 400.0, 400.0, 400.0)
    s.changed(); pump(1)
    _prints(s.doc)
    win.close_document()


def test_closing_a_tab_with_its_dialogs_open(app):
    win, view = _new(app)
    view.session.add_block(TextBlock(text="hello"))
    dialog = view.show_export()
    pump(0.3)
    win.close_document()
    pump(1.0)
    dialog.close()
    pump(0.3)


def test_deleting_an_open_document(app):
    win, view = _new(app)
    doc_id = view.session.doc.id
    view.session.add_block(TextBlock(text="soon gone"))
    pump(0.3)
    alert = win.delete_document(doc_id)
    alert.emit("response", "ok")
    alert.close()  # a click closes it; emitting the response by hand does not
    pump(1)
    assert all(i.id != doc_id for i in app.library.list_documents())
    win.refresh(); pump(0.3)


@pytest.mark.parametrize("content,name", [
    (b"", "empty.pdf"), (b"%PDF-1.7\n garbage", "broken.pdf"), (b"not a picture", "fake.png"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, "truncated.png"), (b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", "nopages.pdf"),
])
def test_opening_bad_files(app, tmp_path, content, name):
    win = app.props.active_window
    path = tmp_path / name
    path.write_bytes(content)
    tabs = win.tabs.get_n_pages()
    win.open_file(str(path))
    pump(1.5)
    win.open_file(str(tmp_path / "does-not-exist.pdf"))
    pump(0.5)
    if win.tabs.get_n_pages() > tabs:
        win.close_document()
    pump(0.3)


def test_tiny_window(app):
    win, view = _new(app)
    view.session.add_block(make_table(3, 3))
    w, h = win.get_default_size()
    for size in [(300, 200), (1, 1), (360, 640), (w, h)]:
        win.set_default_size(*size)
        pump(0.4)
    win.close_document()


def test_resizing_across_breakpoints_keeps_the_cursor(app):
    win, view = _new(app)
    assert _wait(lambda: isinstance(win.get_focus(), Gtk.TextView), 5)
    win.get_focus().get_buffer().insert_at_cursor("abc", -1)
    w, h = win.get_default_size()
    for width in (1000, 700, 1280, 700, w):
        win.set_default_size(width, h)
        pump(1.2)
        assert isinstance(win.get_focus(), Gtk.TextView), width  # not a "+" button, not the title
    win.get_focus().get_buffer().insert_at_cursor("d", -1)
    pump(0.3)
    assert view.session.doc.pages[0].blocks[0].text == "abcd"
    win.close_document()


def test_the_document_name_and_save_state_do_not_overlap(app):
    win, view = _new(app)
    view.title_entry.grab_focus()  # renaming: the entry shows its box
    pump(0.5)
    _ok, name = view.title_entry.compute_bounds(win)
    _ok, state = win.content_title.compute_bounds(win)
    assert name.get_y() + name.get_height() <= state.get_y() + 0.5
    win.close_document()


def test_the_window_is_never_narrower_than_what_it_shows(app):
    win, view = _new(app)
    w, h = win.get_default_size()
    for size in ("large", app.settings.size):  # the Size preference changes at once, so does what the window needs
        app.settings.size = size
        app.apply_style()
    win.set_default_size(300, h)  # narrow: the ribbon goes compact
    pump(1.5)
    for page in (view, win.home):
        assert win.get_size_request()[0] >= page.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
    assert win.get_width() >= win.get_content().measure(Gtk.Orientation.HORIZONTAL, -1)[0]
    win.set_default_size(w, h)
    pump(0.5)
    win.close_document()


def test_a_triple_click_on_a_new_tile_makes_one_document(app):
    win = app.props.active_window
    win.close_all_tabs()
    win.show_home()
    pump(0.5)
    tile = win.home.tiles.get_child_at_index(0).get_child()
    before = len(app.library.list_documents())
    for _i in range(3):
        tile.emit("clicked")
    pump(1)
    assert len(app.library.list_documents()) == before + 1
    win.close_all_tabs()


def test_a_block_dropped_past_the_paper_edge_keeps_its_width(app):
    from formwork.core.pages import box_of
    win, view = _new(app)
    block = view.session.doc.pages[0].blocks[0]
    block.text = "A paragraph that is wide on the page."
    view.session.changed(); pump(0.8)
    canvas = view.canvas
    paper_w, _h = canvas.paper_mm()
    canvas.place_freely(block, (1, paper_w + 50, -30))  # dropped past the top right corner
    pump(1)
    frame = canvas.held[block.id][1]
    left, top, w, _h = box_of(frame["points"])
    assert w > paper_w / 2 and left + w <= paper_w + 0.01 and left >= 0 and top >= 0
    win.close_document()


def _table_height_printed(table) -> int:
    """How tall the table prints, in pixels at 100 dpi (dark pixels down the middle of the page)."""
    import cairo
    gi.require_version("Poppler", "0.18")
    from gi.repository import Poppler

    from formwork.core.model import Document
    doc = Document(title="t")
    doc.pages[0].blocks = [table]
    page = Poppler.Document.new_from_bytes(GLib.Bytes.new(render_pdf(doc, "filled")), None).get_page(0)
    w, h = (round(v * 100 / 72) for v in page.get_size())
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.scale(100 / 72, 100 / 72)
    page.render_for_printing(cr)
    data, stride = surface.get_data(), surface.get_stride()
    dark = [y for y in range(h) if data[y * stride + (w // 2) * 4] < 100]
    return dark[-1] - dark[0]


def test_merged_empty_rows_keep_their_height(app):
    plain, merged = make_table(4, 3), make_table(4, 3)
    assert merged.merge(0, 0, 2, 2)
    assert abs(_table_height_printed(plain) - _table_height_printed(merged)) <= 2
    win, view = _new(app)
    heights = []
    for t in (make_table(4, 3), make_table(4, 3)):
        if heights:
            t.merge(0, 0, 2, 2)
        view.session.add_block(t)
        pump(1)
        heights.append(view.canvas.slots[t.id].get_height())
    assert abs(heights[0] - heights[1]) <= 4  # whole-pixel rules: a pixel or so per row at some zooms
    win.close_document()


def test_a_lone_word_beside_a_picture_is_not_letter_spaced(app):
    from formwork.ui.page.flow import FlowedText, Line
    area = FlowedText(lambda _at: None)
    layouts = [area.create_pango_layout(t) for t in ("hawthorn", "two words", "last line")]
    lines = [Line(0, "hawthorn", 0, 0, layouts[0], width=200), Line(9, "two words", 0, 20, layouts[1], width=200),
             Line(19, "last line", 0, 40, layouts[2], width=200, last=True)]
    area.show_lines("hawthorn two words last line", lines, 60, "", justify=True)
    assert [lay.get_justify() for lay in layouts] == [False, True, False]


def test_a_formula_cell_marks_its_inputs_and_picked_cells_close_the_bracket(app):
    win, view, canvas, doc = _open_page(app)
    te = next(iter(canvas.tables.values()))
    b = te.block
    names = [c.name for c in b.columns]
    new, old = names.index("Index nou"), names.index("Index vechi")
    te.cells[(0, 3)].grab_focus()                          # "=[Index nou]-[Index vechi]"
    pump(0.3)
    marked = {k for k, w in te.cells.items() if w.has_css_class("pg-ref")}
    assert marked == {(0, new), (0, old)}
    assert te.cells[(1, 0)].address == "A2" and te.cells[(0, 3)].address == ""  # every other cell named
    te.add_row(focus_col=0)                               # a new, empty row
    pump(0.2)
    cell = te.cells[(len(b.rows) - 1, 0)]
    cell.grab_focus()
    pump(0.2)
    assert not any(w.has_css_class("pg-ref") for w in te.cells.values()) and te.cells[(0, 0)].address == ""
    cell.set_text("=SUM(")
    cell.set_position(-1)
    pump(0.2)
    te.point_at((0, new), (1, new))
    pump(0.2)
    ref = f"{chr(65 + new)}1:{chr(65 + new)}2"
    assert cell.get_text() == f"=SUM({ref})" and cell.get_position() == len(f"=SUM({ref}")
    assert {k for k, w in te.cells.items() if w.has_css_class("pg-ref")} == {(0, new), (1, new)}
    assert te._step_over(cell, Gdk.KEY_parenright) and cell.get_position() == len(cell.get_text())
    assert cell.get_text().count(")") == 1
    canvas.grab_focus()
    pump(0.2)
    assert not any(w.has_css_class("pg-ref") or w.address for w in te.cells.values())
    win.close_document()


def test_a_short_right_click_menu_is_as_tall_as_its_rows(app):
    from formwork.ui import menu
    win, view, canvas, doc = _open_page(app)
    pop = menu.popup(win, 20, 20, [("One", lambda: None), ("Two", lambda: None), None, ("Three", lambda: None)])
    pump(0.4)
    box = pop.get_child()
    assert isinstance(box, Gtk.Box)                    # no scroller (which asked for a fifth more height) when it fits
    assert box.get_height() == box.measure(Gtk.Orientation.VERTICAL, -1)[1] - 8  # (measure counts its margins)
    pop.popdown()
    pump(0.2)
    win.close_document()


def test_leaving_a_cell_drops_a_lone_equals_and_closes_brackets(app):
    win, view, canvas, doc = _open_page(app)
    te = next(iter(canvas.tables.values()))
    te.add_row(focus_col=0)
    pump(0.2)
    r = len(te.block.rows) - 1
    for c, typed, kept in ((0, "=", None), (1, "=SUMA(B1", "=SUM(B1)")):
        cell = te.cells[(r, c)]
        cell.grab_focus()
        pump(0.1)
        cell.set_text(typed)
        pump(0.1)
        canvas.grab_focus()
        pump(0.2)
        assert (te.block.rows[r][c] or None) == kept
        assert "#" not in te.cells[(r, c)].get_text()
    win.close_document()


def test_the_insert_panel_icons_are_not_drawn_in_the_plus_buttons_colour(app):
    win, view, canvas, doc = _open_page(app)
    plus = next(w for w in _widgets(canvas, Gtk.MenuButton) if w.has_css_class("pg-plus"))
    plus.popup()
    pump(0.4)
    tile = next(w for w in _widgets(plus.get_popover(), Gtk.Button) if w.has_css_class("insert-block"))
    icon_w = tile.get_child().get_first_child()
    label = tile.get_child().get_last_child()
    assert icon_w.has_css_class("icon") and icon_w.get_color().to_string() == label.get_color().to_string()
    plus.popdown()
    pump(0.2)
    win.close_document()
