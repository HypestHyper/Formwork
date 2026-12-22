"""The extension points: adding a type, format or style touches a registration, not the core."""

import ast
from dataclasses import dataclass
from pathlib import Path

import pytest

import formwork.core
from formwork.core.batch import fill, slots
from formwork.core.blocks import FieldBlock
from formwork.core.fields import FieldType, field_types
from formwork.core.find import replace_all
from formwork.core.library import Library
from formwork.core.model import Block, Document, Page, block_types, register_block
from formwork.core.modes import resolve
from formwork.core.rollover import Plan, roll_over, suggest
from formwork.core.storage import Storage


def _doc(*blocks):
    return Document(title="t", pages=[Page(list(blocks))])


def test_core_depends_on_nothing_above_it():
    for path in Path(formwork.core.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                name, up = node.module or "", node.level > 1
            elif isinstance(node, ast.Import):
                name, up = node.names[0].name, False
            else:
                continue
            assert not up and name.split(".")[0] not in ("gi", "formwork"), f"{path.name} imports {name}"


def test_the_library_is_a_storage():
    assert isinstance(Library(), Storage)


def test_a_new_field_type_needs_only_a_registration():
    class Shout(FieldType):
        label = "Shout"

        def resolve(self, b, ctx):
            return (b.value or "").upper()

        def roll(self, b, months):
            b.value = "again"

    field_types.register("shout", Shout())
    try:
        doc = _doc(FieldBlock(label="Name", kind="shout", value="x"))
        assert resolve(doc, "filled").pages[0].blocks[0].data["text"] == "X"
        assert slots(doc) == ["Name"]
        assert fill(doc, {"name": "ana"}).pages[0].blocks[0].value == "ana"
        assert roll_over(doc, Plan()).pages[0].blocks[0].value == "again"
        assert replace_all(doc, "x", "y") == 1
    finally:
        field_types._items.pop("shout")


def test_a_field_kind_from_a_newer_version_is_kept_and_reads_as_text():
    doc = Document.from_dict(_doc(FieldBlock(label="L", kind="barcode", value="123")).to_dict())
    assert doc.pages[0].blocks[0].kind == "barcode"
    assert resolve(doc, "filled").pages[0].blocks[0].data["text"] == "123"


def test_a_new_block_type_joins_filling_and_carrying_over():
    @register_block
    @dataclass
    class Meter(Block):
        type = "meter-test"
        reading: str = ""

        def slot_label(self):
            return "Meter"

        def fill(self, record, key, convention):
            self.reading = record.get(key("Meter"), self.reading)

        def suggest_rollover(self, plan):
            plan.clear_fields.add(self.id)

        def roll_over(self, plan, context):
            if self.id in plan.clear_fields:
                self.reading = ""

    try:
        doc = _doc(Meter(reading="1"))
        assert slots(doc) == ["Meter"] and fill(doc, {"meter": "7"}).pages[0].blocks[0].reading == "7"
        assert roll_over(doc, suggest(doc)).pages[0].blocks[0].reading == ""
    finally:
        block_types._items.pop("meter-test")


def test_a_new_table_format_joins_import_and_export():
    from formwork.core.sheets import TableFormat, format_for, read_csv, read_table, table_formats

    table_formats.register("pipe", TableFormat("Pipes", (".pipe",), lambda data: read_csv(data.replace(b"|", b";")),
                                               lambda table, locale: b"|".join(c.name.encode() for c in table.columns)))
    try:
        assert format_for("a.PIPE").label == "Pipes" and format_for("a.doc") is None
        assert read_table("a.pipe", b"x|y\n1|2\n").rows[1] == ["1", "2"]
    finally:
        table_formats._items.pop("pipe")


def test_many_documents_go_through_the_renderer_interface():
    from formwork.render.pdf import render_many

    class Fake:
        def page_count(self, html):
            return 1

        def anchors(self, html):
            return 1, {}

        def render(self, html, pages=None, forms=False):
            raise AssertionError("parts must be joined, not printed one by one")

        def join(self, htmls):
            return f"{len(htmls)} parts".encode()

    assert render_many([_doc(), _doc()], renderer=Fake()) == b"2 parts"
    with pytest.raises(ValueError):
        render_many([], renderer=Fake())


def test_a_new_import_style_is_used(monkeypatch):
    pytest.importorskip("PIL")
    import io

    from PIL import Image

    from formwork.importer import import_form
    from formwork.importer.pipeline import ImportStyle, import_styles

    class Backend:
        def available(self):
            return True

        def pick_languages(self, langs):
            return "eng"

        def recognize_words(self, image, langs):
            return []

    picture = io.BytesIO()
    Image.new("L", (400, 560), 255).save(picture, "PNG")
    import_styles.register("blank", ImportStyle("Blank", "makes nothing.", lambda page, locale, notes: Document(title=page.name)))
    try:
        result = import_form(picture.getvalue(), "image/png", Backend(), name="mine", style="blank")
        assert result.document.title == "mine"
    finally:
        import_styles._items.pop("blank")
