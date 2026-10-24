"""Product / cost telemetry (PostHog). A no-op without POSTHOG_API_KEY; never raises; never carries client content.

Events hold counts and model names only (no prompt, reply, user, run or citation). The distinct id is one constant and person profiles are
off, so no visitor or client is identified. Delivery is synchronous (`sync_mode`, a short timeout): the queued mode showed 0 events in PostHog
(2026-10-24), because nothing flushed it in time.
"""
import atexit
import threading
from typing import Any, Dict, Optional

from src import config

DEFAULT_HOST = "https://us.i.posthog.com"
DISTINCT_ID = "citesafe-api"

_lock = threading.Lock()
_client: Any = None
_built = False


def _build(key: str, host: str):
    from posthog import Posthog
    return Posthog(key, host=host, disable_geoip=True, sync_mode=True, timeout=3)


def reset() -> None:
    """Forget the client (tests, and after the environment changes)."""
    global _client, _built
    with _lock:
        _client, _built = None, False


def configured() -> bool:
    return bool((config.secret("POSTHOG_API_KEY") or "").strip())


def _get() -> Optional[Any]:
    global _client, _built
    with _lock:
        if _built:
            return _client
        _built = True
        key = (config.secret("POSTHOG_API_KEY") or "").strip()
        if not key:
            return None
        try:
            _client = _build(key, (config.secret("POSTHOG_HOST") or "").strip() or DEFAULT_HOST)
            atexit.register(_flush)
        except Exception:
            _client = None
        return _client


def _flush() -> None:
    try:
        if _client is not None:
            _client.shutdown()
    except Exception:
        pass


def capture(event: str, properties: Optional[Dict[str, Any]] = None) -> bool:
    """Send one anonymous event. True when handed to PostHog; False when telemetry is off or failed (never raises)."""
    try:
        client = _get()
        if client is None:
            return False
        client.capture(event, distinct_id=DISTINCT_ID, properties={**(properties or {}), "$process_person_profile": False})
        return True
    except Exception:
        return False
