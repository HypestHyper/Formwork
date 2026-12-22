"""UI modules that don't need a display."""
import json
import re

from formwork.settings import Settings
from formwork.ui import motion, theme
from formwork.ui.fonts import DATA_DIR, ICON_CODEPOINTS
from formwork.ui.style import CSS, build_css
from formwork.ui.util import snippet_markup

HEX = re.compile(r"^#[0-9a-f]{6}$|^rgba\(")


from formwork.ui.theme import contrast  # noqa: E402


def test_palettes_are_valid_for_every_accent_and_scheme():
    for hexcode, _ in theme.ACCENTS:
        for dark in (True, False):
            p = theme.palette(hexcode, dark)
            assert all(HEX.match(v) for v in p.values()), (hexcode, dark)
            # Text on key surfaces stays readable (WCAG AA for normal text is 4.5).
            assert contrast(p["ON_SURFACE"], p["SURFACE_DIM"]) >= 7
            assert contrast(p["ON_PRIMARY"], p["PRIMARY"]) >= 4.5
            assert contrast(p["ON_SECONDARY_CONTAINER"], p["SECONDARY_CONTAINER"]) >= 4.5
            assert contrast(p["ON_PRIMARY_CONTAINER"], p["PRIMARY_CONTAINER"]) >= 4.5


def test_colour_schemes_stay_readable():
    for preset in theme.PRESETS:
        for dark in (True, False):
            for seed in ["palette"] + [h for h, _ in theme.ACCENTS]:
                p = theme.palette(seed, dark, preset)
                assert all(HEX.match(v) or v.startswith("rgba") for v in p.values()), (preset, dark, seed)
                for surface in ("SURFACE_DIM", "SURFACE_CONTAINER", "SURFACE_CONTAINER_HIGHEST"):
                    for text in ("ON_SURFACE", "ON_SURFACE_VARIANT", "PRIMARY_TEXT"):
                        assert contrast(p[text], p[surface]) >= 4.5, (preset, dark, seed, text, surface)
                for name in ("PRIMARY", "SECONDARY_CONTAINER", "PRIMARY_CONTAINER", "TERTIARY_CONTAINER"):
                    assert contrast(p["ON_" + name], p[name]) >= 4.5, (preset, dark, seed, name)


def test_invalid_seed_falls_back():
    assert theme.valid_seed("zzz") == theme.valid_seed("") == "53dbb0"
    assert theme.valid_seed("#ABCDEF") == "abcdef"


def test_stylesheet_has_no_unresolved_tokens():
    for dark in (True, False):
        css = build_css(theme.palette("7aa7ff", dark))
        assert not re.findall(r"\{[A-Z][A-Z_]+\}", css)
        assert css.count("{") == css.count("}")


def test_every_transition_uses_motion_tokens():
    for m in re.finditer(r"transition:([^;]+);", CSS.replace("\n", " ")):
        for part in m.group(1).split(","):
            assert re.search(r"\{(SP|FX)_(FAST|DEFAULT|SLOW)\}", part), part


def test_icon_names_all_have_codepoints_and_font_is_bundled():
    names = [l.strip() for l in open(f"{DATA_DIR}/icon-names.txt") if l.strip() and not l.startswith("#")]
    assert set(names) == set(ICON_CODEPOINTS)
    assert json.load(open(f"{DATA_DIR}/icons.json")) == ICON_CODEPOINTS
    import os
    assert os.path.getsize(f"{DATA_DIR}/fonts/MaterialSymbolsRounded.ttf") > 10_000


def test_ui_references_only_known_icons():
    import pathlib
    used = set()
    for p in pathlib.Path("formwork/ui").glob("*.py"):
        src = p.read_text()
        used |= set(re.findall(r'\bicon\(\s*"([a-z_0-9]+)"', src))
        used |= set(re.findall(r'\bbutton\((?:None|"[^"]*"),\s*"([a-z_0-9]+)"', src))
        used |= set(re.findall(r'\("[^"]+", "([a-z_0-9]+)", lambda', src))  # menu tables of (label, icon, action)
        used |= set(re.findall(r'"([a-z_0-9]+)"\)\s*$', src, re.M)) & set()  # none
    for tab in re.findall(r'\("(?:documents|blocks|letterheads)", "[^"]+", "([a-z_]+)"', pathlib.Path("formwork/ui/window.py").read_text()):
        used.add(tab)
    for ic in re.findall(r'"(?:system|light|dark)": \("[A-Za-z]+", "([a-z_]+)"\)', pathlib.Path("formwork/ui/prefs.py").read_text()):
        used.add(ic)
    assert used and used <= set(ICON_CODEPOINTS), used - set(ICON_CODEPOINTS)


def test_motion_tokens_complete():
    t = motion.tokens()
    assert set(t) == {f"{k}_{s}" for k in ("SP", "FX") for s in ("FAST", "DEFAULT", "SLOW")}
    assert all("cubic-bezier" in v for v in t.values())


def test_snippet_markup_escapes_and_bolds():
    assert snippet_markup("a <b>\x02hit\x03</b> & c") == "a &lt;b&gt;<b>hit</b>&lt;/b&gt; &amp; c"


def test_settings_roundtrip_and_garbage(tmp_path):
    p = tmp_path / "s.json"
    Settings(seed="7aa7ff", scheme="dark").save(p)
    s = Settings.load(p)
    assert (s.seed, s.scheme) == ("7aa7ff", "dark")
    p.write_text("{not json")
    assert Settings.load(p) == Settings()
    p.write_text(json.dumps({"scheme": "neon", "unknown": 1}))
    assert Settings.load(p).scheme == "system"


def test_text_colours_meet_aa_on_every_surface_they_are_drawn_on():
    surfaces = ["SURFACE_DIM", "SURFACE_CONTAINER_LOWEST", "SURFACE_CONTAINER_LOW", "SURFACE_CONTAINER",
                "SURFACE_CONTAINER_HIGH", "SURFACE_CONTAINER_HIGHEST"]
    for hexcode, _ in theme.ACCENTS:
        for dark in (True, False):
            p = theme.palette(hexcode, dark)
            for surf in surfaces:
                for fg in ("ON_SURFACE", "ON_SURFACE_VARIANT", "PRIMARY_TEXT", "ERROR"):
                    assert contrast(p[fg], p[surf]) >= 4.5, (hexcode, dark, fg, surf)
            for fg, bg in (("ON_ERROR_CONTAINER", "ERROR_CONTAINER"), ("ON_TERTIARY_CONTAINER", "TERTIARY_CONTAINER"),
                           ("INVERSE_ON_SURFACE", "INVERSE_SURFACE"), ("ON_SECONDARY_CONTAINER", "SECONDARY_CONTAINER_HOVER")):
                assert contrast(p[fg], p[bg]) >= 4.5, (hexcode, dark, fg, bg)
            assert contrast(p["OUTLINE"], p["SURFACE_CONTAINER_HIGH"]) >= 3  # borders that mark a control


def test_controls_scale_with_text_but_the_paper_does_not():
    import re
    from formwork.ui.style import build_css, scale_css
    css = build_css(theme.palette("53dbb0", True))
    # no fixed-pixel fonts or control sizes outside the page view
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if any(k in sel for k in ("pg-", "sk-", "grid-pick", "logo-preview")):
            continue
        for decl in body.split(";"):
            name, _, value = decl.partition(":")
            if name.strip() in ("font-size", "min-height", "min-width", "border-radius", "padding", "margin"):
                assert "px" not in value, (sel.strip(), decl)
    assert "pt" in css and "rem" in css
    assert scale_css("button { min-height: 28px; font-size: 14px; border: 1px solid red; }") == \
        "button { min-height: 2rem; font-size: 10.5pt; border: 1px solid red; }"
    assert ".pg-gap .pg-plus" in css and "min-width: 22px" in css  # the paper's rules keep their pixel sizes


def test_zero_sizes_stay_valid_css():
    from formwork.ui.style import scale_css
    assert scale_css("a { padding: 0px 14px; }") == "a { padding: 0 1rem; }"


def test_formula_pointing():
    from formwork.ui.editor.formula import pointing, put, reference

    assert reference((0, 1), (0, 1)) == "B1" and reference((4, 2), (1, 0)) == "A2:C5"
    assert pointing("=", 1, None) and pointing("=SUM(", 5, None) and not pointing("=A1", 3, None)
    assert not pointing("12+", 3, None)
    text, span = put("=SUM()", 5, None, "B2")
    assert text == "=SUM(B2)" and pointing(text, span[1], span)
    assert put(text, span[1], span, "B2:B4")[0] == "=SUM(B2:B4)"


def test_formula_suggestions():
    from formwork.core.localization import EN, RO
    from formwork.ui.editor.formula import suggest

    def words(text, loc=EN, columns=("Price", "Qty")):
        return [insert for _shown, insert in suggest(text, len(text), loc, list(columns))[1]]

    assert words("=su") == ["SUM("] and words("=su", RO) == ["SUMA("]
    assert words("=1+Pr") == ["[Price]"] and words("=SUM([q") == ["[Qty]"]
    assert suggest("=A1+co", 6, EN, [])[0] == 4
    assert not words("=A1") and not words("su") and not words("=")
