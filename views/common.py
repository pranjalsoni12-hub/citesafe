"""Shared setup for every page: dependencies (injectable for tests), admin gate, brand header."""
import hmac
import os
from pathlib import Path
from typing import Dict

import streamlit as st

from src.llm import get_client
from src.ui_helpers import logo_html

ROOT = Path(__file__).resolve().parent.parent
ADMIN_QUERY_PARAM = "dev"
DEFAULT_ADMIN_KEY = "citesafe_admin_2026"
PAGES: Dict[str, object] = {}  # filled by app.py with the registered st.Page objects


def get_deps() -> dict:
    override = st.session_state.get("test_deps")
    if override is not None:
        return override
    key = (st.session_state.get("gemini_key") or "").strip()
    if key:
        from google import genai
        client = genai.Client(api_key=key)
    else:
        client = get_client()
    return {"client": client, "search_fn": None, "db_path": None, "throttle": 1.0}


def admin_key() -> str:
    """CITESAFE_ADMIN_KEY (st.secrets, then env); falls back to the default key."""
    try:
        v = st.secrets.get("CITESAFE_ADMIN_KEY")
        if v and str(v).strip():
            return str(v).strip()
    except Exception:
        pass
    return os.environ.get("CITESAFE_ADMIN_KEY", "").strip() or DEFAULT_ADMIN_KEY


def config_value(name: str) -> str:
    """A setting from st.secrets, then the environment; '' when unset."""
    try:
        v = st.secrets.get(name)
        if v and str(v).strip():
            return str(v).strip()
    except Exception:
        pass
    return os.environ.get(name, "").strip()


def unlock_admin_from_url() -> None:
    """?dev=<admin key> unlocks the private Admin Lab for this session (obscurity, not authentication).

    Query params are dropped when the user navigates, so the result is remembered in session state.
    """
    supplied = st.query_params.get(ADMIN_QUERY_PARAM)
    if supplied and hmac.compare_digest(str(supplied).encode(), admin_key().encode()):
        st.session_state["admin"] = True


def is_admin() -> bool:
    return bool(st.session_state.get("admin"))


def brand_header() -> None:
    st.markdown(
        f'<div class="cs-nav">{logo_html(ROOT / "assets" / "logo.svg")}'
        '<p class="cs-caption" style="margin:0">Legal Citation Integrity &amp; Precedent Verification</p></div>',
        unsafe_allow_html=True)
