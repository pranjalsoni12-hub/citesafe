"""Vet Citations: the dedicated workspace (same widget as the Home page)."""
import streamlit as st

from views.vetting import render_vetting_widget


def render() -> None:
    st.markdown('<h1 class="cs-headline" style="font-size:2.2rem">Vet Citations</h1>', unsafe_allow_html=True)
    render_vetting_widget()


if __name__ == "__main__":
    render()
