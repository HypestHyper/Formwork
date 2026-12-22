"""Material 3 Expressive palette, derived from one seed colour (dark or light).

Same method as the author's AppEntries app. No GTK, so tests run anywhere.
"""

from __future__ import annotations

import colorsys
import re

from ..settings import DEFAULT_SEED
from ..i18n import _

NEUTRAL_SAT = 0.04  # near-grey chrome, so the accent and the paper stand out

ERROR_COLORS = {
    True: {"ERROR": "#ffb4ab", "ERROR_CONTAINER": "#93000a", "ERROR_HOVER": "#b3261e", "ON_ERROR_CONTAINER": "#ffdad6"},
    False: {"ERROR": "#ba1a1a", "ERROR_CONTAINER": "#ffdad6", "ERROR_HOVER": "#ba1a1a", "ON_ERROR_CONTAINER": "#410002"},
}
SHADOWS = {
    True: {"SHADOW_S": "rgba(0,0,0,.25)", "SHADOW_M": "rgba(0,0,0,.35)", "SHADOW_L": "rgba(0,0,0,.5)"},
    False: {"SHADOW_S": "rgba(0,0,0,.08)", "SHADOW_M": "rgba(0,0,0,.14)", "SHADOW_L": "rgba(0,0,0,.22)"},
}

# Accent choices offered in Preferences: (hex, name)
ACCENTS = [
    ("53dbb0", _("Mint")), ("7aa7ff", _("Blue")), ("b69cff", _("Violet")), ("ff8fb1", _("Pink")),
    ("ff9c6e", _("Orange")), ("e8c547", _("Yellow")), ("8bd45b", _("Green")), ("5fd0e0", _("Cyan")),
]


def valid_seed(seed: str) -> str:
    seed = (seed or "").strip().lstrip("#").lower()
    return seed if re.fullmatch(r"[0-9a-f]{6}", seed) else DEFAULT_SEED


def _hex(h: float, s: float, l: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def _hue_sat(seed: str) -> tuple[float, float]:
    seed = valid_seed(seed)
    r, g, b = (int(seed[i : i + 2], 16) / 255 for i in (0, 2, 4))
    hue, _, sat = colorsys.rgb_to_hls(r, g, b)
    return hue, max(0.45, min(0.85, sat))


def _luminance(h: str) -> float:
    c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two #rrggbb colours."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def accent_text(hue: float, sat: float, dark: bool, background: str, minimum: float = 4.6) -> str:
    """The accent colour as *text*: nudged lighter (dark theme) or darker (light theme) until it
    reads on `background`. The plain PRIMARY role is tuned for fills, and falls short on raised surfaces."""
    step = 0.01 if dark else -0.01
    lightness = 0.66 if dark else 0.30
    for _ in range(60):
        color = _hex(hue, sat, lightness)
        if contrast(color, background) >= minimum:
            return color
        lightness += step
    return color


# Palettes: well-known colour schemes that replace the generated surfaces and text, each dark and light.
# From the author's AppEntries (app_entries/theme.py); values are each scheme's published colours.
def _p(window, card, inner, highest, text, dim, outline, accent, accent2):
    return {"window": window, "card": card, "inner": inner, "highest": highest, "text": text, "dim": dim,
            "outline": outline, "accent": accent, "accent2": accent2}


PRESETS = {
    "catppuccin": (_("Catppuccin"), {
        True: _p("#181825", "#1e1e2e", "#313244", "#45475a", "#cdd6f4", "#a6adc8", "#6c7086", "#cba6f7", "#fab387"),
        False: _p("#e6e9ef", "#eff1f5", "#dce0e8", "#ccd0da", "#4c4f69", "#6c6f85", "#9ca0b0", "#8839ef", "#fe640b"),
    }),
    "gruvbox": (_("Gruvbox"), {
        True: _p("#1d2021", "#282828", "#3c3836", "#504945", "#ebdbb2", "#a89984", "#7c6f64", "#fe8019", "#8ec07c"),
        False: _p("#f2e5bc", "#fbf1c7", "#ebdbb2", "#d5c4a1", "#3c3836", "#7c6f64", "#a89984", "#af3a03", "#427b58"),
    }),
    "nord": (_("Nord"), {
        True: _p("#2e3440", "#3b4252", "#434c5e", "#4c566a", "#eceff4", "#d8dee9", "#7b88a1", "#88c0d0", "#b48ead"),
        False: _p("#e5e9f0", "#eceff4", "#d8dee9", "#cbd2de", "#2e3440", "#4c566a", "#7b88a1", "#5e81ac", "#b48ead"),
    }),
    "rosepine": (_("Rosé Pine"), {
        True: _p("#191724", "#1f1d2e", "#26233a", "#403d52", "#e0def4", "#908caa", "#6e6a86", "#c4a7e7", "#ebbcba"),
        False: _p("#faf4ed", "#fffaf3", "#f2e9e1", "#dfdad9", "#575279", "#797593", "#9893a5", "#907aa9", "#d7827e"),
    }),
    "tokyonight": (_("Tokyo Night"), {
        True: _p("#16161e", "#1a1b26", "#292e42", "#414868", "#c0caf5", "#a9b1d6", "#565f89", "#7aa2f7", "#bb9af7"),
        False: _p("#d0d5e3", "#e1e2e7", "#c4c8da", "#b6bfe2", "#3760bf", "#6172b0", "#848cb5", "#2e7de9", "#9854f1"),
    }),
    "everforest": (_("Everforest"), {
        True: _p("#232a2e", "#2d353b", "#343f44", "#475258", "#d3c6aa", "#9da9a0", "#859289", "#a7c080", "#83c092"),
        False: _p("#efebd4", "#fdf6e3", "#f4f0d9", "#e6e2cc", "#5c6a72", "#829181", "#939f91", "#8da101", "#35a77c"),
    }),
    "solarized": (_("Solarized"), {
        True: _p("#00212b", "#002b36", "#073642", "#0e4351", "#93a1a1", "#839496", "#586e75", "#268bd2", "#2aa198"),
        False: _p("#eee8d5", "#fdf6e3", "#e7e0cb", "#ddd6c1", "#586e75", "#657b83", "#93a1a1", "#268bd2", "#2aa198"),
    }),
}


def _mix(a: str, b: str, t: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}" for i in (1, 3, 5))


def _reading(color: str, backgrounds: list[str], dark: bool, minimum: float = 4.5) -> str:
    """`color`, nudged towards white or black only as far as it needs to read on all `backgrounds`."""
    toward = "#ffffff" if dark else "#000000"
    for i in range(21):
        out = _mix(color, toward, i * 0.05)
        if all(contrast(out, bg) >= minimum for bg in backgrounds):
            break
    return out


def _on(color: str, window: str) -> str:
    """White or a very dark shade of the scheme, whichever reads better on `color`."""
    deep = _mix(window, "#000000", 0.55)
    return "#ffffff" if contrast("#ffffff", color) >= contrast(deep, color) else deep


def _apply_preset(p: dict[str, str], preset: str, dark: bool, accent: str) -> dict[str, str]:
    """The generated palette with a scheme's surfaces and text; `accent` (#hex, or "") replaces its accent."""
    c = PRESETS[preset][1][dark]
    surfaces = [c["window"], c["card"], c["inner"], c["highest"]]
    acc = accent or c["accent"]
    for i in range(1, 11):  # deepen or lighten until the text on a filled button reads
        if contrast(_on(acc, c["window"]), acc) >= 4.5:
            break
        acc = _mix(accent or c["accent"], "#ffffff" if dark else "#000000", i * 0.06)
    primary = _mix(c["card"], acc, 0.32 if dark else 0.25)
    secondary = _mix(c["highest"], acc, 0.22)
    tertiary = _mix(c["card"], c["accent2"], 0.28 if dark else 0.22)
    return {**p,
            "SURFACE_DIM": c["window"],
            "SURFACE_CONTAINER_LOWEST": _mix(c["window"], "#000000" if dark else "#ffffff", 0.25),
            "SURFACE_CONTAINER_LOW": _mix(c["window"], c["card"], 0.5),
            "SURFACE_CONTAINER": c["card"], "SURFACE_CONTAINER_HIGH": c["inner"],
            "SURFACE_CONTAINER_HIGHEST": c["highest"], "SURFACE_BRIGHT": _mix(c["highest"], c["text"], 0.12),
            "PRIMARY": acc, "PRIMARY_HOVER": _mix(acc, "#ffffff" if dark else "#000000", 0.15),
            "ON_PRIMARY": _on(acc, c["window"]),
            "PRIMARY_CONTAINER": primary, "ON_PRIMARY_CONTAINER": _reading(c["text"], [primary], dark),
            "SECONDARY_CONTAINER": secondary, "SECONDARY_CONTAINER_HOVER": _mix(c["highest"], acc, 0.32),
            "ON_SECONDARY_CONTAINER": _reading(c["text"], [secondary], dark),
            "TERTIARY": c["accent2"], "TERTIARY_CONTAINER": tertiary,
            "ON_TERTIARY_CONTAINER": _reading(c["text"], [tertiary], dark),
            "ON_SURFACE": _reading(c["text"], surfaces, dark), "ON_SURFACE_VARIANT": _reading(c["dim"], surfaces, dark),
            "OUTLINE": c["outline"], "OUTLINE_VARIANT": _mix(c["highest"], c["outline"], 0.35),
            "INVERSE_SURFACE": c["text"], "INVERSE_ON_SURFACE": c["window"],
            "INVERSE_PRIMARY": _mix(acc, c["window"], 0.35),
            "PRIMARY_TEXT": _reading(acc, surfaces, dark, 4.6),
            "PAPER_ACCENT": _reading(acc, ["#ffffff"], False, 4.6)}  # on the white sheets, in both themes


def palette(seed: str = DEFAULT_SEED, dark: bool = True, preset: str = "") -> dict[str, str]:
    """`preset` names a scheme in PRESETS; `seed` "palette" then means the scheme's own accent."""
    preset = preset if preset in PRESETS else ""
    own = preset and seed == "palette"
    hue, sat = _hue_sat(seed)
    ns = NEUTRAL_SAT
    th = hue + 0.17
    if dark:
        p = {
            "SURFACE_DIM": _hex(hue, ns, .065), "SURFACE_CONTAINER_LOWEST": _hex(hue, ns, .05),
            "SURFACE_CONTAINER_LOW": _hex(hue, ns, .095), "SURFACE_CONTAINER": _hex(hue, ns, .115),
            "SURFACE_CONTAINER_HIGH": _hex(hue, ns, .15), "SURFACE_CONTAINER_HIGHEST": _hex(hue, ns, .19),
            "SURFACE_BRIGHT": _hex(hue, ns, .23),
            "PRIMARY": _hex(hue, sat, .66), "PRIMARY_HOVER": _hex(hue, sat, .74), "ON_PRIMARY": _hex(hue, sat, .08),
            "PRIMARY_CONTAINER": _hex(hue, sat * .8, .24), "ON_PRIMARY_CONTAINER": _hex(hue, sat, .84),
            "SECONDARY_CONTAINER": _hex(hue, .20, .26), "SECONDARY_CONTAINER_HOVER": _hex(hue, .22, .31),
            "ON_SECONDARY_CONTAINER": _hex(hue, .25, .88),
            "TERTIARY": _hex(th, .45, .72), "TERTIARY_CONTAINER": _hex(th, .25, .28),
            "ON_TERTIARY_CONTAINER": _hex(th, .35, .88),
            "ON_SURFACE": _hex(hue, .10, .90), "ON_SURFACE_VARIANT": _hex(hue, .08, .76),
            "OUTLINE": _hex(hue, .07, .57), "OUTLINE_VARIANT": _hex(hue, .09, .27),
            "INVERSE_SURFACE": _hex(hue, .10, .89), "INVERSE_ON_SURFACE": _hex(hue, .12, .18),
            "INVERSE_PRIMARY": _hex(hue, sat, .38),
        }
    else:
        p = {
            "SURFACE_DIM": _hex(hue, ns * 1.6, .955), "SURFACE_CONTAINER_LOWEST": _hex(hue, ns, 1.0),
            "SURFACE_CONTAINER_LOW": _hex(hue, ns * 1.6, .97), "SURFACE_CONTAINER": _hex(hue, ns * 2, .985),
            "SURFACE_CONTAINER_HIGH": _hex(hue, ns * 1.6, .925), "SURFACE_CONTAINER_HIGHEST": _hex(hue, ns * 1.6, .895),
            "SURFACE_BRIGHT": _hex(hue, ns, .99),
            "PRIMARY": _hex(hue, sat, .30), "PRIMARY_HOVER": _hex(hue, sat, .24), "ON_PRIMARY": _hex(hue, sat, .99),
            "PRIMARY_CONTAINER": _hex(hue, sat * .8, .86), "ON_PRIMARY_CONTAINER": _hex(hue, sat, .14),
            "SECONDARY_CONTAINER": _hex(hue, .28, .86), "SECONDARY_CONTAINER_HOVER": _hex(hue, .28, .81),
            "ON_SECONDARY_CONTAINER": _hex(hue, .30, .14),
            "TERTIARY": _hex(th, .45, .40), "TERTIARY_CONTAINER": _hex(th, .45, .89),
            "ON_TERTIARY_CONTAINER": _hex(th, .40, .16),
            "ON_SURFACE": _hex(hue, .12, .11), "ON_SURFACE_VARIANT": _hex(hue, .08, .30),
            "OUTLINE": _hex(hue, .07, .46), "OUTLINE_VARIANT": _hex(hue, .10, .80),
            "INVERSE_SURFACE": _hex(hue, .10, .19), "INVERSE_ON_SURFACE": _hex(hue, .12, .94),
            "INVERSE_PRIMARY": _hex(hue, sat, .78),
        }
    # Text in the accent colour must hold up on the brightest container we put it on.
    p["PRIMARY_TEXT"] = accent_text(hue, sat, dark, p["SURFACE_CONTAINER_HIGHEST"])
    # accent on the white paper sheets (always white, also in the dark theme)
    p["PAPER_ACCENT"] = p["PRIMARY_TEXT"] if not dark else accent_text(hue, sat, False, "#ffffff")
    p.update(ERROR_COLORS[dark])
    p.update(SHADOWS[dark])
    return _apply_preset(p, preset, dark, "" if own else "#" + valid_seed(seed)) if preset else p
