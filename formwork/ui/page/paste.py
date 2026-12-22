"""Ctrl+V on the page: copied spreadsheet cells become a table (or fill the table you are in); other
text pastes as usual."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from ...core.blocks import TextBlock
from ...core.paste import MAX_INPUT, Grid, read_grid, to_table
from .. import clipboard
from ..editor.table import CellEntry, TableEditor
from ...i18n import _


def read_clipboard(done: Callable[[str | None, str | None], None], clipboard: Gdk.Clipboard | None = None) -> None:
    """Call `done(html, text)` with what the clipboard offers."""
    clipboard = clipboard or Gdk.Display.get_default().get_clipboard()
    formats = clipboard.get_formats()

    def text(html: str | None) -> None:
        def got(cb, result) -> None:
            try:
                plain = cb.read_text_finish(result)
            except GLib.Error:
                plain = None
            done(html, plain)

        clipboard.read_text_async(None, got)

    if not formats.contain_mime_type("text/html"):
        text(None)
        return

    def got_html(cb, result) -> None:
        try:
            stream, _mime = cb.read_finish(result)
        except GLib.Error:
            text(None)
            return
        sink = Gio.MemoryOutputStream.new_resizable()

        def collected(out, res) -> None:
            try:
                out.splice_finish(res)
                data = bytes(sink.steal_as_bytes().get_data() or b"")[:MAX_INPUT]
            except GLib.Error:
                data = b""
            wide = data[:2] in (b"\xff\xfe", b"\xfe\xff")
            text(data.decode("utf-16" if wide else "utf-8", "replace") or None)

        sink.splice_async(stream, Gio.OutputStreamSpliceFlags.CLOSE_SOURCE | Gio.OutputStreamSpliceFlags.CLOSE_TARGET,
                          GLib.PRIORITY_DEFAULT, None, collected)

    clipboard.read_async(["text/html"], GLib.PRIORITY_DEFAULT, None, got_html)


def _cell_with_focus(focus: Gtk.Widget | None) -> tuple[TableEditor, CellEntry] | None:
    cell = None
    while focus is not None:
        if isinstance(focus, CellEntry):
            cell = focus
        if isinstance(focus, TableEditor) and cell is not None:
            return focus, cell
        focus = focus.get_parent()
    return None


def paste(canvas, html: str | None, text: str | None, focus: Gtk.Widget | None = None,
          at: tuple[int, int] | None = None) -> str:
    """Put the clipboard where it belongs. Returns "cells", "table", "text" or "" (nothing to do here,
    let the text box paste it itself). `at` = (page, index) when pasting from the insert menu."""
    grid: Grid | None = read_grid(html, text)
    inside = _cell_with_focus(focus) if at is None else None
    if grid is not None and inside is not None:
        editor, cell = inside
        if cell.row is not None:  # onto a data cell: fill from there
            editor.paste_grid(cell.row, cell.col, grid)
            return "cells"
        return ""
    typing = isinstance(focus, (Gtk.Text, Gtk.TextView)) and at is None
    box = focus.get_parent() if focus is not None else None
    if at is None and box is not None and box.has_css_class("pg-x"):
        return ""  # a box of an imported form: paste into it, don't add a table elsewhere
    if grid is None:
        if typing or not text or not text.strip():
            return ""
        block, kind = TextBlock(text=text.strip()), "text"
    else:
        block, kind = to_table(grid, canvas.ctx.locale), "table"
    if at is not None:
        canvas.insert_at(*at, block)
    else:
        selected = canvas.selected_block
        if isinstance(selected, TextBlock) and not selected.text.strip():
            canvas.session.replace_block(selected, block)  # an empty paragraph just becomes it
        else:
            canvas.insert_after_selection(block)
    if kind == "table":
        canvas.toast(_("Pasted a table: {value} rows, {value2} columns (Ctrl+Z undoes)").format(value=len(block.rows), value2=len(block.columns)))
    return kind


def _text_offered(formats: Gdk.ContentFormats) -> bool:
    return (formats.contain_mime_type("text/html") or formats.contain_mime_type("text/plain")
            or formats.contain_mime_type("text/plain;charset=utf-8") or formats.contain_gtype(str))


def _picture_offered(formats: Gdk.ContentFormats) -> bool:
    return not _text_offered(formats) and (formats.contain_gtype(Gdk.Texture) or any(
        m.startswith("image/") for m in (formats.get_mime_types() or [])))


def paste_picture(canvas) -> None:
    """A picture copied in another app (a screenshot, an image from a web page)."""
    from .. import pagepaint

    def got(clipboard, result) -> None:
        try:
            texture = clipboard.read_texture_finish(result)
        except GLib.Error:
            texture = None
        if texture is None:
            canvas.toast(_("That picture can't be pasted."))
            return
        data = pagepaint.fit_photo(bytes(texture.save_to_png_bytes().get_data()))
        canvas.add_picture(data, "image/jpeg" if data.startswith(b"\xff\xd8") else "image/png", photo=True)

    Gdk.Display.get_default().get_clipboard().read_texture_async(None, got)


def paste_anything(canvas, field: Gtk.Widget | None = None) -> None:
    """The one Paste: ours, a picture, spreadsheet cells, or text into `field` (else a new block)."""
    if clipboard.holds_object():
        clipboard.read(canvas.paste_object)
        return
    formats = Gdk.Display.get_default().get_clipboard().get_formats()
    if _picture_offered(formats):
        paste_picture(canvas)
        return
    inner = field.get_delegate() if isinstance(field, Gtk.Entry) else field

    def done(html: str | None, text: str | None) -> None:
        if not paste(canvas, html, text, inner) and inner is not None:
            inner.grab_focus()
            inner.activate_action("clipboard.paste", None)

    read_clipboard(done)


def handle_ctrl_v(canvas, focus: Gtk.Widget | None) -> bool:
    """True when we take over the key press."""
    if clipboard.holds_object():
        clipboard.read(canvas.paste_object)
        return True
    formats = Gdk.Display.get_default().get_clipboard().get_formats()
    if _picture_offered(formats):
        paste_picture(canvas)
        return True
    if not _text_offered(formats):
        return False

    def done(html: str | None, text: str | None) -> None:
        if not paste(canvas, html, text, focus) and focus is not None:
            focus.activate_action("clipboard.paste", None)

    read_clipboard(done)
    return True
