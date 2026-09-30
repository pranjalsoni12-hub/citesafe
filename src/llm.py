"""Shared Gemini client helpers (free tier; key from environment)."""
import os
from typing import Optional


def get_client():
    """Return a genai client, or None when no API key is configured."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        return None
    from google import genai
    return genai.Client(api_key=key)


def model_name(override: Optional[str] = None) -> str:
    return override or os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
