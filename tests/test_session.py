from formwork.core.blocks import HeaderBlock, TextBlock
from formwork.core.library import Library
from formwork.core.model import Document, UnknownBlock
from formwork.core.session import EditSession


class Clock:
    t = 0.0
    def __call__(self): return self.t


def make(**kw):
    clock = Clock()
    s = EditSession(Document(title="d"), clock=clock, **kw)
    return s, clock


def test_add_undo_redo():
    s, _ = make()
    b = s.add_block(TextBlock(text="a"))
    s.add_block(TextBlock(text="b"))
    assert [x.text for x in s.doc.pages[0].blocks] == ["a", "b"]
    assert s.undo() and [x.text for x in s.doc.pages[0].blocks] == ["a"]
    assert s.undo() and s.doc.pages[0].blocks == []
    assert not s.undo()
    assert s.redo() and s.redo() and not s.redo()
    assert [x.text for x in s.doc.pages[0].blocks] == ["a", "b"]
    assert s.doc.pages[0].blocks[0].id == b.id  # ids survive undo/redo


def test_new_change_clears_redo():
    s, _ = make()
    s.add_block(TextBlock(text="a"))
    s.undo()
    assert s.can_redo
    s.add_block(TextBlock(text="x"))
    assert not s.can_redo


def test_typing_coalesces_within_window_only():
    s, clock = make()
    b = s.add_block(TextBlock(text=""))
    for i, ch in enumerate("hello"):
        clock.t += 0.1
        b = s.doc.pages[0].blocks[0]
        b.text += ch
        s.changed(f"{b.id}:text")
    assert s.doc.pages[0].blocks[0].text == "hello"
    s.undo()  # one step for the whole word
    assert s.doc.pages[0].blocks[0].text == ""
    s.redo()
    clock.t += 5
    s.doc.pages[0].blocks[0].text += "!"
    s.changed("k")
    clock.t += 5
    s.doc.pages[0].blocks[0].text += "?"
    s.changed("k")  # gap > 1s: separate step
    s.undo()
    assert s.doc.pages[0].blocks[0].text == "hello!"


def test_different_keys_do_not_coalesce():
    s, clock = make()
    b = s.add_block(HeaderBlock(text=""))
    b.text = "x"; s.changed("a")
    b.text = "xy"; s.changed("b")
    s.undo()
    assert s.doc.pages[0].blocks[0].text == "x"


def test_noop_change_records_nothing_and_not_dirty():
    s, _ = make()
    s.changed("k")
    assert not s.can_undo and not s.dirty


def test_move_duplicate_remove_pages():
    s, _ = make()
    a, b = TextBlock(text="a"), TextBlock(text="b")
    s.add_block(a); s.add_block(b)
    assert s.move_block(b, -1) and [x.text for x in s.doc.pages[0].blocks] == ["b", "a"]
    assert not s.move_block(b, -1)
    dup = s.duplicate_block(a)
    assert dup.id != a.id and [x.text for x in s.doc.pages[0].blocks] == ["b", "a", "a"]
    s.remove_block(dup)
    s.add_page()
    assert len(s.doc.pages) == 2
    s.add_block(TextBlock(text="p2"), page=1)
    assert s.locate(s.doc.pages[1].blocks[0]) == (1, 0)
    assert s.remove_page(1) and not s.remove_page(0)


def test_listeners_and_kinds():
    s, _ = make()
    seen = []
    off = s.subscribe(seen.append)
    b = s.add_block(TextBlock())
    b.text = "z"; s.changed("k")
    s.undo()
    off()
    s.redo()
    assert seen == ["structure", "content", "structure"]


def test_save_marks_clean_and_persists():
    lib = Library(":memory:")
    s = EditSession(Document(title="d"), library=lib)
    s.add_block(TextBlock(text="hi"))
    assert s.dirty
    s.save()
    assert not s.dirty
    assert lib.load_document(s.doc.id).pages[0].blocks[0].text == "hi"


def test_unknown_blocks_survive_undo():
    s, _ = make()
    s.add_block(UnknownBlock.from_dict({"type": "future", "id": "u1", "x": 1}))
    s.add_block(TextBlock(text="t"))
    s.undo()
    assert s.doc.to_dict()["pages"][0]["blocks"][0] == {"type": "future", "id": "u1", "x": 1}


def test_page_break_cuts_the_paragraph_and_moves_what_follows():
    from formwork.core.blocks import HeaderBlock, TextBlock
    s, _ = make()
    first = s.add_block(TextBlock(text="one two\nthree four", runs=[[4, 13, "b"]]))
    after = s.add_block(HeaderBlock(text="After"))
    new = s.page_break(first, first.text.index("three"))
    page1, page2 = s.doc.pages
    assert [b.text for b in page1.blocks] == ["one two"] and first.runs == [[4, 7, "b"]]
    assert [b.text for b in page2.blocks] == ["three four", "After"] and new is page2.blocks[0]
    assert new.runs == [[0, 5, "b"]] and new.id != first.id and page2.blocks[1] is after
    assert s.page_break(after) is None and len(s.doc.pages) == 3   # at the very end: an empty page follows
    s.undo()
    s.undo()
    assert len(s.doc.pages) == 1 and s.doc.pages[0].blocks[0].text == "one two\nthree four"
