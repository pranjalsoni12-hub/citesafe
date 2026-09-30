import re

from src.style import GAZETTE_CSS, SANS, SERIF, TOKENS


def test_palette_tokens_from_the_spec():
    assert TOKENS["bg"] == "#F4F0E8" and TOKENS["surface"] == "#FDFBF7"
    assert TOKENS["ink"] == "#1A1815" and TOKENS["caption"] == "#5C554E"
    assert TOKENS["border"] == "rgba(44, 36, 26, 0.14)"
    for value in (TOKENS["bg"], TOKENS["surface"], TOKENS["ink"], TOKENS["caption"]):
        assert value in GAZETTE_CSS


def test_card_borders_and_masthead_rules():
    assert "1px solid rgba(44, 36, 26, 0.14)" in GAZETTE_CSS
    assert "border-top: 3px double rgba(44, 36, 26, 0.25)" in GAZETTE_CSS
    assert "border-bottom: 1px solid rgba(44, 36, 26, 0.25)" in GAZETTE_CSS


def test_verdict_colours_left_borders_and_badges():
    css = GAZETTE_CSS
    for cls, bar, bg in (("green", "#1E5E3A", "#EEF7F1"), ("orange", "#A25700", "#FEF7E8"),
                         ("red", "#8B1E1E", "#FDF1F1")):
        assert re.search(rf"\.cs-verdict-{cls} \{{ border-left-color: {bar};", css)
        assert re.search(rf"\.cs-{cls} \{{ background: {bg};", css)


def test_typography():
    assert "Playfair Display" in SERIF and "Newsreader" in SERIF and "Georgia" in SERIF
    assert "Inter" in SANS and "system-ui" in SANS
    assert "fonts.googleapis.com" in GAZETTE_CSS and "Playfair+Display" in GAZETTE_CSS
    assert f"font-family: {SERIF}" in GAZETTE_CSS


def test_motion_paper_reveal_and_hover_lift():
    css = GAZETTE_CSS
    assert "@keyframes paperReveal" in css
    assert "from { opacity: 0; transform: translateY(6px); }" in css
    assert "to { opacity: 1; transform: translateY(0); }" in css
    assert "animation: paperReveal 0.35s ease-out" in css
    assert "transition: transform 0.15s ease, box-shadow 0.15s ease" in css
    assert "translateY(-2px)" in css and "box-shadow: 0 4px 12px rgba(44, 36, 26, 0.08)" in css
    assert "prefers-reduced-motion: reduce" in css


def test_shadcn_variables_follow_the_palette():
    assert "--background: #F4F0E8" in GAZETTE_CSS and "--card: #FDFBF7" in GAZETTE_CSS
    assert "--foreground: #1A1815" in GAZETTE_CSS and "--muted-foreground: #5C554E" in GAZETTE_CSS
