"""About: who built CiteSafe and the privacy guarantee."""
import streamlit as st

from src import content
from src.ui_helpers import esc


def render() -> None:
    st.markdown(f'<h1 class="cs-headline">{esc(content.ABOUT_HEADLINE)}</h1>', unsafe_allow_html=True)
    left, right = st.columns(2, gap="large")
    for col, card in ((left, content.ABOUT_LITIGATOR), (right, content.ABOUT_PRIVACY)):
        with col:
            st.markdown(f'<div class="cs-paper"><h3 class="cs-serif">{esc(card["title"])}</h3>'
                        f'<p>{esc(card["text"])}</p></div>', unsafe_allow_html=True)


if __name__ == "__main__":
    render()
