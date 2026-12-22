"""Text formatting: runs on words, whole-box style, and how both print."""

from formwork.core.blocks import HeaderBlock, TextBlock
from formwork.core.model import Document, Page, block_from_dict
from formwork.core.modes import resolve
from formwork.core.richtext import clean_runs, segments, shift_runs, toggle_run
from formwork.render.html import render_html


def test_toggling_works_like_a_word_processor():
    runs = toggle_run([], 0, 5, "b", 11)
    assert runs == [[0, 5, "b"]]
    runs = toggle_run(runs, 3, 8, "b", 11)          # partly bold: the whole stretch becomes bold
    assert runs == [[0, 8, "b"]]
    assert toggle_run(runs, 2, 4, "b", 11) == [[0, 2, "b"], [4, 8, "b"]]  # all bold: taken off
    assert toggle_run(runs, 4, 4, "b", 11) == runs


def test_formatting_stays_on_its_words_when_text_changes():
    old, new = "eu stiu bine", "eu știu bine"
    assert shift_runs(old, new, [[8, 12, "i"]]) == [[8, 12, "i"]]
    assert shift_runs("a bold word", "a very bold word", [[2, 6, "b"]]) == [[7, 11, "b"]]
    block = TextBlock(text="pay now please", runs=[[4, 7, "b"]])
    block.text_fields()[0].set("pay right now please")
    assert block.text[block.runs[0][0]:block.runs[0][1]] == "now"


def test_runs_and_styles_from_files_are_cleaned():
    assert clean_runs([[-3, 99, "b"], [1, 2, "x"], "no", [5, 5, "i"], [True, 3, "u"]], 4) == [[0, 4, "b"]]
    block = block_from_dict({"type": "text", "text": "hi", "color": "red;}", "size_pt": 9999, "runs": [[0, 1, "b"]]})
    assert block.color == "" and block.size_pt == 200 and block.runs == [[0, 1, "b"]]


def test_printed_output_carries_the_formatting():
    text = TextBlock(text="Total due now", runs=[[0, 5, "b"], [10, 13, "u"]], font="serif", size_pt=14, color="#a01010")
    head = HeaderBlock(text="Title", italic=True, font='x"; } body { color: red')
    html = render_html(resolve(Document(title="f", pages=[Page([text, head])]), "filled"))
    assert "<b>Total</b>" in html and "<u>now</u>" in html
    assert "font-size:14.00pt" in html and "color:#a01010" in html and "Noto Serif" in html
    assert "font-style:italic" in html and "body { color: red" not in html
    assert segments("ab", [[0, 1, "b"]]) == [("a", ("b",)), ("b", ())]


def test_bullets_and_numbering_toggle_and_keep_formatting():
    from formwork.core.richtext import toggle_list

    text, runs = toggle_list("apples\n\npears", [[0, 6, "b"]], "number")
    assert text == "1. apples\n\n2. pears" and text[runs[0][0]:runs[0][1]] == "apples"
    assert toggle_list(text, runs, "number") == ("apples\n\npears", [[0, 6, "b"]])   # again = off
    assert toggle_list(text, runs, "bullet")[0] == "• apples\n\n• pears"             # switches kind


def test_sub_bullets_take_their_own_marks_and_numbers():
    from formwork.core.richtext import INDENT, apply_changes, indent_lines, list_changes, list_mark, toggle_list
    text, runs = toggle_list("apples\npears\nplums", [[0, 6, "b"]], "number")
    at = text.index("pears")
    text, runs = indent_lines(text, runs, at, at, 1)
    assert text == f"1. apples\n{INDENT}a. pears\n2. plums"
    assert text[runs[0][0]:runs[0][1]] == "apples"
    text, runs = indent_lines(text, runs, 0, len(text), 1)  # everything one deeper; marks follow the level
    assert text == f"{INDENT}a. apples\n{INDENT * 2}i. pears\n{INDENT}b. plums"
    text, _ = indent_lines(text, runs, 0, len(text), -5)  # never below level 0
    assert text == "1. apples\n2. pears\n3. plums"
    bullets, _ = toggle_list(f"a\n{INDENT}b\n{INDENT * 2}c", [], "bullet")
    assert bullets == f"• a\n{INDENT}◦ b\n{INDENT * 2}▪ c"
    assert toggle_list(bullets, [], "bullet")[0] == "a\nb\nc"
    grown = "1. a\n" + list_mark(0, "number") + "x\n2. b"  # an item added in between
    assert apply_changes(grown, [], list_changes(grown, "renumber"))[0] == "1. a\n2. x\n3. b"
