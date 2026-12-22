"""The formatting row of the tool bar: style, font, size, bold/italic/underline, colour, alignment.

It stays in place all the time and greys out what the selected thing can't do.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .icons import icon
from .ribbon import icon_button
from .page.formatting import STYLES, Target
from ..i18n import _

SIZES = (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72)
SWATCHES = (("", _("Black")), ("#555555", _("Dark grey")), ("#8a8a8a", _("Grey")), ("#c00000", _("Red")), ("#d96a00", _("Orange")),
            ("#1e7a34", _("Green")), ("#0b61a4", _("Blue")), ("#1f3a93", _("Navy")), ("#6a1b9a", _("Purple")))
GENERIC = (("", _("Default font")), ("sans", _("Sans serif")), ("serif", _("Serif")), ("mono", _("Monospace")))


LINE_SPACINGS = (1.0, 1.15, 1.5, 2.0, 2.5, 3.0)
PARAGRAPH_SPACE = 4.2  # mm: Word's 12 pt


class FormatBar:
    """Word's Font, Paragraph and Styles groups on the Home tab."""

    def __init__(self, ribbon) -> None:
        self.target: Target | None = None
        self._syncing = False
        self.on_unsupported = lambda message: None  # set by the editor (a toast)
        self.controls: dict[str, Gtk.Widget] = {}

        font = ribbon.add_group("font", _("Font"), tab="home")
        context = Gtk.Label().create_pango_context()
        installed = sorted({f.get_name() for f in context.list_families()}, key=str.casefold)
        installed = [n for n in installed if n.lower() not in ("sans", "serif", "monospace", "sans-serif", "system-ui")]
        self.fonts = [k for k, _label in GENERIC] + installed
        self.font = self._dropdown(font, "font", [n for _key, n in GENERIC] + installed, self.fonts, _("Font"), 150, search=True)
        self.sizes = [0.0] + [float(s) for s in SIZES]
        self.size = self._dropdown(font, "size_pt", [_("Auto")] + [str(s) for s in SIZES], self.sizes, _("Text size (points)"), 58)
        grow = icon_button("text_increase", _("Bigger text (Ctrl+])"), lambda: self.step_size(1))
        shrink = icon_button("text_decrease", _("Smaller text (Ctrl+[)"), lambda: self.step_size(-1))
        font.add(grow, line=0)
        font.add(shrink, line=0)
        self.controls["grow"], self.controls["shrink"] = grow, shrink
        for key, ic, tip in (("bold", "format_bold", _("Bold (Ctrl+B)")), ("italic", "format_italic", _("Italic (Ctrl+I)")),
                             ("underline", "format_underlined", _("Underline (Ctrl+U)"))):
            b = icon_button(ic, tip, toggle=True)
            b.connect("toggled", lambda w, key=key: self._set(key, w.get_active()))
            font.add(b, line=1)
            self.controls[key] = b
        font.add(self._color_button(), line=1)
        clear = icon_button("format_clear", _("Clear formatting"), self.clear)
        font.add(clear, line=1)
        self.controls["clear"] = clear

        para = ribbon.add_group("align", _("Paragraph"), tab="home")
        for value, ic, tip in (("bullet", "format_list_bulleted", _("Bullets")),
                               ("number", "format_list_numbered", _("Numbering"))):
            b = icon_button(ic, tip, lambda v=value: self._set("list", v))
            para.add(b, line=0)
            self.controls[f"list-{value}"] = b
        for step, ic, tip in ((-1, "format_indent_decrease", _("Decrease indent: back one list level (Shift+Tab)")),
                              (1, "format_indent_increase", _("Increase indent: a sub-bullet (Tab in a list)"))):
            b = icon_button(ic, tip, lambda s=step: self._set("indent", s))
            para.add(b, line=0)
            self.controls[f"indent{step}"] = b
        self.aligns: dict[str, Gtk.ToggleButton] = {}
        first = None
        for value, ic, tip in (("left", "format_align_left", _("Align left (Ctrl+L)")), ("center", "format_align_center", _("Centre (Ctrl+E)")),
                               ("right", "format_align_right", _("Align right (Ctrl+R)")), ("justify", "format_align_justify", _("Justify (Ctrl+J)"))):
            b = icon_button(ic, tip, toggle=True)
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", lambda w, v=value: w.get_active() and self._set("align", v))
            para.add(b, line=1)
            self.aligns[value] = b
        para.add(self._spacing_button(), line=1)

        styles = ribbon.add_group("style", _("Styles"), tab="home")
        self.style_buttons: dict[str, Gtk.ToggleButton] = {}
        sizes = {"text": 11, "h1": 17, "h2": 14, "h3": 12}
        for key, name in STYLES:
            b = Gtk.ToggleButton(focus_on_click=False, tooltip_text=name, valign=Gtk.Align.FILL)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
            sample = Gtk.Label(label=_("AaBbCc"), xalign=0)
            sample.set_markup('<span size="{value}pt" weight="{value2}">AaBbCc</span>'.format(value=sizes[key], value2="bold" if key != "text" else "normal"))
            col.append(sample)
            lab = Gtk.Label(label=name, xalign=0)
            lab.add_css_class("tiny")
            col.append(lab)
            b.set_child(col)
            b.add_css_class("rb-style")
            b.add_css_class("rb-large")
            b.update_property([Gtk.AccessibleProperty.LABEL], [name])
            if self.style_buttons:
                b.set_group(next(iter(self.style_buttons.values())))
            b.connect("toggled", lambda w, k=key: w.get_active() and self._set("style", k))
            styles.add(b)
            self.style_buttons[key] = b
        self.show(None)

    def step_size(self, step: int) -> None:
        """Word's Grow/Shrink Font: the next size in the list."""
        if self.target is None or "size_pt" not in self.target.supports:
            self._set("size_pt", 0.0)  # (says why nothing happens)
            return
        now = float(self.target.value("size_pt") or 0.0) or 11.0
        bigger = [s for s in SIZES if s > now]
        smaller = [s for s in SIZES if s < now]
        nxt = (bigger[0] if bigger else SIZES[-1]) if step > 0 else (smaller[-1] if smaller else SIZES[0])
        self._set("size_pt", float(nxt))
        self.show(self.target)

    def clear(self) -> None:
        if self.target is None:
            self._set("color", "")
            return
        for key, value in (("bold", False), ("italic", False), ("underline", False), ("color", ""), ("font", ""), ("size_pt", 0.0)):
            self._set(key, value)
        self.show(self.target)

    def _dropdown(self, group, key: str, names: list[str], values: list, tip: str, width: int, search: bool = False) -> Gtk.DropDown:
        dd = Gtk.DropDown.new_from_strings(names)
        if search:
            dd.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
            dd.set_enable_search(True)
        dd.set_tooltip_text(tip)
        dd.set_focus_on_click(False)
        dd.add_css_class("rb-drop")
        dd.set_size_request(width, -1)
        dd.update_property([Gtk.AccessibleProperty.LABEL], [tip])
        # long font names must not widen the bar
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, item: item.set_child(Gtk.Label(xalign=0, ellipsize=3, width_chars=4, max_width_chars=1,
                                                                           hexpand=True)))
        factory.connect("bind", lambda _f, item: item.get_child().set_label(item.get_item().get_string()))
        dd.set_factory(factory)
        wide = Gtk.SignalListItemFactory()
        wide.connect("setup", lambda _f, item: item.set_child(Gtk.Label(xalign=0)))
        wide.connect("bind", lambda _f, item: item.get_child().set_label(item.get_item().get_string()))
        dd.set_list_factory(wide)
        dd.connect("notify::selected", lambda w, _p: w.get_selected() < len(values) and self._set(key, values[w.get_selected()]))
        group.add(dd, line=0)
        self.controls[key] = dd
        return dd

    def _spacing_button(self) -> Gtk.MenuButton:
        """Word's Line and paragraph spacing menu."""
        mb = Gtk.MenuButton(tooltip_text=_("Line and paragraph spacing"), focus_on_click=False)
        inner = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        inner.append(icon("format_line_spacing"))
        mb.set_child(inner)
        mb.add_css_class("rb-big")
        mb.add_css_class("rb-icon")
        mb.update_property([Gtk.AccessibleProperty.LABEL], [_("Line and paragraph spacing")])
        pop = Gtk.Popover()

        def rows(_p) -> None:
            supports = self.target.supports if self.target else frozenset()
            now = lambda key, default: self.target.value(key) if key in supports else default  # noqa: E731
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)

            def row(label: str, key: str, value, ticked: bool = False) -> None:
                inner = Gtk.Box(spacing=8)
                tick = icon("check")
                tick.set_opacity(1 if ticked else 0)
                inner.append(tick)
                inner.append(Gtk.Label(label=label, xalign=0, hexpand=True))
                b = Gtk.Button(child=inner, focus_on_click=False)
                b.add_css_class("menu-row")
                b.connect("clicked", lambda *_: (pop.popdown(), self._set(key, value)))
                box.append(b)

            current = now("line_spacing", 1.0)
            for value in LINE_SPACINGS:
                row(f"{value:.1f}" if round(value * 10) == value * 10 else f"{value:.2f}", "line_spacing", value,
                    abs(current - value) < 0.01)
            box.append(Gtk.Separator(margin_top=2, margin_bottom=2))
            before, after = now("space_before_mm", 0.0), now("space_after_mm", 0.0)
            row(_("Remove space before paragraph") if before else _("Add space before paragraph"), "space_before_mm",
                0.0 if before else PARAGRAPH_SPACE)
            row(_("Remove space after paragraph") if after else _("Add space after paragraph"), "space_after_mm",
                0.0 if after else PARAGRAPH_SPACE)
            pop.set_child(box)

        pop.connect("show", rows)
        mb.set_popover(pop)
        self.controls["line_spacing"] = mb
        return mb

    def _color_button(self) -> Gtk.MenuButton:
        mb = Gtk.MenuButton(tooltip_text=_("Text colour"), focus_on_click=False)
        inner = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        inner.append(icon("format_color_text"))
        mb.set_child(inner)
        mb.add_css_class("rb-big")
        mb.add_css_class("rb-icon")
        mb.update_property([Gtk.AccessibleProperty.LABEL], [_("Text colour")])
        pop = Gtk.Popover()
        grid = Gtk.Grid(column_spacing=4, row_spacing=4, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        for i, (value, name) in enumerate(SWATCHES):
            b = Gtk.Button(tooltip_text=name, focus_on_click=False)
            b.add_css_class("ink")
            b.add_css_class(f"ink-{(value or '#000000')[1:]}")
            b.update_property([Gtk.AccessibleProperty.LABEL], [name])
            b.connect("clicked", lambda *_, v=value: (pop.popdown(), self._set("color", v)))
            grid.attach(b, i % 5, i // 5, 1, 1)
        if hasattr(Gtk, "ColorDialog"):
            more = Gtk.Button(label=_("Other colour…"))
            more.add_css_class("menu-row")
            more.connect("clicked", lambda *_: (pop.popdown(), self._pick_color(mb)))
            grid.attach(more, 0, 2, 5, 1)
        pop.set_child(grid)
        mb.set_popover(pop)
        self.controls["color"] = mb
        return mb

    def _pick_color(self, anchor: Gtk.Widget) -> None:
        def done(dialog, result) -> None:
            try:
                rgba = dialog.choose_rgba_finish(result)
            except GLib.Error:
                return
            self._set("color", "#%02x%02x%02x" % tuple(round(c * 255) for c in (rgba.red, rgba.green, rgba.blue)))

        Gtk.ColorDialog(title=_("Text colour"), with_alpha=False).choose_rgba(anchor.get_root(), Gdk.RGBA(), None, done)

    # ------------------------------------------------------------ state
    def show(self, target: Target | None) -> None:
        """Mirror what `target` has set; grey out what it can't do."""
        self.target = target
        self._syncing = True
        supports = target.supports if target else frozenset()
        # Nothing greys out (Word never does): a tool the selection can't take explains itself when used.
        get = lambda key, default: target.value(key) if key in supports else default  # noqa: E731
        style = get("style", "")
        for k, b in self.style_buttons.items():
            b.set_active(k == style)
        font = get("font", "")
        self.font.set_selected(self.fonts.index(font) if font in self.fonts else 0)
        size = float(get("size_pt", 0.0) or 0.0)
        self.size.set_selected(self.sizes.index(size) if size in self.sizes else Gtk.INVALID_LIST_POSITION)
        for key in ("bold", "italic", "underline"):
            self.controls[key].set_active(bool(get(key, False)))
        align = get("align", "left")
        (self.aligns.get(align) or self.aligns["left"]).set_active(True)
        self._syncing = False

    def _set(self, key: str, value) -> None:
        if self._syncing:
            return
        if self.target is None or key not in self.target.supports:
            self.on_unsupported(_("Click in a paragraph or heading first") if self.target is None
                                else _("This can't be changed here"))
            GLib.idle_add(lambda: self.show(self.target) and False)  # undo the toggle the click made
            return
        self.target.apply(key, value)

    def toggle(self, key: str) -> bool:
        """Keyboard shortcut."""
        if self.target is None or key not in self.target.supports:
            return False
        self.controls[key].set_active(not self.controls[key].get_active())
        return True
