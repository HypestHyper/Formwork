from formwork.core.model import Layout, Letterhead
from formwork.ui.page.metrics import MAX_ZOOM, MIN_ZOOM, PageMetrics, fit_zoom, step_zoom


def test_a4_at_100_percent_is_794_by_1123_pixels():
    m = PageMetrics.for_document(Layout(), None)
    assert (m.page_w, m.page_h) == (794, 1123) and m.zoom == 1.0
    assert m.content_w == m.px(210 - 30)  # default 15 mm margins on each side


def test_landscape_letter_and_zoom_scale_together():
    lay = Layout(page_size="Letter", orientation="landscape")
    m1, m2 = PageMetrics.for_document(lay, None, 1.0), PageMetrics.for_document(lay, None, 2.0)
    assert m1.page_w > m1.page_h
    assert abs(m2.page_w - 2 * m1.page_w) <= 1 and abs(m2.font_px(10) - 2 * m1.font_px(10)) < 1e-9


def test_letterhead_margins_and_font_win_over_layout():
    lh = Letterhead(margins_mm=(30, 10, 30, 10), font_family="serif", font_size_pt=12)
    m = PageMetrics.for_document(Layout(), lh)
    assert m.margins_mm == (30, 10, 30, 10) and m.font_family == "serif" and m.font_pt == 12.0


def test_zoom_is_clamped_and_fit_and_steps_behave():
    assert PageMetrics.for_document(Layout(), None, 99).zoom == MAX_ZOOM
    assert PageMetrics.for_document(Layout(), None, 0.01).zoom == MIN_ZOOM
    assert abs(fit_zoom(800, 210) * 210 * 96 / 25.4 - (800 - 48)) < 1
    assert fit_zoom(100, 210) == MIN_ZOOM
    assert step_zoom(1.0, 1) == 1.1 and step_zoom(1.0, -1) == 0.9
    assert step_zoom(2.0, 1) == 2.0 and step_zoom(0.5, -1) == 0.5 and step_zoom(0.97, 1) == 1.0


def test_css_scales_fonts_and_has_no_unresolved_braces():
    css = PageMetrics.for_document(Layout(), None, 1.0).css()
    assert css.count("{") == css.count("}") and "{" not in css.replace("{", "", css.count("{"))
    big = PageMetrics.for_document(Layout(), None, 2.0).css()
    assert big != css and ".pg-h1" in css
