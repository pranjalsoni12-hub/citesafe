"""Settings from .streamlit/secrets.toml (via st.secrets), then the environment."""
import os
from typing import Optional

_warned = False
_dotenv_loaded = False


def load_dotenv(path: Optional[str] = None) -> None:
    """Load KEY=value lines from the project's .env into os.environ (existing variables win).

    A tiny loader so local runs need no extra dependency; hosts like Railway set real env vars instead.
    """
    global _dotenv_loaded
    if (_dotenv_loaded or os.environ.get("CITESAFE_NO_DOTENV")) and path is None:
        return
    _dotenv_loaded = True
    from pathlib import Path
    f = Path(path) if path else Path(__file__).resolve().parent.parent / ".env"
    try:
        lines = f.read_text().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if key.strip() and key.strip() not in os.environ:
            os.environ[key.strip()] = value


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
