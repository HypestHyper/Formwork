"""Preferences dialog: accent colour and light/dark."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk  # noqa: E402

from ..settings import DEFAULT_SEED, SCHEMES, SIZES, Settings  # noqa: E402
from . import theme  # noqa: E402
from .files import folder_button, shown
from .icons import icon  # noqa: E402
from .selectable import selectable
from ..i18n import _

SCHEME_LABELS = {"system": (_("System"), "contrast"), "light": (_("Light"), "light_mode"), "dark": (_("Dark"), "dark_mode")}


def _group(buttons: list[Gtk.ToggleButton]) -> None:
    for b in buttons[1:]:
        b.set_group(buttons[0])


def build(settings: Settings, on_change: Callable[[], None], app=None) -> Adw.Dialog:
    dlg = Adw.Dialog(title=_("Preferences"), content_width=460)
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=8, margin_bottom=24, margin_start=24, margin_end=24)

    def heading(text: str) -> Gtk.Label:
        lbl = selectable(Gtk.Label(label=text, xalign=0))
        lbl.add_css_class("heading")
        return lbl

    page.append(heading(_("Interface language")))
    page.append(_interface_language(settings))

    page.append(heading(_("Appearance")))
    bar = Gtk.Box(spacing=4, homogeneous=True)
    bar.add_css_class("tabbar")
    buttons = []
    for key in SCHEMES:
        label, ic = SCHEME_LABELS[key]
        b = Gtk.ToggleButton()
        box = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        box.append(icon(ic))
        box.append(Gtk.Label(label=label))
        b.set_child(box)
        b.set_active(settings.scheme == key)
        b.connect("toggled", lambda btn, k=key: btn.get_active() and _set(settings, "scheme", k, on_change))
        bar.append(b)
        buttons.append(b)
    _group(buttons)
    page.append(bar)

    page.append(heading(_("Accent colour")))
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8, min_children_per_line=4,
                       column_spacing=8, row_spacing=8, homogeneous=True)
    swatches = []
    for hexcode, name in theme.ACCENTS:
        b = Gtk.ToggleButton(tooltip_text=name, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)  # a circle, not a pill
        b.add_css_class("swatch")
        b.add_css_class(f"swatch-{hexcode}")
        b.update_property([Gtk.AccessibleProperty.LABEL], [name])
        b.set_active(settings.seed != "palette" and theme.valid_seed(settings.seed) == hexcode)
        b.connect("toggled", lambda btn, h=hexcode: btn.get_active() and _set(settings, "seed", h, on_change))
        flow.append(b)
        swatches.append(b)
    own = Gtk.ToggleButton(halign=Gtk.Align.START, active=settings.seed == "palette",
                           tooltip_text=_("Use the chosen palette's own accent colour"))
    own.set_child(Gtk.Label(label=_("Palette's own")))
    own.add_css_class("filter")
    own.connect("toggled", lambda b: b.get_active() and _set(settings, "seed", "palette", on_change))
    own.set_sensitive(settings.palette in theme.PRESETS)
    swatches.append(own)
    _group(swatches)
    page.append(flow)
    page.append(own)

    page.append(heading(_("Palette")))
    palettes = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=2,
                           column_spacing=8, row_spacing=8)

    def pick(key: str) -> None:
        if key not in theme.PRESETS and settings.seed == "palette":
            settings.seed = DEFAULT_SEED  # there is no scheme left to take the accent from
        own.set_sensitive(key in theme.PRESETS)
        _set(settings, "palette", key, on_change)

    chips = []
    for key, name in [("generated", _("From accent"))] + [(k, v[0]) for k, v in theme.PRESETS.items()]:
        b = Gtk.ToggleButton(active=(settings.palette if settings.palette in theme.PRESETS else "generated") == key)
        b.set_child(Gtk.Label(label=name))
        b.add_css_class("filter")
        b.connect("toggled", lambda btn, k=key: btn.get_active() and pick(k))
        palettes.append(b)
        chips.append(b)
    _group(chips)
    page.append(palettes)

    page.append(heading(_("Size")))
    bar = Gtk.Box(spacing=4, homogeneous=True)
    bar.add_css_class("tabbar")
    sizes = []
    for key in SIZES:
        b = Gtk.ToggleButton(active=settings.size == key)
        b.set_child(Gtk.Label(label={"compact": _("Compact"), "default": _("Default"), "large": _("Large")}.get(key, key)))
        b.connect("toggled", lambda btn, k=key: btn.get_active() and _set(settings, "size", k, on_change))
        bar.append(b)
        sizes.append(b)
    _group(sizes)
    page.append(bar)

    motion = Gtk.Box(spacing=12)
    motion.append(selectable(Gtk.Label(label=_("Reduce motion"), xalign=0, hexpand=True)))
    switch = Gtk.Switch(active=settings.reduce_motion == "1", valign=Gtk.Align.CENTER)
    switch.update_property([Gtk.AccessibleProperty.LABEL], [_("Reduce motion")])
    switch.connect("notify::active", lambda w, _p: _set(settings, "reduce_motion", "1" if w.get_active() else "", on_change))
    motion.append(switch)
    page.append(motion)

    if app is not None:
        page.append(heading(_("Spelling dictionaries")))
        page.append(_dictionary_manager(app, dlg))
    if app is not None:
        page.append(heading(_("Where your files are")))
        place = selectable(Gtk.Label(label=_("Your documents, blocks, templates and scans are kept in\n{value}").format(value=shown(app.library.path)),
                                     xalign=0, wrap=True, wrap_mode=2))
        page.append(place)
        page.append(folder_button(app.library.path))

    page.append(heading(_("Scan languages")))
    hint = selectable(Gtk.Label(label=_("Used to read pictures and scans. Switch on the languages your papers are written in. "
                                      "Auto and Mixed choose among those."), xalign=0, wrap=True))
    hint.add_css_class("tiny")
    hint.add_css_class("dim")
    page.append(hint)
    if app is not None:
        page.append(reading_language(app))
        page.append(reading_quality(app))
        page.append(_language_list(app, settings))

    view = Adw.ToolbarView()
    view.add_top_bar(Adw.HeaderBar())
    view.set_content(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                        max_content_height=720, child=page))
    dlg.set_child(view)
    return dlg


def _interface_language(settings: Settings) -> Gtk.Widget:
    """Menus and messages in another language; the strings are read at start, so it applies after a restart."""
    from .. import i18n
    from .editor.widgets import dropdown

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    note = selectable(Gtk.Label(label=_("Restart Formwork to see the new language."), xalign=0, wrap=True, visible=False))
    note.add_css_class("tiny")
    note.add_css_class("dim")

    def choose(value: str) -> None:
        settings.ui_language = value
        settings.save()
        note.set_visible(True)

    options = [("", _("Same as the system"))] + list(i18n.LANGUAGES.items())
    dd = dropdown(options, settings.ui_language if settings.ui_language in i18n.LANGUAGES else "", choose)
    dd.update_property([Gtk.AccessibleProperty.LABEL], [_("Interface language")])
    dd.set_halign(Gtk.Align.START)
    box.append(dd)
    box.append(note)
    return box


def _set(settings: Settings, key: str, value: str, on_change: Callable[[], None]) -> None:
    setattr(settings, key, value)
    settings.save()
    on_change()


def reading_language(app) -> Gtk.Widget:
    """"Read in: Auto / Mixed / one language". The choice is remembered."""
    from ..ocr import OcrError, language, tessdata
    from .editor.widgets import dropdown

    try:
        have = set(app.ocr_backend.languages())
    except (OcrError, AttributeError):
        have = set(tessdata.user_languages())
    names = {code: lang.name for code, lang in tessdata.LANGUAGES.items()}
    options = [(language.AUTO, _("Auto (recommended)")), (language.MIXED, _("Mixed languages"))]
    options += sorted(((c, names.get(c, c)) for c in have - {"osd", "equ"}), key=lambda o: o[1])

    def choose(value: str) -> None:
        app.settings.ocr_mode = value
        app.settings.save()

    box = Gtk.Box(spacing=12)
    box.append(selectable(Gtk.Label(label=_("Scan language"), xalign=0, hexpand=True)))
    current = app.settings.ocr_mode if app.settings.ocr_mode in dict(options) else language.AUTO
    dd = dropdown(options, current, choose)
    dd.set_tooltip_text(_("Auto finds the language among those switched on. Mixed reads with all of them at once. "
                        "Or name the language yourself."))
    dd.update_property([Gtk.AccessibleProperty.LABEL], [_("Language to read in")])
    box.append(dd)
    return box


def reading_quality(app) -> Gtk.Widget:
    """"Accuracy: Standard / Best", with a download button for the large files that are still missing."""
    import threading

    from gi.repository import GLib

    from ..ocr import OcrError, tessdata
    from .editor.widgets import dropdown

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    row = Gtk.Box(spacing=12)
    row.append(selectable(Gtk.Label(label=_("Accuracy"), xalign=0, hexpand=True)))
    note = Gtk.Label(xalign=0, wrap=True)
    note.add_css_class("tiny")
    note.add_css_class("dim")
    get = Gtk.Button(halign=Gtk.Align.START, visible=False)
    get.add_css_class("tonal")
    get.add_css_class("small")

    def missing() -> list[str]:
        have = tessdata.user_languages(tessdata.BEST)
        return [c for c in _codes(app.settings) if c in tessdata.BEST_FILES and c not in have]

    def update() -> None:
        best = app.settings.ocr_quality == tessdata.BEST
        wanted = missing() if best else []
        get.set_visible(bool(wanted))
        get.set_sensitive(True)
        if wanted:
            size = sum(tessdata.BEST_FILES[c][0] for c in wanted) / 1e6
            get.set_label(_("Download the large files ({size:.0f} MB)").format(size=size))
            note.set_label(_("Until then these are read with the standard files: ") + ", ".join(
                tessdata.LANGUAGES[c].name for c in wanted) + ".")
        else:
            note.set_label(_("Best reads more words right, with larger files.") if not best else
                           _("Using the large files for your switched-on languages."))

    def choose(value: str) -> None:
        app.settings.ocr_quality = value
        app.settings.save()
        app.ocr_backend.best = value == tessdata.BEST
        update()

    def start(_button) -> None:
        wanted = missing()
        get.set_sensitive(False)

        def work() -> None:
            error = None
            for n, code in enumerate(wanted, 1):
                name = tessdata.LANGUAGES[code].name

                def progress(done: int, total: int, name=name, n=n) -> None:
                    GLib.idle_add(lambda: (get.set_label(f"{name} ({n}/{len(wanted)}): {min(100, done * 100 // total)}%"), False)[1])

                try:
                    tessdata.download(code, progress, quality=tessdata.BEST)
                except OcrError as e:
                    error = str(e)
                    break
            GLib.idle_add(lambda: (finished(error), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def finished(error: str | None) -> None:
        app.ocr_backend.refresh()
        update()
        window = app.props.active_window
        if window is not None and hasattr(window, "toast"):
            window.toast(error or _("The large language files are ready"))

    get.connect("clicked", start)
    options = [(tessdata.STANDARD, _("Standard")), (tessdata.BEST, _("Best (large files)"))]
    dd = dropdown(options, app.settings.ocr_quality, choose)
    dd.update_property([Gtk.AccessibleProperty.LABEL], [_("Reading accuracy")])
    row.append(dd)
    box.append(row)
    box.append(selectable(note))
    box.append(get)
    box.update = update  # type: ignore[attr-defined]
    update()
    return box


def _codes(settings: Settings) -> list[str]:
    return [c for c in settings.ocr_langs.split("+") if c]


def _language_list(app, settings: Settings) -> Gtk.Widget:
    """One row per downloadable language: a switch to use it when installed, a Download button when not."""
    import threading

    from gi.repository import GLib

    from ..ocr import OcrError
    from ..ocr import tessdata

    backend = app.ocr_backend
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)

    def installed() -> set[str]:
        try:
            return set(backend.languages())
        except (OcrError, AttributeError):
            return set(tessdata.user_languages())

    def toggle(code: str, on: bool, sw: Gtk.Switch) -> None:
        codes = _codes(settings)
        if on and code not in codes:
            codes.append(code)
        elif not on and code in codes:
            if len(codes) == 1:
                sw.set_active(True)  # at least one language has to stay on
                return
            codes.remove(code)
        settings.ocr_langs = "+".join(codes)
        settings.save()

    def fill() -> None:
        child = box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt
        have = installed()
        for lang in tessdata.LANGUAGES.values():
            box.append(row(lang, lang.code in have))
        # anything else installed on the system gets a switch too ("osd" is Tesseract's orientation data)
        for code in sorted(have - set(tessdata.LANGUAGES) - {"osd", "equ"}):
            name = {"afr": "Afrikaans"}.get(code, code)
            box.append(row(tessdata.Language(code, name, 0, ""), True))

    def row(lang, is_installed: bool) -> Gtk.Widget:
        r = Gtk.Box(spacing=10, margin_top=2, margin_bottom=2)
        name = selectable(Gtk.Label(label=f"{lang.name}", xalign=0, hexpand=True))
        code = selectable(Gtk.Label(label=lang.code))
        code.add_css_class("tiny")
        code.add_css_class("dim")
        r.append(name)
        r.append(code)
        if is_installed:
            sw = Gtk.Switch(valign=Gtk.Align.CENTER, active=lang.code in _codes(settings), tooltip_text=_("Use {name} when reading").format(name=lang.name))
            sw.update_property([Gtk.AccessibleProperty.LABEL], [_("Use {name}").format(name=lang.name)])
            sw.connect("state-set", lambda w, state, c=lang.code: (toggle(c, state, w), False)[1])
            r.append(sw)
            if lang.code in tessdata.user_languages():
                rm = Gtk.Button(tooltip_text=_("Remove the downloaded {name} data").format(name=lang.name))
                rm.set_child(icon("delete"))
                rm.add_css_class("flat")
                rm.add_css_class("circle")
                rm.add_css_class("small")
                rm.update_property([Gtk.AccessibleProperty.LABEL], [_("Remove {name}").format(name=lang.name)])
                rm.connect("clicked", lambda *_, c=lang.code: (tessdata.remove(c), backend.refresh(), fill()))
                r.append(rm)
            else:
                # installed with the system's packages: only the system can remove it
                where = Gtk.Label(label="system", tooltip_text=_("Installed by your system's package manager, "
                                                                "so it can only be removed there"))
                where.add_css_class("tiny")
                where.add_css_class("dim")
                r.append(selectable(where))
        else:
            cmd = tessdata.distro_command(lang.code)
            if cmd:
                cp = Gtk.Button(tooltip_text=_("Copy the install command for your system: {cmd}").format(cmd=cmd))
                cp.set_child(icon("content_copy"))
                cp.add_css_class("flat")
                cp.add_css_class("circle")
                cp.add_css_class("small")
                cp.update_property([Gtk.AccessibleProperty.LABEL], [_("Copy install command for {name}").format(name=lang.name)])
                cp.connect("clicked", lambda b, cmd=cmd: b.get_clipboard().set(cmd))
                r.append(cp)
            btn = Gtk.Button()
            inner = Gtk.Box(spacing=6)
            inner.append(icon("download"))
            label = Gtk.Label(label=_("Download · {value:.1f} MB").format(value=lang.size / 1e6))
            inner.append(label)
            btn.set_child(inner)
            btn.add_css_class("tonal")
            btn.add_css_class("small")

            def start(_b, lang=lang, btn=btn, label=label) -> None:
                btn.set_sensitive(False)

                def progress(done: int, total: int) -> None:
                    GLib.idle_add(lambda: (label.set_label(_("Downloading {value}%").format(value=min(100, done * 100 // total))), False)[1])

                def work() -> None:
                    err = None
                    try:
                        tessdata.download(lang.code, progress)
                    except OcrError as e:
                        err = str(e)
                    GLib.idle_add(lambda: (finished(lang, err), False)[1])

                threading.Thread(target=work, daemon=True).start()

            btn.connect("clicked", start)
            r.append(btn)
        return r

    def finished(lang, err: str | None) -> None:
        backend.refresh()
        # switched on straight away for a first or second language; beyond that more languages only make reading worse
        if err is None and lang.code not in _codes(settings) and len(_codes(settings)) < 2:
            settings.ocr_langs = "+".join([*_codes(settings), lang.code]) if _codes(settings) else lang.code
            settings.save()
        fill()
        win = app.props.active_window
        if win is not None and hasattr(win, "toast"):
            on = lang.code in _codes(settings)
            win.toast(err or (_("{name} is ready").format(name=lang.name) if on else _("{name} is installed. Switch it on to read with it.").format(name=lang.name)))

    fill()
    box.refill = fill  # type: ignore[attr-defined]  (tests)
    return box


def _dictionary_manager(app, dialog: Adw.Dialog) -> Gtk.Widget:
    """Every spelling dictionary: search, download, remove, and add your own Hunspell files."""
    import threading

    from gi.repository import Gio, GLib

    from ..spelling import SpellingError, store

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    hint = selectable(Gtk.Label(label=_("Pick the languages you write in. Dictionaries already on your system are used as they are. "
                           "Downloads come from the LibreOffice dictionaries and are checked before they are installed."),
                     xalign=0, wrap=True))
    hint.add_css_class("tiny")
    hint.add_css_class("dim")
    box.append(hint)
    search = Gtk.SearchEntry(placeholder_text=_("Search languages"))
    box.append(search)
    lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    lb.add_css_class("items")
    box.append(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                  min_content_height=220, max_content_height=300, child=lb))  # several rows, not a sliver
    search.connect("search-changed", lambda e: lb.invalidate_filter())
    lb.set_filter_func(lambda row: search.get_text().strip().casefold() in row.key)

    def toast(text: str) -> None:
        win = app.props.active_window
        if win is not None and hasattr(win, "toast"):
            win.toast(text)

    def changed() -> None:
        fill()
        win = app.props.active_window
        if win is not None and getattr(win, "view", None) is not None:
            win.view.refresh_spelling()

    def fill() -> None:
        while (child := lb.get_first_child()) is not None:
            lb.remove(child)
        for e in store.entries():
            lb.append(row(e))

    def row(e) -> Gtk.ListBoxRow:
        r = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4, margin_start=4, margin_end=4)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        name = selectable(Gtk.Label(label=e.name, xalign=0, ellipsize=3))
        sub_ = selectable(Gtk.Label(label=f"{e.id} · " + {"system": _("installed on this system"), "downloaded": "downloaded",
                                                "yours": _("added by you"), "available": f"{e.size / 1e6:.1f} MB"}[e.source], xalign=0))
        sub_.add_css_class("tiny")
        sub_.add_css_class("dim")
        text.append(name)
        text.append(sub_)
        r.append(text)
        if e.installed and e.source != "system":
            rm = Gtk.Button(tooltip_text=_("Remove {name}").format(name=e.name))
            rm.set_child(icon("delete"))
            rm.add_css_class("flat")
            rm.add_css_class("circle")
            rm.add_css_class("small")
            rm.update_property([Gtk.AccessibleProperty.LABEL], [_("Remove {name}").format(name=e.name)])
            rm.connect("clicked", lambda *_, i=e.id: (store.remove(i), changed()))
            r.append(rm)
        elif e.installed:
            ok = icon("check")
            ok.set_tooltip_text(_("Ready to use"))
            r.append(ok)
        else:
            btn = Gtk.Button()
            inner = Gtk.Box(spacing=6)
            inner.append(icon("download"))
            label = Gtk.Label(label=_("Download"))
            inner.append(label)
            btn.set_child(inner)
            btn.add_css_class("tonal")
            btn.add_css_class("small")

            def start(_b, e=e, btn=btn, label=label) -> None:
                btn.set_sensitive(False)

                def progress(done: int, total: int) -> None:
                    GLib.idle_add(lambda: (label.set_label(f"{min(100, done * 100 // total)}%"), False)[1])

                def work() -> None:
                    err = None
                    try:
                        store.download(e.id, progress)
                    except SpellingError as ex:
                        err = str(ex)
                    GLib.idle_add(lambda: (finished(e, err), False)[1])

                threading.Thread(target=work, daemon=True).start()

            btn.connect("clicked", start)
            r.append(btn)
        row_ = Gtk.ListBoxRow(activatable=False)
        row_.set_child(r)
        row_.key = f"{e.name} {e.id}".casefold()  # type: ignore[attr-defined]
        return row_

    def finished(e, err: str | None) -> None:
        changed()
        if err:
            toast(err)
        elif store.uses_compounds(e.id):
            toast(_("{name} is ready. It builds words by joining others, so a few correct words may be flagged.").format(name=e.name))
        else:
            toast(_("{name} is ready").format(name=e.name))

    add = Gtk.Button(halign=Gtk.Align.START)
    inner = Gtk.Box(spacing=8)
    inner.append(icon("upload_file"))
    inner.append(Gtk.Label(label=_("Add your own dictionary…")))
    add.set_child(inner)
    add.add_css_class("outlined")
    add.add_css_class("small")

    def choose(*_a) -> None:
        dlg = Gtk.FileDialog(title=_("Choose a Hunspell dictionary (.dic, with its .aff next to it)"))
        flt = Gtk.FileFilter(name=_("Hunspell dictionaries"))
        flt.add_pattern("*.dic")
        store_ = Gio.ListStore.new(Gtk.FileFilter)
        store_.append(flt)
        dlg.set_filters(store_)

        def done(d, res) -> None:
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            try:
                path = f.get_path()
                if path is None:
                    toast(_("Copy the dictionary to this computer first."))
                    return
                ident = store.import_files(path)
            except SpellingError as ex:
                toast(str(ex))
                return
            toast(_("Added {ident}").format(ident=ident))
            changed()

        dlg.open(app.props.active_window, None, done)

    add.connect("clicked", choose)
    box.append(add)
    fill()
    box.refill = fill  # type: ignore[attr-defined]
    return box
