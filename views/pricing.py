"""Pricing: three informational tiers (no payment is collected)."""
import streamlit as st

from src import content, ui_kit
from src.ui_helpers import esc
from views.common import PAGES


def render() -> None:
    st.markdown('<h1 class="cs-headline">Pricing</h1>', unsafe_allow_html=True)
    cols = st.columns(3, gap="medium")
    for col, tier in zip(cols, content.PRICING_TIERS):
        with col:
            feats = "".join(f"<li>{esc(f)}</li>" for f in tier["features"])
            st.markdown(f'<div class="cs-paper"><h3 class="cs-serif">{esc(tier["name"])}</h3>'
                        f'<p class="cs-serif" style="font-size:2rem;margin:.2rem 0">{esc(tier["price"])} '
                        f'<span class="cs-caption">{esc(tier["period"])}</span></p><ul>{feats}</ul></div>',
                        unsafe_allow_html=True)
            if ui_kit.button("Ask about this plan", key=f"tier_{tier['key']}", primary=False):
                st.switch_page(PAGES["contact"])
    st.caption(content.PRICING_NOTE)


if __name__ == "__main__":
    render()
