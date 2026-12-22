"""The windows behind the Tools button: fill from a list, next month's copy, version history; plus
recovering documents from backups and tables to and from spreadsheet files."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .dialogs import local_path  # noqa: E402
from ..core.backup import back_up, documents_in, list_backups, recover
from ..core.batch import MAX_COPIES, convention_of, fill, label_of, matches, records, slots
from ..core.blocks import FieldBlock, TableBlock
from ..core.paste import to_table
from ..core.rollover import Plan, TablePlan, roll_over, suggest
from ..core.sheets import SheetError, format_for, read_table, table_formats
from .editor.widgets import calm, entry, labeled
from .icons import icon
from .selectable import selectable
from ..i18n import _, ngettext



def _button(label: str, ic: str, style: str, action: Callable[[], None]) -> Gtk.Button:
    b = Gtk.Button()
    inner = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
    inner.append(icon(ic))
    inner.append(Gtk.Label(label=label))
    b.set_child(inner)
    b.add_css_class(style)
    b.connect("clicked", lambda *_: action())
    return b


def _label(text: str, *classes: str) -> Gtk.Label:
    label = selectable(Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=48))
    for css in classes:
        label.add_css_class(css)
    return label


def _dialog(title: str, width: int = 520) -> tuple[Adw.Dialog, Gtk.Box]:
    """A dialog as tall as what is in it (scrolling when the window is smaller)."""
    dialog = Adw.Dialog(title=title, content_width=width)
    frame = Adw.ToolbarView()
    frame.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=8, margin_bottom=18,
                  margin_start=20, margin_end=20)
    frame.set_content(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                        max_content_height=640))
    dialog.set_child(frame)
    return dialog, box


def choose_open(parent: Gtk.Widget, title: str, done: Callable[[str, bytes], None], toast) -> None:
    dialog = Gtk.FileDialog(title=title)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    kinds = [kind for _name, kind in table_formats.items()]
    wanted = Gtk.FileFilter(name=" and ".join(k.label for k in kinds))
    for kind in kinds:
        for suffix in kind.suffixes:
            wanted.add_pattern(f"*{suffix}")
    filters.append(wanted)
    dialog.set_filters(filters)

    def chosen(d, result) -> None:
        try:
            file = d.open_finish(result)
            data = bytes(file.load_bytes(None)[0].get_data())
        except GLib.Error as e:
            if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                toast(_("Can't read that file: {message}").format(message=e.message))
            return
        done(file.get_basename() or "list", data)

    dialog.open(parent.get_root(), None, chosen)


def choose_save(parent: Gtk.Widget, title: str, name: str, done: Callable[[Path], None]) -> None:
    dialog = Gtk.FileDialog(title=title, initial_name=name)

    def chosen(d, result) -> None:
        try:
            path = local_path(d.save_finish(result), parent)
        except GLib.Error:
            return
        if path is None:
            return
        done(Path(path))

    dialog.save(parent.get_root(), None, chosen)


def _safe_name(text: str) -> str:
    return "".join(ch for ch in text if ch not in '/\\:*?"<>|').strip() or "document"


# ------------------------------------------------------------------ fill from a list


class BatchDialog:
    def __init__(self, view) -> None:
        self.view = view
        self.copies: list = []
        self.dialog, box = _dialog(_("Fill from a list"))
        names = slots(view.session.doc)
        if names:
            box.append(_label(_("Each row of a spreadsheet fills one copy. Name the columns like this:")))
            box.append(_label("  ·  ".join(names), "heading"))
        else:
            box.append(_label(_("This document has nothing to fill yet. Add fields, or write {{Name}} where a value should go.")))
        self.open_button = _button(_("Open Excel or CSV…"), "upload_file", "tonal",
                                   lambda: choose_open(view, _("Choose the list"), self.load, view.toast))
        self.open_button.set_sensitive(bool(names))
        box.append(self.open_button)
        self.summary = _label("")
        box.append(self.summary)
        self.save_button = _button(_("Save all as one PDF…"), "picture_as_pdf", "filled", self.choose)
        self.print_button = _button(_("Print all…"), "print", "tonal", self.print)
        for b in (self.save_button, self.print_button):
            b.set_sensitive(False)
            box.append(b)

    def present(self, parent) -> None:
        self.dialog.present(parent)

    def load(self, name: str, data: bytes) -> None:
        try:
            grid = read_table(name, data)
        except SheetError as e:
            self.summary.set_label(str(e))
            return
        doc = self.view.session.doc
        found = matches(doc, grid)
        rows = records(grid) if found else []
        convention = convention_of(grid, doc)
        self.copies = [fill(doc, r, convention) for r in rows]
        if self.copies:
            first = ", ".join(label_of(r, i) for i, r in enumerate(rows[:4], 1))
            left = grid.left_out + max(0, len(grid.rows) - 1 - MAX_COPIES)
            self.summary.set_label((_("Only the first {rows} rows are used; {left} are left out.\n").format(rows=len(rows), left=left) if left > 0 else "")
                                   + ngettext("{n} copy: {first}{more}\nFilling: {fields}", "{n} copies: {first}{more}\nFilling: {fields}", len(self.copies)).format(
                                       n=len(self.copies), first=first, more='…' if len(rows) > 4 else '', fields=', '.join(found)))
        else:
            self.summary.set_label(_("No column name matches this document, or the list has no rows."))
        for b in (self.save_button, self.print_button):
            b.set_sensitive(bool(self.copies))

    def choose(self) -> None:
        choose_save(self.view, _("Save all copies"), f"{_safe_name(self.view.session.doc.title)} (all).pdf", self.save)

    def save(self, path: Path) -> None:
        self._render(lambda pdf: (path.write_bytes(pdf), self.view.toast(_("Saved {value} copies").format(value=len(self.copies)), path)))

    def print(self) -> None:
        from . import printing

        doc = self.view.session.doc
        self._render(lambda pdf: printing.print_pdf(self.view.get_root(), pdf, doc.title, doc.layout.page_size,
                                                    doc.layout.orientation))

    def _render(self, use: Callable[[bytes], object]) -> None:
        import threading

        from ..core.library import Library
        from ..render.pdf import render_many

        copies, path = list(self.copies), self.view.app.library.path
        library = self.view.app.library
        for doc in copies:  # every copy gets its own document number, given only when they are made
            for block in doc.blocks():
                if getattr(block, "kind", "") == "serial" and not block.value:
                    prefix = block.unit.strip()
                    block.value = f"{prefix}{library.next_number(prefix or 'default'):04d}"
        self.dialog.close()
        self.view.toast(_("Preparing {copies} copies…").format(copies=len(copies)))

        def work() -> None:
            pdf = error = None
            try:
                library = Library(path)
                try:
                    pdf = render_many(copies, library=library)
                finally:
                    library.close()
            except Exception as e:  # noqa: BLE001 - shown to the user
                error = str(e) or e.__class__.__name__

            def done() -> bool:
                try:
                    if error:
                        self.view.toast(_("Can't make the copies: {error}").format(error=error))
                    else:
                        use(pdf)
                except OSError as e:
                    self.view.toast(_("Can't write the file: {value}").format(value=e.strerror or e))
                return False

            GLib.idle_add(done)

        threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ next month's copy


class RolloverDialog:
    def __init__(self, view) -> None:
        self.view = view
        doc = view.session.doc
        self.suggested = suggest(doc)
        self.carry_checks: list[tuple[str, int, int, Gtk.CheckButton]] = []
        self.clear_checks: list[tuple[str, Gtk.CheckButton]] = []
        self.dialog, box = _dialog(_("New copy for next time"))
        box.append(_label(_("Makes a new document from this one. The original stays as it is.")))
        self.title = entry(f"{doc.title} (next)", None, _("Name of the new document"))
        box.append(labeled(_("Name"), self.title))
        self.months = Gtk.SpinButton.new_with_range(0, 24, 1)
        calm(self.months).set_value(1)
        self.months.update_property([Gtk.AccessibleProperty.LABEL], [_("Move dates forward by months")])
        box.append(labeled(_("Move dates forward (months)"), self.months))
        tables = [b for b in doc.blocks() if isinstance(b, TableBlock)]
        for table in tables:
            plan = self.suggested.tables.get(table.id, TablePlan())
            pairs = list(plan.carry.items())
            box.append(_label(table.title or _("Table: ") + ", ".join(c.name for c in table.columns[:4]), "heading"))
            for source, target in pairs:
                check = Gtk.CheckButton(label=_("Move “{name}” into “{name2}”, and empty “{name}”").format(name=table.columns[source].name, name2=table.columns[target].name), active=True)
                box.append(check)
                self.carry_checks.append((table.id, source, target, check))
            if not pairs:
                box.append(_label(_("Choose the columns to empty:"), "dim"))
                row = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3)
                for i, col in enumerate(table.columns):
                    if col.formula:
                        continue
                    check = Gtk.CheckButton(label=col.name)
                    row.append(check)
                    self.clear_checks.append((f"{table.id}:{i}", check))
                box.append(row)
        fields = [b for b in doc.blocks() if isinstance(b, FieldBlock) and b.value and b.kind not in ("date", "period", "serial")]
        if fields:
            box.append(_label(_("Empty these fields"), "heading"))
            for block in fields:
                check = Gtk.CheckButton(label=f"{block.label or _('Field')}: {block.value[:30]}")
                box.append(check)
                self.clear_checks.append((block.id, check))
        box.append(_button(_("Create the new document"), "note_add", "filled", self.create))

    def present(self, parent) -> None:
        self.dialog.present(parent)

    def plan(self) -> Plan:
        plan = Plan(months=self.months.get_value_as_int())
        for table_id, source, target, check in self.carry_checks:
            table = plan.tables.setdefault(table_id, TablePlan())
            if check.get_active():
                table.carry[source] = target
                table.clear.add(source)
        for key, check in self.clear_checks:
            if not check.get_active():
                continue
            if ":" in key:
                table_id, column = key.split(":")
                plan.tables.setdefault(table_id, TablePlan()).clear.add(int(column))
            else:
                plan.clear_fields.add(key)
        for block in self.view.session.doc.blocks():  # tables without choices still get their dates moved
            if isinstance(block, TableBlock):
                plan.tables.setdefault(block.id, TablePlan())
        return plan

    def create(self) -> str:
        self.view.session.save()
        new = roll_over(self.view.session.doc, self.plan(), self.title.get_text().strip())
        self.view.app.library.save_document(new)
        self.dialog.close()
        root = self.view.get_root()
        root.refresh()
        root.open_document(new.id)
        return new.id


# ------------------------------------------------------------------ history


class HistoryDialog:
    def __init__(self, view) -> None:
        self.view = view
        self.dialog, box = _dialog(_("Version history"))
        versions = view.app.library.list_versions(view.session.doc.id)
        box.append(_label(_("A version is kept every five minutes or so while you work. Restoring one can be undone."), "dim"))
        self.rows: list[tuple[int, Gtk.Button]] = []
        if not versions:
            box.append(_label(_("Nothing older is kept yet.")))
        for version, saved in versions:
            old = view.app.library.load_version(version)
            when = GLib.DateTime.new_from_unix_local(int(saved)).format("%x %H:%M")
            words = old.search_text().split()
            row = Gtk.Box(spacing=10)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            text.append(_label(when, "heading"))
            text.append(_label(_("{title} · {words} words · {value}").format(title=old.title, words=len(words), value=' '.join(words[:8])), "tiny", "dim"))
            row.append(text)
            restore = Gtk.Button(label=_("Restore"), valign=Gtk.Align.CENTER)
            restore.add_css_class("tonal")
            restore.add_css_class("small")
            restore.connect("clicked", lambda *_, v=version: self.restore(v))
            row.append(restore)
            self.rows.append((version, restore))
            box.append(row)

    def present(self, parent) -> None:
        self.dialog.present(parent)

    def restore(self, version: int) -> None:
        old = self.view.app.library.load_version(version)
        self.view.app.library.keep_version(self.view.session.doc.id)  # the present state stays reachable
        self.view.session.replace_document(old)
        self.view.toast(_("Restored. Ctrl+Z goes back."))
        self.dialog.close()


# ------------------------------------------------------------------ backups


class BackupDialog:
    def __init__(self, app, window, folder: Path) -> None:
        self.app, self.window, self.folder = app, window, folder
        self.dialog, box = _dialog(_("Backups"))
        box.append(_label(_("The whole library is copied once a day; the last two weeks are kept. "
                          "Recovering a document adds it as a new copy and overwrites nothing."), "dim"))
        box.append(_button(_("Back up now"), "download", "tonal", self.back_up))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(self.list)
        self._fill()

    def present(self) -> None:
        self.dialog.present(self.window)

    def back_up(self) -> None:
        try:
            back_up(self.app.library, self.folder)
        except Exception as e:  # noqa: BLE001
            self.window.toast(_("Backup failed: {e}").format(e=e))
            return
        self.window.toast(_("Backed up"))
        self._fill()

    def _fill(self) -> None:
        while (child := self.list.get_first_child()) is not None:
            self.list.remove(child)
        backups = list_backups(self.folder)
        if not backups:
            self.list.append(_label(_("No backups yet.")))
        for path in backups:
            expander = Gtk.Expander(label=path.stem.removeprefix("library-"))
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=16, margin_top=4)
            expander.set_child(inner)
            expander.connect("notify::expanded", lambda w, _p, path=path, inner=inner: self._open(path, inner))
            self.list.append(expander)

    def _open(self, path: Path, inner: Gtk.Box) -> None:
        if inner.get_first_child() is not None:
            return
        try:
            found = documents_in(path)
        except Exception as e:  # noqa: BLE001 - a damaged backup
            inner.append(_label(_("This backup can't be read ({e}).").format(e=e)))
            return
        for ident, title, _updated in found:
            row = Gtk.Box(spacing=8)
            name = _label(title or _("Untitled"))
            name.set_hexpand(True)
            row.append(name)
            b = Gtk.Button(label=_("Recover"))
            b.add_css_class("small")
            b.connect("clicked", lambda *_, ident=ident: self.recover(path, ident))
            row.append(b)
            inner.append(row)
        if not found:
            inner.append(_label(_("No documents in it.")))

    def recover(self, path: Path, ident: str) -> None:
        try:
            new = recover(self.app.library, path, ident)
        except Exception as e:  # noqa: BLE001
            self.window.toast(_("Can't recover it: {e}").format(e=e))
            return
        self.window.refresh()
        self.window.open_document(new)
        self.dialog.close()


# ------------------------------------------------------------------ tables and files


def export_table(parent: Gtk.Widget, table: TableBlock, locale, toast, path: Path | None = None) -> None:
    def write(target: Path) -> None:
        try:
            kind = format_for(target.name)
            if kind is None:
                kind, base = table_formats["xlsx"], target.name
                target, n = target.with_name(f"{base}.xlsx"), 1
                while target.exists():  # the dialog never asked about this name: don't overwrite it
                    target, n = target.with_name(f"{base} ({n}).xlsx"), n + 1
            target.write_bytes(kind.write(table, locale))
        except OSError as e:
            toast(_("Can't write {name}: {value}").format(name=target.name, value=e.strerror or e))
            return
        toast(_("Saved"), target)

    if path is not None:
        write(path)
    else:
        choose_save(parent, _("Save the table ({value})").format(value=' or '.join(k.suffixes[0] for _n, k in table_formats.items())), f"{_safe_name(table.title or 'table')}.xlsx", write)


def import_table(canvas, name: str, data: bytes) -> bool:
    try:
        grid = read_table(name, data)
    except SheetError as e:
        canvas.toast(str(e))
        return False
    table = to_table(grid, canvas.ctx.locale)
    canvas.insert_after_selection(table)
    canvas.toast(_("Imported {value} rows").format(value=len(table.rows)) + (_("; {left_out} more were left out").format(left_out=grid.left_out) if grid.left_out else ""))
    return True
