"""Authentication: Google ID-token verification, our own session JWTs, admin check, simple rate limiting.

Flow: browser gets a Google ID token -> POST /api/auth/google -> we verify it with Google's public keys
(audience = GOOGLE_CLIENT_ID, issuer, expiry, email_verified) -> we issue a session JWT (HS256, 7 days) that
the browser sends as `Authorization: Bearer`. The admin is whoever holds a *verified* Google email listed in
ADMIN_EMAILS; typing that email anywhere proves nothing.
"""
import os
import secrets as _secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Callable, Deque, Dict, Optional, Set

import jwt

from src import config

SESSION_DAYS = 7
ISSUER = "citesafe"
DEFAULT_ADMINS = "pranjalsoni12@gmail.com"


class AuthError(Exception):
    """Authentication failed. The message is safe to show the user."""


@dataclass
class User:
    email: str
    name: Optional[str]
    is_admin: bool
    units_total: int
    units_used: int

    @property
    def units_left(self) -> Optional[int]:
        """None means unlimited (admin)."""
        return None if self.is_admin else max(0, self.units_total - self.units_used)


# ---------- configuration ----------

_session_secret: Optional[str] = None


def session_secret() -> str:
    global _session_secret
    if _session_secret is None:
        raw = config.secret("SESSION_SECRET")
        if raw:
            _session_secret = raw
        elif os.environ.get("CITESAFE_ENV", "").lower() == "production":
            raise AuthError("SESSION_SECRET is not configured.")
        else:
            print("[auth] SESSION_SECRET not set: using a temporary secret (sessions end on restart).", flush=True)
            _session_secret = _secrets.token_urlsafe(48)
    return _session_secret


def reset_secret_cache() -> None:
    global _session_secret
    _session_secret = None


def admin_emails() -> Set[str]:
    raw = config.secret("ADMIN_EMAILS") or DEFAULT_ADMINS
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_admin(email: str) -> bool:
    return email.strip().lower() in admin_emails()


# ---------- Google ----------

def verify_google_credential(credential: str) -> Dict[str, object]:
    """Verify a Google ID token and return {email, name}. Raises AuthError."""
    client_id = config.secret("GOOGLE_CLIENT_ID")
    if not client_id:
        raise AuthError("Google sign-in is not configured on the server.")
    try:
        from google.auth.transport import requests as g_requests
        from google.oauth2 import id_token
        info = id_token.verify_oauth2_token(credential, g_requests.Request(), client_id)
    except Exception:
        raise AuthError("Could not verify your Google sign-in. Please try again.") from None
    if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise AuthError("Could not verify your Google sign-in.")
    if not info.get("email") or not info.get("email_verified"):
        raise AuthError("Your Google email address is not verified.")
    return {"email": str(info["email"]).lower(), "name": info.get("name")}


# ---------- session tokens ----------

def mint_session(email: str, name: Optional[str] = None) -> str:
    now = int(time.time())
    return jwt.encode({"sub": email.strip().lower(), "name": name, "iss": ISSUER, "iat": now,
                       "exp": now + SESSION_DAYS * 86400, "jti": _secrets.token_hex(8)},
                      session_secret(), algorithm="HS256")


def decode_session(token: str) -> Dict[str, object]:
    try:
        return jwt.decode(token, session_secret(), algorithms=["HS256"], issuer=ISSUER,
                          options={"require": ["exp", "sub", "iss"]})
    except jwt.PyJWTError:
        raise AuthError("Your session has expired. Please sign in again.") from None


def bearer_token(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Sign in to continue.")
    return authorization[7:].strip()


# ---------- rate limiting (in-memory, per process) ----------

_hits: Dict[str, Deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def rate_limited(key: str, limit: int, window_s: float, now: Optional[Callable[[], float]] = None) -> bool:
    """True if `key` already used `limit` calls in the last `window_s` seconds (otherwise records this call)."""
    t = (now or time.monotonic)()
    with _lock:
        q = _hits[key]
        while q and t - q[0] > window_s:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(t)
        return False


def reset_rate_limits() -> None:
    with _lock:
        _hits.clear()
