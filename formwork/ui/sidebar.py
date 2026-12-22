"""The library lists: folders, picking several, drag and drop, right-click menus and "where is it".

The window owns the lists and what opening a row means; this module owns how rows are organised.
A row has `ref = (kind, id)`, a folder row `ref = ("folder", id)`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk  # noqa: E402

from ..core.library import SavedBlock
from ..core.model import Document, Letterhead, new_id
from ..index.fts import KIND_BLOCK, KIND_DOCUMENT, KIND_LETTERHEAD, KIND_SCAN
from . import dialogs
from .files import folder_button
from .icons import icon
from .page.sheet import popover_menu
from .selectable import selectable
from ..i18n import _

KINDS = {"documents": KIND_DOCUMENT, "blocks": KIND_BLOCK, "letterheads": KIND_LETTERHEAD, "scans": KIND_SCAN}


class Sidebar:
    def __init__(self, window) -> None:
        self.window = window

    @property
    def library(self):
        return self.window.app.library

    # ------------------------------------------------------------ wiring
    def attach(self, lb: Gtk.ListBox, key: str) -> None:
        # templates are used or edited one at a time: no multi-select, so no bulk actions
        lb.set_selection_mode(Gtk.SelectionMode.SINGLE if key == "letterheads" else Gtk.SelectionMode.MULTIPLE)
        press = Gtk.GestureClick(button=0)
        press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", lambda g, _n, x, y: self._pressed(g, lb, key, x, y))
        lb.add_controller(press)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, k, _code, mods: self._key(lb, key, k, mods))
        lb.add_controller(keys)
        self._drop(lb, lb, None)  # dropped on no folder: back to the top level

    def _pressed(self, gesture, lb, key: str, x: float, y: float) -> None:
        state = gesture.get_current_event_state()
        button, row = gesture.get_current_button(), lb.get_row_at_y(int(y))
        if button == 3:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.menu(lb, key, row, x, y)
        elif button == 1:
            ctrl, shift = (bool(state & m) for m in (Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK))
            if self.click(lb, row, ctrl, shift):
                if row is not None:
                    row.grab_focus()  # so Delete and Escape work on what was chosen
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)  # choosing several: nothing opens

    def click(self, lb, row, ctrl: bool = False, shift: bool = False) -> bool:
        """What a click does to the selection. True when that is all it does.

        The list's own handling only ever adds to a multiple selection when rows open on one click."""
        if row is None:
            lb.unselect_all()
        elif row.ref[0] == "folder" or lb.get_selection_mode() != Gtk.SelectionMode.MULTIPLE:
            return False
        elif shift and self.anchor is not None and self.anchor.get_parent() is lb:
            first, last = sorted((self.anchor.get_index(), row.get_index()))
            lb.unselect_all()
            for i in range(first, last + 1):
                if lb.get_row_at_index(i).get_selectable():
                    lb.select_row(lb.get_row_at_index(i))
            return True
        elif ctrl:
            lb.unselect_row(row) if row.is_selected() else lb.select_row(row)
            self.anchor = row
            return True
        else:
            self.anchor = row
        return False

    anchor = None  # where a Shift+click range starts

    def alone(self, lb, row) -> None:
        """A row opened by a plain click or Enter is the only one selected (not on press: that would break
        dragging several)."""
        if lb.get_selection_mode() == Gtk.SelectionMode.MULTIPLE and row.get_selectable():
            lb.unselect_all()
            lb.select_row(row)

    def _key(self, lb, key: str, keyval: int, mods) -> bool:
        if keyval == Gdk.KEY_Escape and lb.get_selected_rows():
            lb.unselect_all()
            return True
        if keyval == Gdk.KEY_Delete:
            refs = self.selected(lb)
            if refs:
                self.delete(key, refs)
            return True
        if keyval == Gdk.KEY_Menu or keyval == Gdk.KEY_F10 and mods & Gdk.ModifierType.SHIFT_MASK:
            row = lb.get_focus_child()
            if row is not None:
                ok, bounds = row.compute_bounds(lb)
                self.menu(lb, key, row, 24, bounds.get_y() + 20 if ok else 20)
            return True
        return False

    @staticmethod
    def selected(lb) -> list[str]:
        return [row.ref[1] for row in lb.get_selected_rows() if row.ref[0] != "folder"]

    # ------------------------------------------------------------ filling
    def fill(self, key: str, rows: list[tuple[str, str, Gtk.ListBoxRow]]) -> None:
        """Folders first, each with what is in it, then the rest."""
        lb = self.window.lists[key]
        lb.unselect_all()  # remove_all() on a list with several rows selected never returns
        while (old := lb.get_row_at_index(0)) is not None:
            lb.remove(old)
        filing, closed = self.library.filing(), set(self.window.app.settings.closed_folders.split(","))
        every = self.library.folders(KINDS[key])
        inside: dict[str, list] = {ident: [] for ident in every}
        loose = []
        for entry in rows:
            inside.get(filing.get(entry[1]), loose).append(entry)
        under: dict[str | None, list[str]] = {}
        for ident, _path in self.library.list_folders(KINDS[key]):
            parent = every[ident][1]
            under.setdefault(parent if parent in every else None, []).append(ident)

        def count(ident: str) -> int:
            return len(inside[ident]) + sum(count(child) for child in under.get(ident, []))

        def show(ident: str, depth: int) -> None:
            name = every[ident][0]
            row = self._folder_row(lb, ident, name, count(ident), ident in closed)
            row.set_margin_start(20 * depth)
            lb.append(row)
            if ident not in closed:
                for child in under.get(ident, []):
                    show(child, depth + 1)
                for entry in inside[ident]:
                    self._add(lb, entry, name, 20 * (depth + 1))

        for ident in under.get(None, []):
            show(ident, 0)
        for entry in loose:
            self._add(lb, entry, "", 0)

    def _add(self, lb, entry, folder: str, indent: int) -> None:
        kind, ref, row = entry
        row.ref = (kind, ref)
        row.set_margin_start(indent)
        title = getattr(row, "title", "")
        if title:
            row.set_tooltip_text(f"{folder} / {title}" if folder else title)
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)

        def prepare(_s, _x, _y, row=row):
            refs = self.selected(lb) if row.is_selected() else [row.ref[1]]
            return Gdk.ContentProvider.new_for_value(GObject.Value(str, "\n".join(refs)))

        drag.connect("prepare", prepare)
        row.add_controller(drag)
        lb.append(row)

    def _folder_row(self, lb, ident: str, name: str, count: int, closed: bool) -> Gtk.ListBoxRow:
        box = Gtk.Box(spacing=8)
        box.add_css_class("item-row")
        box.append(icon("chevron_right" if closed else "expand_more"))
        box.append(icon("folder" if closed else "folder_open"))
        box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3))
        number = Gtk.Label(label=str(count))
        number.add_css_class("dim")
        box.append(number)
        row = Gtk.ListBoxRow(child=box, selectable=False)
        row.ref = ("folder", ident)
        row.update_property([Gtk.AccessibleProperty.LABEL], [(_("Folder {name}, {count} items, closed") if closed else _("Folder {name}, {count} items, open")).format(name=name, count=count)])
        self._drop(row, lb, ident)
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)  # a folder can be dragged into another
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(GObject.Value(str, f"folder:{ident}")))
        row.add_controller(drag)
        return row

    def _drop(self, widget, lb, folder: str | None) -> None:
        target = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)

        def dropped(_t, value: str, _x, _y) -> bool:
            GLib.idle_add(lambda: (self.move([v for v in value.split("\n") if v], folder), False)[1])
            return True

        target.connect("drop", dropped)
        widget.add_controller(target)

    def toggle(self, ident: str) -> None:
        settings = self.window.app.settings
        closed = {c for c in settings.closed_folders.split(",") if c}
        closed ^= {ident}
        settings.closed_folders = ",".join(sorted(closed))
        settings.save()
        GLib.idle_add(lambda: (self.window.refresh(), False)[1])

    # ------------------------------------------------------------ folders
    def move(self, refs: list[str], folder: str | None) -> None:
        for ref in refs:
            if ref.startswith("folder:"):
                self.library.move_folder(ref.removeprefix("folder:"), folder)
        self.library.move_to_folder([r for r in refs if not r.startswith("folder:")], folder)
        self.window.refresh()

    def new_folder(self, key: str, then: list[str] = (), parent: str | None = None) -> Adw.AlertDialog:
        def ok(name: str) -> None:
            ident = self.library.add_folder(KINDS[key], name, parent)
            self.move(list(then), ident) if then else self.window.refresh()

        return dialogs.ask_text(self.window, _("New folder"), "", _("Create"), ok, _("Name"))

    def _rename_folder(self, key: str, ident: str) -> None:
        name = self.library.folders(KINDS[key])[ident][0]
        dialogs.ask_text(self.window, _("Rename folder"), name, _("Rename"),
                         lambda new: (self.library.rename_folder(ident, new), self.window.refresh()))

    # ------------------------------------------------------------ menus
    def menu(self, lb, key: str, row, x: float, y: float) -> Gtk.Popover:
        w = self.window
        actions: list[tuple[str, str, Callable]] = []
        if row is None:
            actions = [(_("New folder…"), "create_new_folder", lambda: self.new_folder(key))]
        elif row.ref[0] == "folder":
            ident = row.ref[1]
            actions = [(_("Rename folder…"), "edit", lambda: self._rename_folder(key, ident)),
                       (_("New folder inside…"), "create_new_folder", lambda: self.new_folder(key, parent=ident)),
                       (_("Delete folder (keeps its contents)"), "delete",
                        lambda: (self.library.delete_folder(ident), w.refresh()))]
            if self.library.folders(KINDS[key])[ident][1]:
                actions.insert(2, (_("Move to top level"), "close", lambda: self.move([f"folder:{ident}"], None)))
        else:
            if not row.is_selected():
                lb.unselect_all()
                lb.select_row(row)
            refs, ref = self.selected(lb), row.ref[1]
            move = (_("Move to…"), "drive_file_move", lambda: self.move_menu(lb, key, refs, x, y))
            delete = (_("Delete {refs}…").format(refs=len(refs)) if len(refs) > 1 else _("Delete…"), "delete", lambda: self.delete(key, refs))
            copy = (_("Duplicate"), "content_copy", lambda: self.duplicate(key, refs))
            if len(refs) > 1:
                actions = [move]
                if key == "documents":
                    actions += [(_("Add a tag…"), "tag", lambda: self.tag(refs)),
                                (_("Export as one PDF…"), "download", lambda: self.export(refs))]
                if key != "scans":
                    actions.append(copy)
                actions.append(delete)
            elif key == "documents":
                actions = [(_("Open"), "description", lambda: w.open_document(ref)),
                           (_("Rename…"), "edit", lambda: self.rename(key, ref)),
                           (_("Tags…"), "tag", lambda: w.edit_tags(ref)), copy, move,
                           (_("Export…"), "download", lambda: (w.open_document(ref), w.view.show_export())),
                           (_("Properties"), "info", lambda: self.details(key, ref)), delete]
            elif key == "blocks":
                actions = [(_("Edit"), "tune", lambda: w.open_block(ref)),
                           (_("Insert"), "add", lambda: w.insert_saved(ref, empty=False)),
                           (_("Rename…"), "edit", lambda: w.rename_saved(ref)), copy, move,
                           (_("Properties"), "info", lambda: self.details(key, ref)), delete]
            elif key == "scans":
                actions = [(_("Open"), "description", lambda: w.open_scan(ref)),
                           (_("Rename…"), "edit", lambda: self.rename(key, ref)), move,
                           (_("Save the original file…"), "download", lambda: self.save_original(ref)),
                           (_("Properties"), "info", lambda: self.details(key, ref)), delete]
            else:
                stored = any(lh.id == ref for lh in self.library.list_letterheads())
                actions = [(_("New document from template"), "note_add", lambda: w.new_from_template(ref)),
                           (_("Apply to document"), "check", lambda: w.apply_template(ref)),
                           (_("Edit…") if stored else _("Customise…"), "edit", lambda: w.edit_letterhead(w.keep_template(ref)))]
                if stored:
                    actions += [copy, move, delete]
            actions.append((_("New folder…"), "create_new_folder", lambda: self.new_folder(key, refs)))
        return popover_menu(lb, actions, x, y)

    def move_menu(self, lb, key: str, refs: list[str], x: float, y: float) -> Gtk.Popover:
        actions = [(name, "folder", lambda i=ident: self.move(refs, i)) for ident, name in self.library.list_folders(KINDS[key])]
        actions += [(_("No folder"), "close", lambda: self.move(refs, None)),
                    (_("New folder…"), "create_new_folder", lambda: self.new_folder(key, refs))]
        return popover_menu(lb, actions, x, y)

    # ------------------------------------------------------------ one or many
    def delete(self, key: str, refs: list[str]) -> Adw.AlertDialog:
        w, lib = self.window, self.library
        mine = {lh.id for lh in lib.list_letterheads()}
        if key == "letterheads":
            refs = [r for r in refs if r in mine]  # the ready-made ones stay

        def go() -> None:
            for ref in refs:
                if key == "documents":
                    page = w._find_tab("doc", ref)
                    if page is not None:
                        w.tabs.close_page(page)  # closing saves, so it has to happen before the delete
                    lib.delete_document(ref)
                elif key == "blocks":
                    page = w._find_tab("block", ref)
                    if page is not None:
                        page.get_child().session.deleted = True
                        w.tabs.close_page(page)
                    lib.delete_block(ref)
                elif key == "scans":
                    page = w._find_tab("scan", ref)
                    if page is not None:
                        w.tabs.close_page(page)
                    lib.delete_scan(ref)
                else:
                    w.remove_template(ref)
            lib.move_to_folder(refs, None)
            w._remember_tabs()
            w.refresh()
            w.toast(_("Deleted {refs}").format(refs=len(refs)) if len(refs) > 1 else _("Deleted"))

        what = f"“{self.name(key, refs[0])}”" if len(refs) == 1 else f"{len(refs)} items"
        return dialogs.confirm(w, _("Delete {what}?").format(what=what), _("Removed from the library. This can't be undone."), _("Delete"), go)

    def name(self, key: str, ref: str) -> str:
        lib = self.library
        if key == "documents":
            return next((i.title for i in lib.list_documents() if i.id == ref), _("Untitled"))
        if key == "blocks":
            return lib.load_block(ref).name
        if key == "scans":
            return lib.load_scan(ref).title
        return self.window.template(ref).name

    def duplicate(self, key: str, refs: list[str]) -> None:
        lib, filing = self.library, self.library.filing()
        for ref in refs:
            if key == "documents":
                made = Document.from_dict(lib.load_document(ref).to_dict())
                made.id, made.title = new_id(), f"{made.title} (copy)"
                made.meta.pop("exported_to", None)
                lib.save_document(made)
            elif key == "blocks":
                old = lib.load_block(ref)
                made = SavedBlock(f"{old.name} (copy)", old.block)
                lib.save_block(made)
            else:
                made = Letterhead.from_dict(lib.load_letterhead(ref).to_dict())
                made.id, made.name = new_id(), f"{made.name} (copy)"
                lib.save_letterhead(made)
            if ref in filing:
                lib.move_to_folder([made.id], filing[ref])
        self.window.refresh()

    def rename(self, key: str, ref: str) -> None:
        lib, w = self.library, self.window

        def ok(name: str) -> None:
            if key == "scans":
                scan = lib.load_scan(ref)
                scan.title = name
                lib.save_scan(scan)
            else:
                page = w._find_tab("doc", ref)
                if page is not None:
                    page.get_child().title_entry.set_text(name)
                    return
                doc = lib.load_document(ref)
                doc.title = name
                lib.save_document(doc)
            w.refresh()

        dialogs.ask_text(w, _("Rename"), self.name(key, ref), _("Rename"), ok)

    def tag(self, refs: list[str]) -> None:
        def ok(tag: str) -> None:
            tags = {i.id: i.tags for i in self.library.list_documents()}
            for ref in refs:
                self.window.set_tags(ref, [*tags.get(ref, ()), *tag.split(",")])

        dialogs.ask_text(self.window, _("Add a tag to {refs} documents").format(refs=len(refs)), "", _("Add"), ok, _("e.g. water, 2027"))

    def export(self, refs: list[str], path=None) -> None:
        from ..render.pdf import render_many
        from .tools import choose_save

        def write(target) -> None:
            try:
                target.write_bytes(render_many([self.library.load_document(r) for r in refs], library=self.library))
            except Exception as e:  # noqa: BLE001 - the printer's errors are varied; say them
                self.window.toast(_("Export failed: {e}").format(e=e))
                return
            self.window.toast(_("Saved"), target)

        if path is not None:
            write(path)
        else:
            choose_save(self.window, _("Save as one PDF"), "documents.pdf", write)

    def save_original(self, ref: str) -> None:
        from .tools import choose_save

        name, _mime, data = self.library.get_asset(self.library.load_scan(ref).asset_id)

        def write(target) -> None:
            try:
                target.write_bytes(data)
            except OSError as e:
                self.window.toast(_("Can't write {name}: {strerror}").format(name=target.name, strerror=e.strerror))

        choose_save(self.window, _("Save the original"), name, write)

    # ------------------------------------------------------------ where is it
    def facts(self, key: str, ref: str) -> list[tuple[str, str]]:
        lib = self.library
        folder = dict(lib.list_folders(KINDS[key])).get(lib.filing().get(ref, ""), "")
        name = self.name(key, ref)
        out = [(_("In Formwork"), " / ".join(p for p in (key.capitalize(), folder, name) if p))]
        if key == "documents":
            info = next(i for i in lib.list_documents() if i.id == ref)
            out.append((_("Changed"), datetime.fromtimestamp(info.updated).strftime("%d.%m.%Y %H:%M")))
            exported = lib.load_document(ref).meta.get("exported_to")
            if isinstance(exported, str):
                out.append((_("Last saved as PDF"), exported))
        elif key == "scans":
            scan = lib.load_scan(ref)
            file, mime, data = lib.get_asset(scan.asset_id)
            out += [(_("Original file"), file), (_("Type"), mime), (_("Size"), f"{len(data) / 1000:.0f} kB")]
        out.append((_("Library file"), str(lib.path)))
        return out

    def details(self, key: str, ref: str) -> Adw.AlertDialog:
        dialog = Adw.AlertDialog(heading=self.name(key, ref))
        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        for i, (label, value) in enumerate(self.facts(key, ref)):
            left = selectable(Gtk.Label(label=label, xalign=0, valign=Gtk.Align.START))
            left.add_css_class("dim")
            grid.attach(left, 0, i, 1, 1)
            grid.attach(selectable(Gtk.Label(label=value, xalign=0, wrap=True, max_width_chars=40, wrap_mode=2)), 1, i, 1, 1)
            if value.startswith("/"):  # a file: offer its folder
                grid.attach(folder_button(value), 2, i, 1, 1)
        dialog.set_extra_child(grid)
        dialog.add_response("close", _("Close"))
        dialog.present(self.window)
        return dialog
