"""Save an edited PDF: pages in their new order and rotation, marks drawn on top, form values, extras.

The marks are drawn with cairo into a one-page PDF that is laid over the original page (pypdf), so the
original text stays text. A page with a redaction is different: it is replaced by a picture of itself with
the black boxes burnt in, so nothing under them can be copied out. Notes become real PDF comments.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Callable

import cairo

from ..core.pdfedits import PdfEdits
from .pdfmarks import draw_extras, draw_field_values, draw_mark, rotate_to_view

REDACT_DPI = 200


@dataclass
class SaveOptions:
    password: str = ""
    compress: bool = False
    pages: list[int] | None = None  # only these (extracting); None = all
    title: str = ""


def normalize(data: bytes) -> tuple[bytes, list[tuple[float, float]]]:
    """A PDF as the editor keeps it: page rotations moved into the content, so every page is upright as
    stored. Returns the bytes to keep and each page's (width, height) in points."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            ok = reader.decrypt("")
        except Exception as e:  # noqa: BLE001 - unsupported encryption raises its own errors
            raise ValueError(f"This PDF is locked: {e}") from e
        if not ok:
            raise ValueError("This PDF is protected by a password")
    sizes = []
    if not any(p.rotation for p in reader.pages) and not reader.is_encrypted:
        for p in reader.pages:
            box = p.cropbox
            sizes.append((float(box.width), float(box.height)))
        return data, sizes
    writer = PdfWriter(clone_from=reader)
    for p in writer.pages:
        if p.rotation:
            p.transfer_rotation_to_content()
        sizes.append((float(p.cropbox.width), float(p.cropbox.height)))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), sizes


def _overlay(edits: PdfEdits, i: int, picture, with_marks: bool = True) -> bytes | None:
    """The marks and extras of page i as a one-page PDF of the stored page's size, or None if empty."""
    p = edits.pages[i]
    marks = [m for m in p["marks"] if m["kind"] not in ("note", "redact", "field")] if with_marks else []
    extras = edits.watermark.get("text") or edits.numbers.get("on")
    if not marks and not extras:
        return None
    buf = io.BytesIO()
    surface = cairo.PDFSurface(buf, p["w"], p["h"])
    cr = cairo.Context(surface)
    for m in marks:
        draw_mark(cr, m, picture, screen=False)
    if extras:  # numbers and watermark sit on the page as shown, so undo the rotation for them
        vw, vh = edits.size(i)
        cr.save()
        # stored -> view is rotate_to_view; here we need view -> stored: the opposite turn
        back = (360 - p["rotate"]) % 360
        rotate_to_view(cr, back, vw, vh)
        draw_extras(cr, edits, i, vw, vh)
        cr.restore()
    surface.finish()
    return buf.getvalue()


def _redacted_page(source: bytes | None, n: int, p: dict, picture, values: dict | None = None) -> bytes:
    """Page n as a picture with the marks (redactions included) burnt in: nothing under them survives."""
    import gi

    gi.require_version("Poppler", "0.18")
    from gi.repository import GLib, Poppler

    scale = REDACT_DPI / 72
    img = cairo.ImageSurface(cairo.FORMAT_RGB24, max(1, round(p["w"] * scale)), max(1, round(p["h"] * scale)))
    cr = cairo.Context(img)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.scale(scale, scale)
    if source is not None:
        doc = Poppler.Document.new_from_bytes(GLib.Bytes.new(source), None)
        doc.get_page(n).render_for_printing(cr)
        # the page's form fields can't stay fields on a picture: their values are burnt in with it
        spots = [(f, k, rect) for f in form_fields(source) for k, (pn, rect) in enumerate(f["spots"]) if pn == n]
        draw_field_values(cr, spots, values or {})
    for m in p["marks"]:
        if m["kind"] == "redact":
            draw_mark(cr, m, picture, screen=False)
    buf = io.BytesIO()
    surface = cairo.PDFSurface(buf, p["w"], p["h"])
    out = cairo.Context(surface)
    out.scale(1 / scale, 1 / scale)
    out.set_source_surface(img, 0, 0)
    out.paint()
    surface.finish()
    return buf.getvalue()


def build_pdf(edits: PdfEdits, load: Callable[[str], bytes], picture=None, options: SaveOptions | None = None) -> bytes:
    """`load(asset_id)` returns a source PDF's bytes; `picture(mark)` a GdkPixbuf for picture marks."""
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.annotations import Text
    from pypdf.generic import NameObject

    options = options or SaveOptions()
    raw: dict[str, bytes] = {}
    readers: dict[str, PdfReader] = {}

    def reader(src: str) -> PdfReader:
        if src not in readers:
            raw[src] = load(src)
            readers[src] = PdfReader(io.BytesIO(raw[src]))
        return readers[src]

    writer = PdfWriter()
    wanted = range(len(edits.pages)) if options.pages is None else [i for i in options.pages if 0 <= i < len(edits.pages)]
    forms = []
    new_fields: list = []
    outline: list[tuple[int, str]] = []
    for i in wanted:
        p = edits.pages[i]
        has_redaction = any(m["kind"] == "redact" for m in p["marks"])
        if has_redaction:
            src = reader(p["src"]) if p["src"] else None
            flat = PdfReader(io.BytesIO(_redacted_page(raw.get(p["src"]) if src else None, p["n"], p, picture, edits.fields)))
            writer.add_page(flat.pages[0])
        elif p["src"]:
            r = reader(p["src"])
            writer.add_page(r.pages[p["n"]])
            if "/AcroForm" in r.trailer["/Root"]:
                forms.append(r)
        else:
            writer.add_blank_page(p["w"], p["h"])
        page = writer.pages[-1]
        box = page.cropbox
        over = _overlay(edits, i, picture)
        if over is not None:
            from pypdf import PdfReader as _R

            page.merge_transformed_page(_R(io.BytesIO(over)).pages[0],
                                        Transformation().translate(float(box.left), float(box.bottom)))
        for m in p["marks"]:
            if m["kind"] == "note":
                left, top = float(box.left) + m.get("x", 0), float(box.top) - m.get("y", 0)
                writer.add_annotation(len(writer.pages) - 1, Text(rect=(left, top - 18, left + 18, top),
                                                                    text=m.get("text", ""), open=False))
        new_fields += [(len(writer.pages) - 1, m, float(box.left), float(box.top)) for m in p["marks"] if m["kind"] == "field"]
        if p.get("crop"):  # keep only this part of the page (after the marks went on at the page's own corner)
            x, y, w, h = p["crop"]
            left, top = float(box.left) + x, float(box.top) - y
            for b in (page.mediabox, page.cropbox):
                b.lower_left, b.upper_right = (left, top - h), (left + w, top)
        for title in p.get("bookmarks", []):
            outline.append((len(writer.pages) - 1, title))
        if p["rotate"]:
            page.rotate(p["rotate"])

    if forms:
        writer.reattach_fields()
        src_form = forms[0].trailer["/Root"]["/AcroForm"]
        form = writer._root_object["/AcroForm"]
        for key in ("/DR", "/DA"):
            if key in src_form and key not in form:
                form[NameObject(key)] = src_form[key].clone(writer)
        values = {k: v for k, v in edits.fields.items()}
        if values:
            for page in writer.pages:
                try:
                    writer.update_page_form_field_values(page, values, auto_regenerate=False, flatten=edits.flatten)
                except Exception:  # noqa: BLE001 - a page without fields, or a field pypdf can't draw
                    continue
            writer.set_need_appearances_writer(True)
        if edits.flatten:
            writer.remove_annotations(subtypes="/Widget")
            del writer._root_object["/AcroForm"]
    if new_fields:
        _add_fields(writer, new_fields, edits.fields, edits.flatten)
    for index, title in outline:
        writer.add_outline_item(title=title, page_number=index)
    if options.title:
        writer.add_metadata({"/Title": options.title})
    if options.compress:
        for page in writer.pages:
            page.compress_content_streams()
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    if options.password:
        writer.encrypt(user_password=options.password, algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _add_fields(writer, found: list, values: dict[str, str], flatten: bool) -> None:
    """New fill-in fields (marks of kind "field") as real PDF form fields; flattened, they are just their value."""
    from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject,
                               TextStringObject)

    root = writer._root_object
    if flatten:
        for index, m, left, top in found:  # a value typed in is printed; an empty field leaves nothing
            value = values.get(m["text"], "")
            if m["ftype"] == "check" and value and value not in ("Off", "/Off", "0", "false"):
                _stamp_text(writer, index, "✓", left + m["x"] + 1, top - m["y"] - m["h"] / 2 - 3.5)
            elif value and m["ftype"] != "check":
                _stamp_text(writer, index, value, left + m["x"] + 2, top - m["y"] - m["h"] / 2 - 3.5)
        return
    if "/AcroForm" not in root:
        root[NameObject("/AcroForm")] = writer._add_object(DictionaryObject({NameObject("/Fields"): ArrayObject()}))
    form = root["/AcroForm"].get_object() if hasattr(root["/AcroForm"], "get_object") else root["/AcroForm"]
    if "/Fields" not in form:
        form[NameObject("/Fields")] = ArrayObject()
    helv = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    zadb = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/ZapfDingbats")})
    if "/DR" not in form:
        form[NameObject("/DR")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
            NameObject("/Helv"): writer._add_object(helv), NameObject("/ZaDb"): writer._add_object(zadb)})})
    form[NameObject("/DA")] = TextStringObject("/Helv 0 Tf 0 g")
    form[NameObject("/NeedAppearances")] = BooleanObject(True)  # viewers draw the text fields themselves

    def stream(content: bytes, w: float, h: float, fonts: bool = False):
        st = StreamObject()
        st[NameObject("/Type")] = NameObject("/XObject")
        st[NameObject("/Subtype")] = NameObject("/Form")
        st[NameObject("/BBox")] = ArrayObject([FloatObject(0), FloatObject(0), FloatObject(w), FloatObject(h)])
        if fonts:
            st[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
                NameObject("/ZaDb"): writer._add_object(zadb)})})
        st._data = content
        return writer._add_object(st)

    for index, m, left, top in found:
        x0, y1 = left + m["x"], top - m["y"]
        w, h = max(8.0, m["w"]), max(8.0, m["h"])
        rect = ArrayObject([FloatObject(x0), FloatObject(y1 - h), FloatObject(x0 + w), FloatObject(y1)])
        page = writer.pages[index]
        widget = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/T"): TextStringObject(m["text"]), NameObject("/Rect"): rect, NameObject("/F"): NumberObject(4),
            NameObject("/P"): page.indirect_reference,
            NameObject("/MK"): DictionaryObject({NameObject("/BC"): ArrayObject([FloatObject(0.6)] * 3)}),
        })
        value = values.get(m["text"], "")
        if m["ftype"] == "check":
            on = bool(value) and value not in ("Off", "/Off", "0", "false")
            widget[NameObject("/FT")] = NameObject("/Btn")
            widget[NameObject("/V")] = NameObject("/Yes" if on else "/Off")
            widget[NameObject("/AS")] = NameObject("/Yes" if on else "/Off")
            widget[NameObject("/DA")] = TextStringObject("/ZaDb 0 Tf 0 g")
            widget[NameObject("/MK")][NameObject("/CA")] = TextStringObject("4")  # the tick in ZapfDingbats
            size = min(w, h) * 0.8
            tick = f"0 g BT /ZaDb {size:.1f} Tf {(w - size * 0.85) / 2:.2f} {(h - size * 0.7) / 2:.2f} Td (4) Tj ET".encode()
            frame = f"0.6 G 0.5 w 0.25 0.25 {w - 0.5:.2f} {h - 0.5:.2f} re S".encode()
            widget[NameObject("/AP")] = DictionaryObject({NameObject("/N"): DictionaryObject({
                NameObject("/Yes"): stream(frame + b" " + tick, w, h, fonts=True), NameObject("/Off"): stream(frame, w, h)})})
        else:
            widget[NameObject("/FT")] = NameObject("/Tx")
            widget[NameObject("/DA")] = TextStringObject("/Helv 0 Tf 0 g" if m["ftype"] == "multiline" else "/Helv 10 Tf 0 g")
            if m["ftype"] == "multiline":
                widget[NameObject("/Ff")] = NumberObject(1 << 12)
            if value:
                widget[NameObject("/V")] = TextStringObject(value)
        ref = writer._add_object(widget)
        if "/Annots" not in page:
            page[NameObject("/Annots")] = ArrayObject()
        page["/Annots"].append(ref)
        form["/Fields"].append(ref)


def _stamp_text(writer, index: int, text: str, x: float, y: float) -> None:
    """Plain text drawn on page `index` (a flattened new field's value)."""
    buf = io.BytesIO()
    page = writer.pages[index]
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    surface = cairo.PDFSurface(buf, w, h)
    cr = cairo.Context(surface)
    from gi.repository import PangoCairo

    from .pdfmarks import text_layout
    cr.set_source_rgb(0, 0, 0)
    layout = text_layout(cr, text, 10, None)
    cr.move_to(x - float(page.mediabox.left), h - (y - float(page.mediabox.bottom)) - layout.get_baseline() / 1024)
    PangoCairo.show_layout(cr, layout)
    surface.finish()
    from pypdf import PdfReader, Transformation
    page.merge_transformed_page(PdfReader(io.BytesIO(buf.getvalue())).pages[0],
                                Transformation().translate(float(page.mediabox.left), float(page.mediabox.bottom)))


def outline_of(data: bytes, limit: int = 500) -> list[tuple[int, str]]:
    """A PDF's own bookmarks as (page index, title), nested ones flattened in order; [] when unreadable."""
    from pypdf import PdfReader

    try:
        r = PdfReader(io.BytesIO(data))
        out: list[tuple[int, str]] = []

        def walk(items) -> None:
            for item in items:
                if len(out) >= limit:
                    return
                if isinstance(item, list):
                    walk(item)
                    continue
                n = r.get_destination_page_number(item)
                if n is not None and n >= 0 and str(item.title or "").strip():
                    out.append((n, str(item.title).strip()))

        walk(r.outline)
        return out
    except Exception:  # noqa: BLE001 - a damaged outline just means no bookmarks
        return []


def form_fields(data: bytes) -> list[dict]:
    """The fill-in fields of a PDF: name, kind (text, check, choice, radio), current value, choices, and
    where each one sits: [(page index, (x, y, w, h) in points from the top-left)]."""
    from pypdf import PdfReader

    r = PdfReader(io.BytesIO(data))
    found: dict[str, dict] = {}
    for n, page in enumerate(r.pages):
        box = page.cropbox
        for ref in page.get("/Annots") or []:
            a = ref.get_object()
            if a.get("/Subtype") != "/Widget":
                continue
            node, names = a, []
            while node is not None:
                if "/T" in node:
                    names.append(str(node["/T"]))
                node = node.get("/Parent").get_object() if "/Parent" in node else None
            if not names:
                continue
            name = ".".join(reversed(names))
            ft = a.get("/FT") or (a["/Parent"].get_object().get("/FT") if "/Parent" in a else None)
            flags = int(a.get("/Ff") or (a["/Parent"].get_object().get("/Ff", 0) if "/Parent" in a else 0))
            kind = {"/Tx": "text", "/Ch": "choice"}.get(ft, "text")
            on = ""
            if ft == "/Btn":
                if flags & (1 << 16):
                    continue  # a push button: nothing to fill
                kind = "radio" if flags & (1 << 15) else "check"
                states = [k for k in (a.get("/AP", {}).get("/N", {}) or {}) if k != "/Off"]
                on = str(states[0]) if states else "/Yes"
            x0, y0, x1, y1 = (float(v) for v in a.get("/Rect", [0, 0, 0, 0]))
            rect = (min(x0, x1) - float(box.left), float(box.top) - max(y0, y1), abs(x1 - x0), abs(y1 - y0))
            f = found.setdefault(name, {"name": name, "kind": kind, "value": "", "choices": [], "spots": [], "on": [], "label": ""})
            tip = a.get("/TU") or (a["/Parent"].get_object().get("/TU") if "/Parent" in a else None)
            if tip and not f["label"]:
                f["label"] = str(tip)  # the field's own description, when it has one: friendlier than its name
            holder = a if "/V" in a else (a["/Parent"].get_object() if "/Parent" in a else a)
            f["value"] = str(holder.get("/V", "") or "")
            if kind == "choice":
                f["choices"] = [str(o[1] if isinstance(o, list) else o) for o in (holder.get("/Opt") or [])]
            if on:
                f["on"].append(on)
            f["spots"].append((n, rect))
    return list(found.values())
