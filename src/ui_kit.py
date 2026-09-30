"""Thin wrappers over streamlit-shadcn-ui with a plain-Streamlit/HTML fallback.

The fallback keeps the app working (and testable: shadcn components render as opaque elements under
AppTest) when the package is missing or CITESAFE_NO_SHADCN=1.
"""
import html
import os
from typing import Optional, Sequence

import streamlit as st

try:  # pragma: no cover - exercised implicitly
    import streamlit_shadcn_ui as _ui
except Exception:  # package missing / incompatible Streamlit
    _ui = None


def shadcn_enabled() -> bool:
    return _ui is not None and os.environ.get("CITESAFE_NO_SHADCN") != "1"


def status_pill(text: str, *, on: Optional[bool] = None, key: Optional[str] = None) -> None:
    """Small connection/status indicator (shadcn badge, or a themed pill)."""
    if shadcn_enabled():
        _ui.badge(text, variant="secondary" if on is not False else "outline", key=key)
        return
    cls = "" if on is None else (" cs-on" if on else " cs-off")
    st.markdown(f'<span class="cs-pill{cls}">{html.escape(text)}</span>', unsafe_allow_html=True)


def metric_card(label: str, value: str, description: str = "", *, key: str) -> None:
    if shadcn_enabled():
        _ui.metric_card(label, value, description=description or None, key=key)
        return
    st.markdown(
        f'<div class="cs-metric"><div class="cs-metric-label">{html.escape(label)}</div>'
        f'<div class="cs-metric-value">{html.escape(value)}</div>'
        f'<div class="cs-muted">{html.escape(description)}</div></div>', unsafe_allow_html=True)


def button(label: str, *, key: str, primary: bool = True, disabled: bool = False,
           help: Optional[str] = None) -> bool:
    if shadcn_enabled():
        return bool(_ui.button(label, key=key, variant="default" if primary else "outline",
                               disabled=disabled, help=help))
    return st.button(label, key=key, type="primary" if primary else "secondary",
                     disabled=disabled, help=help)


def alert(title: str, description: str = "") -> None:
    """Warning-style alert (shadcn destructive alert, or st.warning)."""
    if shadcn_enabled():
        _ui.alert(title, description or None, variant="destructive")
        return
    st.warning(f"{title} - {description}" if description else title, icon="⚠️")


def tabs(options: Sequence[str], *, key: str) -> str:
    """Single-choice tab strip returning the selected option."""
    if shadcn_enabled():
        return _ui.tabs(list(options), value=options[0], key=key)
    return st.radio("Section", list(options), horizontal=True, key=key, label_visibility="collapsed")
