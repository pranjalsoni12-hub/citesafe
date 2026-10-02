"""AES-256-GCM encryption for data at rest (briefs, results). Key: ENCRYPTION_KEY (32 bytes, base64 or hex).

Every value gets a fresh random 96-bit nonce, and `aad` (associated data) is authenticated but not stored:
callers pass "user_email|run_id", so a ciphertext copied onto another user's or another run's row fails to
decrypt. Format: "v1." + base64url(nonce || ciphertext+tag).
"""
import base64
import binascii
import json
import os
from typing import Any, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src import config

PREFIX = "v1."
_key: Optional[bytes] = None
_warned = False


class CryptoError(Exception):
    """Encryption is unavailable or a value cannot be decrypted. Messages never contain plaintext."""


def _parse_key(raw: str) -> bytes:
    raw = raw.strip()
    for decode in (lambda r: base64.urlsafe_b64decode(r + "=" * (-len(r) % 4)), bytes.fromhex):
        try:
            key = decode(raw)
        except (binascii.Error, ValueError):
            continue
        if len(key) == 32:
            return key
    raise CryptoError("ENCRYPTION_KEY must be 32 bytes, base64 or hex encoded.")


def get_key() -> bytes:
    global _key, _warned
    if _key is not None:
        return _key
    raw = config.secret("ENCRYPTION_KEY")
    if raw:
        _key = _parse_key(raw)
        return _key
    if os.environ.get("CITESAFE_ENV", "").lower() == "production":
        raise CryptoError("ENCRYPTION_KEY is not set; refusing to store data unencrypted.")
    if not _warned:
        _warned = True
        print("[crypto] ENCRYPTION_KEY not set: using a temporary key (stored data will be unreadable after "
              "a restart). Set ENCRYPTION_KEY for anything but local testing.", flush=True)
    _key = AESGCM.generate_key(256)
    return _key


def reset_key_cache() -> None:
    global _key, _warned
    _key, _warned = None, False


def encrypt(plaintext: str, aad: str) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(get_key()).encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
    return PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt(token: str, aad: str) -> str:
    if not token or not token.startswith(PREFIX):
        raise CryptoError("Unrecognised ciphertext format.")
    try:
        blob = base64.urlsafe_b64decode(token[len(PREFIX):] + "=" * (-len(token[len(PREFIX):]) % 4))
        return AESGCM(get_key()).decrypt(blob[:12], blob[12:], aad.encode("utf-8")).decode("utf-8")
    except (InvalidTag, binascii.Error, ValueError):
        raise CryptoError("Could not decrypt (wrong key, tampered data, or row belongs to someone else).") from None


def encrypt_json(value: Any, aad: str) -> str:
    return encrypt(json.dumps(value, ensure_ascii=False), aad)


def decrypt_json(token: str, aad: str) -> Any:
    return json.loads(decrypt(token, aad))
