"""Every text colour of the window meets WCAG 2.2 AA and the APCA level for its size, in both themes (COL-17, COL-18).

The colours are read from the token file itself, so a changed token is checked at once.
"""
import math
import re
from pathlib import Path

import pytest

TOKENS = Path(__file__).resolve().parents[1] / "src" / "songtomidi" / "gui" / "static" / "tokens.css"


def _block(css: str, selector: str) -> dict[str, tuple[float, float, float]]:
    start = css.index(selector + " {")
    body = css[start:css.index("\n}", start)]
    return {m[1]: (float(m[2]), float(m[3]), float(m[4]))
            for m in re.finditer(r"--([\w-]+):\s*oklch\(([\d.]+)\s+([\d.]+)\s+([\d.]+)\)", body)}


def themes() -> dict[str, dict]:
    css = TOKENS.read_text(encoding="utf-8")
    light = _block(css, ":root")
    dark = {**light, **_block(css, ':root[data-scheme="dark"]')}
    return {"Score": light, "Booth": dark}


def srgb(lch):
    L, C, h = lch
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    lin = (4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
           -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
           -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_)
    return tuple(min(1.0, max(0.0, c)) for c in lin)      # linear sRGB


def luminance(lch):
    r, g, b = srgb(lch)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def wcag(fg, bg):
    a, b = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def apca(fg, bg):
    """APCA-W3 0.0.98G Lc (absolute value)."""
    def y(lch):
        enc = (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in srgb(lch))
        r, g, b = (c ** 2.4 for c in enc)          # APCA's own simple exponent on the encoded value
        v = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
        return v if v > 0.022 else v + (0.022 - v) ** 1.414
    yt, yb = y(fg), y(bg)
    if yb > yt:
        s = (yb ** 0.56 - yt ** 0.57) * 1.14
        return abs(0 if s < 0.1 else (s - 0.027) * 100)
    s = (yb ** 0.65 - yt ** 0.62) * 1.14
    return abs(0 if s > -0.1 else (s + 0.027) * 100)


# (text token, surface token, WCAG minimum, APCA minimum). Body text is 18 px (Lc 75); labels 14–16 px.
PAIRS = [
    ("text", "page", 7.0, 90), ("text", "surface-1", 7.0, 75), ("text", "surface-3", 7.0, 75), ("text", "float", 7.0, 90),
    ("text-2", "page", 4.5, 60), ("text-2", "surface-1", 4.5, 60), ("text-2", "float", 4.5, 60),
    ("accent-text", "page", 4.5, 60), ("accent-text", "accent-wash", 4.5, 60),
    ("text", "accent-wash", 7.0, 75),
    ("on-accent", "accent", 4.5, 60), ("on-accent", "accent-hover", 4.5, 60), ("on-danger", "danger", 4.5, 60),
    ("danger", "page", 4.5, 60), ("caution", "page", 4.5, 60),
    ("panel-text", "panel", 7.0, 75), ("panel-text", "panel-top", 7.0, 75), ("cap-ink", "cap-top", 4.0, 30), ("cap-ink", "cap-low", 4.5, 35),
    ("cap-ink", "cap-light-top", 7.0, 45),       # the engraved signs are large (24 px, 600): 3:1 is enough
]


@pytest.mark.parametrize("theme", ["Score", "Booth"])
@pytest.mark.parametrize("fg,bg,w_min,lc_min", PAIRS)
def test_text_contrast(theme, fg, bg, w_min, lc_min):
    t = themes()[theme]
    assert wcag(t[fg], t[bg]) >= w_min, f"{theme}: --{fg} on --{bg} is {wcag(t[fg], t[bg]):.2f}:1"
    assert apca(t[fg], t[bg]) >= lc_min, f"{theme}: --{fg} on --{bg} is Lc {apca(t[fg], t[bg]):.0f}"


@pytest.mark.parametrize("theme", ["Score", "Booth"])
def test_lines_and_marks(theme):
    t = themes()[theme]
    assert wcag(t["line"], t["page"]) >= 1.2                     # dividers (COL-35)
    assert wcag(t["line-strong"], t["page"]) >= 3.0              # control borders
    assert wcag(t["focus"], t["page"]) >= 3.0                    # focus ring
    assert wcag(t["accent"], t["page"]) >= 3.0                   # the primary button against the page
    for k in ("vocals", "drums", "bass", "guitar", "piano", "other"):
        assert wcag(t[k], t["surface-1"]) >= 3.0, f"{theme}: --{k} on its lane"   # a mark that must be seen (WCAG 1.4.11)
    assert wcag(t["panel-rule"], t["panel"]) >= 3.0 and wcag(t["cap"], t["panel"]) >= 3.0 and wcag(t["cap"], t["panel-well"]) >= 3.0
    for k in ("lamp-now", "lamp-ready"):
        assert wcag(t[k], t["lamp-off"]) >= 4.5, k                             # on or off: the cap around both is the same


def test_chrome_is_quiet():
    for theme, t in themes().items():
        for k in ("page", "surface-1", "surface-2", "surface-3", "float", "line", "line-strong", "text", "text-2"):
            assert t[k][1] <= 0.020, f"{theme}: --{k} chroma {t[k][1]} (COL-32)"


def report():   # python -m tests.test_gui_tokens: the numbers for the DESIGN.md colour table
    for theme, t in themes().items():
        for fg, bg, *_ in PAIRS:
            print(f"{theme:6} --{fg:12} on --{bg:12} {wcag(t[fg], t[bg]):5.2f}:1  Lc {apca(t[fg], t[bg]):5.1f}")


if __name__ == "__main__":
    report()
