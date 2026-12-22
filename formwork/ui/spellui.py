"""Spell checking in the editor: loads the right dictionary, underlines mistakes on the page, offers corrections on
right-click, and shows the Review panel (fix one, fix all missing accents, ignore, add to dictionary)."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from ..spelling import SpellChecker, SpellingError, document as sdoc, store  # noqa: E402
from ..spelling.names import display_name  # noqa: E402
from .icons import icon  # noqa: E402
from .selectable import selectable
from ..i18n import _, ngettext

ERROR_TAG = "spell-error"
UNDERLINE_RGBA = Gdk.RGBA()
UNDERLINE_RGBA.parse("#d6372c")


class SpellingService:
    """The dictionary and checker for one open document."""

    def __init__(self, session) -> None:
        self.session = session
        self.dict_id: str | None = None
        self.checker: SpellChecker | None = None
        self.loading = False
        self.error: str | None = None
        self.on_ready: Callable[[], None] = lambda: None
        self._tick = 0

    def wanted(self) -> str | None:
        """The dictionary this document asks for: its own choice, else one for its language, else none."""
        choice = self.session.doc.meta.get("spelling")
        if choice == "off":
            return None
        if isinstance(choice, str) and choice in store.installed():
            return choice
        return store.default_for(self.session.doc.locale)

    def refresh(self) -> None:
        """Make the loaded checker match what the document wants. Loads in a thread (big dictionaries take a moment)."""
        want = self.wanted()
        if want == self.dict_id and (self.checker is not None or want is None):
            return
        self.dict_id, self.checker, self.error = want, None, None
        if want is None:
            self.on_ready()
            return
        self.loading = True
        self._tick += 1
        mine = self._tick

        def work() -> None:
            try:
                d = store.load(want)
                chk = SpellChecker(d, store.user_words(want))
                err = None
            except (SpellingError, OSError, ValueError) as e:
                chk, err = None, str(e)
            GLib.idle_add(lambda: (self._done(mine, chk, err), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _done(self, tick: int, chk: SpellChecker | None, err: str | None) -> None:
        if tick != self._tick:
            return
        self.loading, self.checker, self.error = False, chk, err
        self.on_ready()

    # words the person adds persist; "ignore" lasts for this session
    def add_word(self, word: str) -> None:
        if self.checker and self.dict_id:
            store.add_user_word(self.dict_id, word)
            self.checker.add_word(word)

    def ignore(self, word: str) -> None:
        if self.checker:
            self.checker.ignore(word)


# ---------------------------------------------------------------- squiggles on the page

def _entry_marks(entry: Gtk.Entry, checker: SpellChecker) -> None:
    text = entry.get_text()
    attrs = (entry.base_attrs.copy() if hasattr(entry, "base_attrs") else Pango.AttrList())
    if text and not text.startswith(("=", "#")):
        for issue in checker.issues(text):
            a, b = len(text[:issue.start].encode()), len(text[:issue.end].encode())
            for attr in (Pango.attr_underline_new(Pango.Underline.ERROR),
                         Pango.attr_underline_color_new(int(UNDERLINE_RGBA.red * 65535), int(UNDERLINE_RGBA.green * 65535),
                                                        int(UNDERLINE_RGBA.blue * 65535))):
                attr.start_index, attr.end_index = a, b
                attrs.insert(attr)
    entry.set_attributes(attrs)


def _textview_marks(tv: Gtk.TextView, checker: SpellChecker) -> None:
    buf = tv.get_buffer()
    tag = buf.get_tag_table().lookup(ERROR_TAG)
    if tag is None:
        tag = buf.create_tag(ERROR_TAG, underline=Pango.Underline.ERROR, underline_rgba=UNDERLINE_RGBA)
    buf.remove_tag(tag, buf.get_start_iter(), buf.get_end_iter())
    text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
    for issue in checker.issues(text):
        buf.apply_tag(tag, buf.get_iter_at_offset(issue.start), buf.get_iter_at_offset(issue.end))


def walk(widget: Gtk.Widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from walk(child)
        child = child.get_next_sibling()


def mark_all(root: Gtk.Widget, checker: SpellChecker | None) -> None:
    """Underline mistakes in every text field under `root` (or clear the underlines when there is no checker)."""
    for w in walk(root):
        if isinstance(w, Gtk.Entry) and w.has_css_class("pg-entry"):
            if checker is None:
                w.set_attributes(getattr(w, "base_attrs", None) or Pango.AttrList())
            else:
                _entry_marks(w, checker)
        elif isinstance(w, Gtk.TextView) and w.has_css_class("pg-text"):
            if checker is None:
                buf = w.get_buffer()
                tag = buf.get_tag_table().lookup(ERROR_TAG)
                if tag:
                    buf.remove_tag(tag, buf.get_start_iter(), buf.get_end_iter())
            else:
                _textview_marks(w, checker)


# ---------------------------------------------------------------- right-click suggestions

def word_at(text: str, index: int, checker: SpellChecker):
    for issue in checker.issues(text):
        if issue.start <= index <= issue.end:
            return issue
    return None


def _entry_index(entry: Gtk.Entry, x: float, y: float) -> int | None:
    inner = entry.get_first_child()
    while inner is not None and not isinstance(inner, Gtk.Text):
        inner = inner.get_next_sibling()
    if inner is None:
        return None
    moved = entry.translate_coordinates(inner, x, y)  # (x, y), or None when they aren't in the same tree
    if moved is None:
        return None
    px, py = moved
    # GtkText shows no layout: ask it where the cursor would be before each character instead
    found = 0
    for position in range(len(entry.get_text()) + 1):
        strong, _weak = inner.compute_cursor_extents(position)
        if strong.get_x() > px:
            break
        found = position
    return found


def _entries(word: str, service: SpellingService, replace: Callable[[str], None] | None,
             after: Callable[[], None]) -> list:
    """Menu entries for a misspelled word: its corrections, then ignore or learn it."""
    chk = service.checker
    found = chk.suggestions(word, 5) if chk else []
    out: list = [(s.text, "spellcheck", lambda t=s.text: replace(t)) for s in found] if replace is not None else []
    if not found:
        out.append((_("No suggestions"), lambda: None, {"enabled": False}))
    return [*out, None, (_("Ignore “{word}”").format(word=word), lambda: (service.ignore(word), after())),
            (_("Add to dictionary"), lambda: (service.add_word(word), after())), None]


def spelling_entries(slot: Gtk.Widget, service: SpellingService, x: float, y: float, after: Callable[[], None]) -> list:
    """Right-click at (x, y) in a block: the entries for the misspelled word there, or none."""
    chk = service.checker
    if chk is None:
        return []
    w = slot.pick(x, y, Gtk.PickFlags.DEFAULT)
    while w is not None and w is not slot and not isinstance(w, (Gtk.TextView, Gtk.Entry)):
        w = w.get_parent()
    if isinstance(w, Gtk.TextView) and w.has_css_class("pg-text"):
        moved = slot.translate_coordinates(w, x, y)
        if moved is None:
            return []
        bx, by = w.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(moved[0]), int(moved[1]))
        inside, it = w.get_iter_at_location(bx, by)
        buf = w.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        issue = word_at(text, it.get_offset(), chk) if inside else None
        if issue is None:
            return []

        def replace(new: str) -> None:
            buf.begin_user_action()
            buf.delete(buf.get_iter_at_offset(issue.start), buf.get_iter_at_offset(issue.end))
            buf.insert(buf.get_iter_at_offset(issue.start), new)
            buf.end_user_action()

        return _entries(issue.word, service, replace, after)
    if isinstance(w, Gtk.Entry) and w.has_css_class("pg-entry"):
        from .editor.table import CellEntry

        moved = slot.translate_coordinates(w, x, y)
        idx = _entry_index(w, moved[0], moved[1]) if moved else None
        issue = word_at(w.get_text(), idx, chk) if idx is not None else None
        if issue is None:
            return []

        def replace_entry(new: str) -> None:
            t = w.get_text()
            w.set_text(t[:issue.start] + new + t[issue.end:])

        return _entries(issue.word, service, None if isinstance(w, CellEntry) else replace_entry, after)
    return []


# ---------------------------------------------------------------- the Review panel

class SpellingPanel(Gtk.Box):
    """The side panel: one card per misspelled word, with its fixes. It opens at once; finding the words and
    working out suggestions happens in a worker thread and the cards arrive as they are ready."""

    def __init__(self, view, service: SpellingService, close: Callable[[], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.view, self.service, self.close = view, service, close
        self.active = False
        self.findings: list = []
        self._run = 0
        self.busy = False

        head = Gtk.Box(spacing=8, margin_start=12, margin_end=8, margin_top=8)
        title = selectable(Gtk.Label(label=_("Spelling"), xalign=0, hexpand=True))
        title.add_css_class("heading")
        head.append(title)
        x = Gtk.Button(tooltip_text=_("Close the spelling panel"), valign=Gtk.Align.CENTER)
        x.set_child(icon("close"))
        for c in ("flat", "circle", "small"):
            x.add_css_class(c)
        x.connect("clicked", lambda *_: close())
        head.append(x)
        self.append(head)
        self.top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=12, margin_end=12)
        self.append(self.top)
        self.cards = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=12, margin_end=12, margin_bottom=16)
        self.append(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.cards))

    # ------------------------------------------------------------ filling
    def set_active(self, active: bool) -> None:
        self.active = active
        if active:
            self.refresh()
        else:
            self._run += 1  # stop listening to a running check
            self.busy = False

    def _label(self, text: str, *classes: str) -> Gtk.Label:
        label = selectable(Gtk.Label(label=text, xalign=0, wrap=True))
        for c in classes:
            label.add_css_class(c)
        return label

    @staticmethod
    def _clear(box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child:
            box.remove(child)
            child = box.get_first_child()

    def refresh(self) -> None:
        if not self.active:
            return
        from .editor.widgets import dropdown

        self._run += 1
        self.busy = False
        self.findings = []
        self._clear(self.top)
        self._clear(self.cards)
        session, service = self.view.session, self.service

        have = store.installed()
        options = [("off", _("Off"))] + [(i, display_name(i)) for i in sorted(have, key=display_name)]
        current = service.dict_id or "off"
        if current not in dict(options):
            options.append((current, display_name(current)))

        def choose(value: str) -> None:
            session.doc.meta["spelling"] = value
            session.changed("spelling-language")
            service.refresh()
            self.refresh()

        row = Gtk.Box(spacing=8)
        row.append(self._label(_("Language"), "small", "dim"))
        dd = dropdown(options, current, lambda v: GLib.idle_add(lambda: (choose(v), False)[1]))
        dd.set_hexpand(True)
        row.append(dd)
        self.top.append(row)

        if service.loading:
            self.top.append(self._label(_("Loading the dictionary…"), "dim"))
            return
        if service.checker is None:
            if service.error:
                self.top.append(self._label(service.error, "error-text"))
            elif session.doc.meta.get("spelling") == "off":
                self.top.append(self._label(_("Spell checking is off for this document."), "dim"))
            else:
                self.top.append(self._label(_("There's no dictionary installed for this document's language yet."), "dim"))
                get = Gtk.Button(label=_("Get dictionaries…"), halign=Gtk.Align.START)
                get.add_css_class("filled")
                get.add_css_class("small")
                get.connect("clicked", lambda *_: self.get_root().activate_action("app.preferences", None))
                self.top.append(get)
            return
        self._check(service.checker)

    def _check(self, chk: SpellChecker) -> None:
        mine = self._run
        # read the texts here, on the main thread; only the dictionary work happens elsewhere
        texts = [(block, field, field.get()) for block in self.view.session.doc.blocks() for field in block.text_fields()]
        status = Gtk.Box(spacing=8)
        status.append(Gtk.Spinner(spinning=True))
        status.append(self._label(_("Checking…"), "dim"))
        self.top.append(status)
        self.busy = True

        def work() -> None:
            by_word: dict[str, list] = {}
            for block, field, text in texts:
                for issue in chk.issues(text):
                    by_word.setdefault(issue.word, []).append(sdoc.Finding(block, field, issue, []))
            for word, found in by_word.items():
                if mine != self._run:
                    return
                quick = chk.quick_suggestions(word)
                for f in found:
                    f.quick = quick
                more = quick or chk.suggestions(word, 4)
                GLib.idle_add(add, word, found, more)
            GLib.idle_add(done)

        def add(word: str, found: list, suggestions: list) -> bool:
            if mine == self._run:
                start = len(self.findings)
                self.findings += found
                self.cards.append(self._card(word, list(range(start, start + len(found))), suggestions))
            return []

        def done() -> bool:
            if mine != self._run:
                return []
            self.busy = False
            self.top.remove(status)
            n = len(self.findings)
            self.top.append(self._label(ngettext("{n} possible mistake", "{n} possible mistakes", n).format(n=n) if n else _("No spelling mistakes found."),
                                        "subheading"))
            accents = sum(1 for f in self.findings if f.top_accent)
            if accents:
                fix = Gtk.Button()
                inner = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
                inner.append(icon("spellcheck"))
                inner.append(Gtk.Label(label=ngettext("Fix {n} missing accent", "Fix {n} missing accents", accents).format(n=accents)))
                fix.set_child(inner)
                fix.add_css_class("filled")
                fix.set_tooltip_text(_("Changes every word that has an accented spelling, like “stiu” to “știu”"))
                fix.connect("clicked", lambda *_: self._apply(lambda: sdoc.fix_all_accents(self.findings)))
                self.top.append(fix)
            return []

        threading.Thread(target=work, daemon=True).start()

    def _card(self, word: str, which: list[int], suggestions: list) -> Gtk.Widget:
        first = self.findings[which[0]]
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("spell-card")
        head = Gtk.Box(spacing=6)
        name = self._label(word if len(which) == 1 else f"{word}  ×{len(which)}", "spell-word")
        name.set_hexpand(True)
        head.append(name)
        show = Gtk.Button(label=_("Show"), valign=Gtk.Align.CENTER, tooltip_text=_("Show it on the page"))
        show.add_css_class("text")
        show.add_css_class("small")
        show.connect("clicked", lambda *_: self.view.reveal(first.block))
        head.append(show)
        card.append(head)
        text, issue = first.field.get(), first.issue
        before, after = text[max(0, issue.start - 28):issue.start], text[issue.end:issue.end + 28]
        context = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        context.set_markup(f"…{GLib.markup_escape_text(before)}<b><u>{GLib.markup_escape_text(word)}</u></b>"
                           f"{GLib.markup_escape_text(after)}…")
        context.add_css_class("tiny")
        context.add_css_class("dim")
        card.append(selectable(context))
        chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, column_spacing=4, row_spacing=4)
        for s in suggestions[:4]:
            chip = Gtk.Button(label=s.text, tooltip_text=_("Replace with “{text}”").format(text=s.text))
            chip.add_css_class("tonal")
            chip.add_css_class("small")
            chip.connect("clicked", lambda *_, t=s.text: self._apply(lambda: sdoc.fix(self.findings, {k: t for k in which})))
            chips.append(chip)
        if not suggestions:
            chips.append(self._label(_("No suggestions"), "tiny", "dim"))
        card.append(chips)
        tail = Gtk.Box(spacing=4)
        for label, fn in ((_("Ignore"), self.service.ignore), (_("Add to dictionary"), self.service.add_word)):
            b = Gtk.Button(label=label)
            b.add_css_class("text")
            b.add_css_class("small")
            b.update_property([Gtk.AccessibleProperty.LABEL], [f"{label}: {word}"])
            b.connect("clicked", lambda *_, fn=fn: (fn(word), self.view.refresh_spelling(), self.refresh()))
            tail.append(b)
        card.append(tail)
        return card

    def _apply(self, fix) -> None:
        self.view.apply_spelling(fix)
        self.refresh()
