"""Draws a synthetic form (title, fields, two tables with a merged cell, signature rules) and the words an OCR engine
would report for it, so the importer can be tested on exact geometry."""
from __future__ import annotations

import io
from dataclasses import dataclass

import cairo

from formwork.ocr.backend import OcrWord

W, H = 1700, 2404


@dataclass
class Drawn:
    png: bytes
    words: list[OcrWord]


class FakeWordsBackend:
    """An OCR backend that 'reads' a prepared word list; records the image it was given."""
    def __init__(self, words: list[OcrWord]):
        self.words, self.last_image, self.calls = words, None, 0
    def available(self): return True
    def pick_languages(self, wanted): return wanted
    def recognize(self, image, langs): return " ".join(w.text for w in self.words)
    def recognize_words(self, image, langs):
        self.last_image, self.calls = image, self.calls + 1
        return list(self.words)


def draw_form(noise: bool = False) -> Drawn:
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    cr = cairo.Context(surf)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.set_source_rgb(0, 0, 0)
    cr.select_font_face("sans-serif")
    words: list[OcrWord] = []
    ids = {"line": 0}

    def text(s: str, x: float, y: float, size: float, par: int = 1, bold: bool = False, new_line: bool = True):
        """Draw a line of words starting at (x, baseline y); record OCR words with real extents."""
        cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(size)
        if new_line:
            ids["line"] += 1
        cx = x
        for word in s.split(" "):
            e = cr.text_extents(word)
            cr.move_to(cx, y)
            cr.show_text(word)
            words.append(OcrWord(word, int(cx), int(y - e.height), int(e.x_advance), int(e.height) + 4, 96, 1, par, ids["line"]))
            cx += e.x_advance + cr.text_extents(" ").x_advance
        return cx

    def rule(x1, y1, x2, y2, width=3):
        cr.set_line_width(width)
        cr.move_to(x1, y1)
        cr.line_to(x2, y2)
        cr.stroke()

    text("FACTURA APA", 560, 190, 84, par=1, bold=True)                      # heading (large, centred)
    text("Furnizor: ACME SRL, Cluj-Napoca", 100, 330, 34, par=2)             # paragraph, two lines
    text("Str. Mare 1, CUI RO123456", 100, 380, 34, par=2)
    text("Nume ________________ Data ________________", 100, 520, 34, par=3)  # a row of two fields

    # table 1: 4 columns x 5 rows, closed with a Total row
    xs, ys = [100, 500, 900, 1300, 1600], [650, 740, 830, 920, 1010, 1100]
    for y in ys:
        rule(xs[0], y, xs[-1], y)
    for x in xs:
        rule(x, ys[0], x, ys[-1])
    grid = [["Luna", "Index vechi", "Index nou", "Consum"],
            ["Ian", "100", "130", "30"],
            ["Feb", "130", "151,5", "21,5"],
            ["", "", "", ""],
            ["Total", "", "", "51,5"]]
    for r, row in enumerate(grid):
        for c, t in enumerate(row):
            if t:
                text(t, xs[c] + 20, ys[r] + 58, 32, par=10 + r, bold=(r == 0))

    # table 2: 3 columns; the header's first two cells are one, and body column 0 spans two rows
    xs2, ys2 = [100, 600, 1100, 1600], [1250, 1340, 1430, 1520]
    for y in (ys2[0], ys2[1], ys2[3]):
        rule(xs2[0], y, xs2[-1], y)
    rule(xs2[0], ys2[2], xs2[0] + 0, ys2[2])                       # (no rule: body column 0 rows 1-2 are merged)
    rule(xs2[1], ys2[2], xs2[-1], ys2[2])                           # but the other columns are split at the middle rule
    for x in xs2:
        rule(x, ys2[0], x, ys2[3])
    # header cells 0 and 1 merged: erase the vertical rule between them in the header band
    cr.set_source_rgb(1, 1, 1)
    cr.rectangle(xs2[1] - 4, ys2[0] + 4, 8, ys2[1] - ys2[0] - 8)
    cr.fill()
    cr.set_source_rgb(0, 0, 0)
    text("Grup", xs2[0] + 20, ys2[0] + 58, 32, par=30, bold=True)
    text("Sold", xs2[2] + 20, ys2[0] + 58, 32, par=31, bold=True)
    text("Alpha", xs2[0] + 20, ys2[1] + 100, 32, par=32)
    text("x", xs2[1] + 20, ys2[1] + 58, 32, par=33)
    text("y", xs2[1] + 20, ys2[2] + 58, 32, par=34)
    text("7", xs2[2] + 20, ys2[1] + 58, 32, par=35)
    text("8", xs2[2] + 20, ys2[2] + 58, 32, par=36)

    # signatures: a rule with the label under it
    rule(100, 1850, 650, 1850, 2)
    rule(1000, 1850, 1550, 1850, 2)
    text("Semnatura furnizor", 100, 1905, 32, par=40)
    text("Semnatura client", 1000, 1905, 32, par=41)

    if noise:
        import random
        rnd = random.Random(1)
        cr.set_source_rgb(0, 0, 0)
        for _ in range(900):
            cr.rectangle(rnd.randrange(W), rnd.randrange(H), 2, 2)
            cr.fill()
    out = io.BytesIO()
    surf.write_to_png(out)
    return Drawn(out.getvalue(), words)


def draw_header_form() -> Drawn:
    """A filled-in letter header: two blocks side by side and 'label ___typed value___' lines, plus an inline
    signature rule, like a real photographed form."""
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    cr = cairo.Context(surf)
    cr.set_source_rgb(1, 1, 1); cr.paint(); cr.set_source_rgb(0, 0, 0)
    words: list[OcrWord] = []
    state = {"line": 0}

    def text(s, x, y, size, par):
        cr.select_font_face("sans-serif"); cr.set_font_size(size)
        state["line"] += 1
        cx = x
        for word in s.split(" "):
            e = cr.text_extents(word)
            cr.move_to(cx, y); cr.show_text(word)
            words.append(OcrWord(word, int(cx), int(y - e.height), int(e.x_advance), int(e.height) + 4, 95, 1, par, state["line"]))
            cx += e.x_advance + cr.text_extents(" ").x_advance
        return cx

    def rule(x1, y, x2):
        cr.set_line_width(2); cr.move_to(x1, y); cr.line_to(x2, y); cr.stroke()

    text("Luna", 100, 90, 30, 1); text("Decembrie", 100, 140, 40, 2)                    # left block
    text("Anul", 420, 90, 30, 3); text("2026", 420, 140, 40, 4)
    text("Proprietar", 1000, 80, 32, 5); text("Ion Popescu", 1250, 76, 30, 5); rule(1230, 90, 1620)   # right block, typed over rules
    text("Blocul", 1000, 140, 32, 6); text("323A", 1130, 136, 30, 6); rule(1115, 150, 1215)
    text("scara", 1240, 140, 32, 6); text("B", 1350, 136, 30, 6); rule(1335, 150, 1400)
    text("Un paragraf lung de text pentru a verifica ca nu devine camp doar fiindca are litere cu bare.", 100, 400, 34, 7)
    text("Nume si prenume", 100, 900, 32, 8); text("Ana Pop", 420, 896, 30, 8); rule(410, 912, 900)
    text("Semnatura", 1000, 900, 32, 8); rule(1215, 912, 1620)                                          # signature rule after its label
    out = io.BytesIO(); surf.write_to_png(out)
    return Drawn(out.getvalue(), words)
