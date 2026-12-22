"""Right-click menus: rows of icon and name, the editing commands first, with their shortcuts.

An entry is `(label, action)`, `(label, icon, action)` or `(label, action, options)`; `None` is a divider;
`(label, [entries])` opens a submenu, as does
`(label, build, {"panel": True})` with the widget `build(close)` returns. Options: `accel` (shown beside it), `enabled`, `checked` / `current`
(ticked when on) and `icon`."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk  # noqa: E402

from .icons import icon  # noqa: E402
from ..i18n import _

CUT, COPY, PASTE, SELECT_ALL = "<Control>x", "<Control>c", "<Control>v", "<Control>a"

ICONS = {  # (keyed by the label as shown, so translated too)
    _("Cut"): "content_cut", _("Copy"): "content_copy", _("Copy with contents"): "content_copy", _("Paste"): "content_paste",
    _("Delete"): "delete", _("Select all"): "select_all", _("Clear cells"): "close", _("Duplicate"): "add",
    _("Insert row above"): "arrow_upward", _("Insert row below"): "arrow_downward", _("Insert column left"): "arrow_upward",
    _("Insert column right"): "arrow_downward", _("Delete row"): "delete", _("Delete column"): "delete",
    _("Merge cells"): "table_chart", _("Split cell"): "view_agenda", _("Format column…"): "tune", _("Total row"): "function",
    _("Repeat header row"): "view_agenda", _("Position freely"): "open_with",
    _("Edit text"): "edit", _("Insert into shape"): "add", _("Change picture…"): "image", _("Insert picture…"): "image",
    _("Remove picture"): "close", _("Edit points"): "open_with", _("Add point"): "add", _("Remove point"): "close",
    _("Show outline"): "crop_square", _("Wrap page text around"): "view_agenda", _("Show on all pages"): "content_copy",
    _("Overflow into next shape"): "arrow_downward", _("Align text top"): "format_align_center",
    _("Align text middle"): "format_align_center", _("Format shape…"): "tune", _("Save to Blocks…"): "bookmark_add",
    _("Save to Blocks with contents…"): "bookmark_add", _("Place in line with text"): "close",
    _("In front of text"): "space_bar", _("Square wrapping"): "space_bar", _("Tight wrapping"): "space_bar",
    _("Print on blank copies"): "edit", _("Lock aspect ratio"): "crop_square", _("Format picture…"): "tune",
    _("Align left"): "format_align_left", _("Center"): "format_align_center", _("Align right"): "format_align_right",
    _("Position on this page only"): "open_with", _("Hide number on this page"): "close", _("Reset position"): "undo",
    _("Heading"): "title", _("Text"): "text_fields", _("Field"): "edit", _("Table"): "table_chart",
    _("Signature line"): "horizontal_rule", _("Spacer"): "space_bar", _("Insert text box"): "text_fields",
    _("Insert shape…"): "crop_square", _("Insert"): "add", _("Replace signature…"): "signature",
    _("Convert to fill-in field"): "edit", _("Convert to printed text"): "text_fields", _("Text field"): "text_fields",
    _("Date field"): "calendar_month", _("Time field"): "event", _("Add text below"): "add", _("Add field below"): "add",
    _("Move up"): "arrow_upward", _("Move down"): "arrow_downward", _("Add to dictionary"): "add",
    _("Picture…"): "image", _("From Blocks"): "bookmark",
}


def _shortcut(accel: str) -> str:
    ok, key, mods = Gtk.accelerator_parse(accel)
    return Gtk.accelerator_get_label(key, mods) if ok else accel


def rows(entries: list, close: Callable[[], None], actions: dict, labels: list) -> Gtk.Box:
    """The entries as a column of menu rows; picking one calls `close`, then its action."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    opened: list = [None]  # the submenu now showing: pointing at a row opens its own and shuts any other
    for entry in entries:
        if entry is None:
            if box.get_first_child() is not None:
                box.append(Gtk.Separator(margin_top=2, margin_bottom=2))
            continue
        if len(entry) == 3 and isinstance(entry[1], str):
            entry = (entry[0], entry[2], {"icon": entry[1]})
        label, action, options = (*entry, {})[:3]
        on = options.get("checked", options.get("current"))
        name = options.get("icon") or ICONS.get(label) or ("tag" if "current" in options else "")
        if label.startswith("Ignore "):
            name = "close"
        labels.append(label)
        inner = Gtk.Box(spacing=8)
        # a tick only means "this is on"; an entry without an icon of its own keeps the space, empty
        inner.append(icon("check" if on else name) if on or name else Gtk.Box(width_request=18))
        inner.append(Gtk.Label(label=label, xalign=0, hexpand=True))
        if isinstance(action, list) or options.get("panel"):
            inner.append(icon("chevron_right"))
            pop = Gtk.Popover(has_arrow=False)

            def shut(pop=pop) -> None:
                pop.popdown()
                close()

            if options.get("panel"):  # `action` builds what the submenu shows
                panel = action(shut)
                for side in ("set_margin_top", "set_margin_bottom", "set_margin_start", "set_margin_end"):
                    getattr(panel, side)(4)
            else:
                panel = rows(action, shut, actions, labels)
            sub = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                     propagate_natural_width=True, child=panel)
            pop.set_child(sub)
            button = Gtk.MenuButton(popover=pop, direction=Gtk.ArrowType.RIGHT)
            pop.anchor = (button, 0, 0)
            pop.connect("show", lambda p, sub=sub: sub.set_max_content_height(room(p, flip=False)))
            button.set_child(inner)
            button.add_css_class("menu-sub")
        else:
            if options.get("accel"):
                hint = Gtk.Label(label=_shortcut(options["accel"]), margin_start=12)
                hint.add_css_class("dim")
                hint.add_css_class("small")
                inner.append(hint)
            actions[label if label not in actions else f"{label} ({len(actions)})"] = action
            button = Gtk.Button(child=inner)
            button.add_css_class("menu-row")
            button.set_sensitive(options.get("enabled", True))
            button.connect("clicked", lambda *_, fn=action: (close(), GLib.idle_add(lambda: (fn(), False)[1])))
        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_, b=button: _hovered(opened, b))
        button.add_controller(hover)
        said = _("{label}, on").format(label=label) if on else label
        button.update_property([Gtk.AccessibleProperty.LABEL], [said])
        box.append(button)
    return box


def _hovered(opened: list, button: Gtk.Widget) -> None:
    mine = button if isinstance(button, Gtk.MenuButton) else None
    if opened[0] is not None and opened[0] is not mine:
        opened[0].popdown()
    opened[0] = mine
    if mine is not None:
        mine.popup()


def popover(parent: Gtk.Widget, x: float, y: float) -> Gtk.Popover:
    """An empty menu pointing at (x, y) of `parent`, gone once closed."""
    pop = Gtk.Popover(has_arrow=False)
    # hung on the page view where there is one, which holds still while a cell under the menu moves
    holder = parent
    while holder is not None and not getattr(holder, "holds_menus", False):
        holder = holder.get_parent()
    moved = parent.translate_coordinates(holder, x, y) if holder is not None else None
    if moved is not None:
        parent, (x, y) = holder, moved
    pop.set_parent(parent)
    pop.anchor = (parent, x, y)  # (for sizing the menu to the room there is, see scrolled)
    rect = Gdk.Rectangle()
    rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
    pop.set_pointing_to(rect)
    root = parent.get_root()
    had = root.get_focus() if root is not None else None
    caret = None
    if isinstance(had, Gtk.Editable):
        caret = tuple(had.get_selection_bounds()[:2]) or (had.get_position(),) * 2

    def closed(p: Gtk.Popover) -> None:
        # Closed by a click elsewhere, GTK hands the focus to some widget near the menu (often a table cell),
        # and typing then lands there. Give it back to where it was, or to nothing; a chosen action runs later
        # (idle) and may still move it.
        if root is not None:
            back = had if had is not None and had.get_root() is root and had.get_mapped() else None
            root.set_focus(back)
            if back is not None and isinstance(back, Gtk.Editable):  # focusing an entry selects it all: undo that
                back.select_region(*caret)
        GLib.idle_add(lambda: (p.unparent(), False)[1])

    pop.connect("closed", closed)
    return pop


def room(pop: Gtk.Popover, flip: bool = True, need: int = 0) -> int:
    """How tall the menu may be without leaving the window: it opens downwards, or upwards when there is more
    room above the click, and scrolls when even that is too short. (Compositors don't all move a popup that
    would run off the screen, so it must fit by itself.)"""
    parent, x, y = getattr(pop, "anchor", (pop.get_parent(), 0, 0))
    root = parent.get_root() if parent is not None else None
    if root is None:
        return 500
    found = parent.compute_point(root, Graphene.Point().init(x, y)) if hasattr(parent, "compute_point") else None
    at = found[1].y if found and found[0] else root.get_height() / 2
    below, above = root.get_height() - at - 24, at - 24
    if not flip:  # a submenu beside its row can slide up and down the whole window
        return int(max(160, root.get_height() - 48))
    if need <= below or below >= above:
        return int(max(160, below))
    pop.set_position(Gtk.PositionType.TOP)
    return int(max(160, above))


def scrolled(child: Gtk.Widget, pop: Gtk.Popover) -> Gtk.Widget:
    """`child` itself when there is room for all of it, else inside a scroller that fits the window.
    (A ScrolledWindow asks for about a fifth more height than its child: the menu got an empty band.)"""
    pop.set_child(child)  # measured in place, with the menu's styles
    need = child.measure(Gtk.Orientation.VERTICAL, -1)[1] + 16
    limit = room(pop, need=need)
    pop.set_child(None)
    if need <= limit:
        return child
    return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                              propagate_natural_width=True, max_content_height=limit, child=child)


def popup(parent: Gtk.Widget, x: float, y: float, entries: list) -> Gtk.Popover:
    """Show `entries` at (x, y) of `parent`. The menu keeps `actions` ({label: action}) and `labels`."""
    pop = popover(parent, x, y)
    pop.actions, pop.labels = {}, []
    box = rows(entries, pop.popdown, pop.actions, pop.labels)
    for side in ("set_margin_top", "set_margin_bottom", "set_margin_start", "set_margin_end"):
        getattr(box, side)(4)
    pop.set_child(scrolled(box, pop))
    pop.popup()
    return pop


def clipboard_has_something() -> bool:
    formats = Gdk.Display.get_default().get_clipboard().get_formats()
    return bool(formats.get_mime_types() or formats.get_gtypes())


def _inner(widget: Gtk.Widget) -> Gtk.Widget:
    """The widget that owns the clipboard actions (an entry's are on the text inside it)."""
    return widget.get_delegate() if isinstance(widget, Gtk.Entry) else widget


def has_selection(widget: Gtk.Widget) -> bool:
    if isinstance(widget, Gtk.TextView):
        return widget.get_buffer().get_has_selection()
    return bool(widget.get_selection_bounds())


def cursor_to(widget: Gtk.Widget, parent: Gtk.Widget, x: float, y: float) -> None:
    """As other apps do on a right-click: the cursor goes where you clicked, unless text is selected."""
    found = parent.translate_coordinates(widget, x, y)
    if found is None:
        return
    if not has_selection(widget):
        if isinstance(widget, Gtk.TextView):
            bx, by = widget.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(found[0]), int(found[1]))
            _inside, it = widget.get_iter_at_location(bx, by)
            widget.get_buffer().place_cursor(it)
        else:
            from .spellui import _entry_index

            index = _entry_index(widget, found[0], found[1])
            widget.grab_focus_without_selecting()
            widget.set_position(len(widget.get_text()) if index is None else index)
            return
    widget.grab_focus() if isinstance(widget, Gtk.TextView) else widget.grab_focus_without_selecting()


def edit_entries(widget: Gtk.Widget, paste: Callable[[], None]) -> list:
    """Cut, Copy, Paste, Delete and Select all for a text box."""
    target, chosen = _inner(widget), has_selection(widget)

    def do(name: str) -> None:
        widget.grab_focus()
        target.activate_action(name, None)

    return [
        (_("Cut"), lambda: do("clipboard.cut"), {"accel": CUT, "enabled": chosen}),
        (_("Copy"), lambda: do("clipboard.copy"), {"accel": COPY, "enabled": chosen}),
        (_("Paste"), paste, {"accel": PASTE, "enabled": clipboard_has_something()}),
        (_("Delete"), lambda: do("selection.delete"), {"enabled": chosen}),
        None,
        (_("Select all"), lambda: do("selection.select-all"), {"accel": SELECT_ALL}),
    ]
