"""Settings from .streamlit/secrets.toml (via st.secrets), then the environment."""
import os
from typing import Optional

_warned = False


def secret(name: str) -> Optional[str]:
    """`name` from st.secrets, then os.environ; None if unset.

    A secrets file that exists but cannot be parsed (e.g. an unquoted value) silently hides EVERY secret in it,
    so that case prints one content-free warning instead of failing quietly.
    """
    global _warned
    try:
        import streamlit as st
        v = st.secrets.get(name)
        if v and str(v).strip():
            return str(v).strip()
    except Exception as e:  # no secrets file / not running under streamlit / unparseable file
        if "parsing secrets" in str(e).lower() and not _warned:
            _warned = True
            print("[config] .streamlit/secrets.toml could not be parsed, so its settings are being ignored "
                  "(check that every value is quoted, e.g. KEY = \"value\").", flush=True)
    return os.environ.get(name, "").strip() or None
