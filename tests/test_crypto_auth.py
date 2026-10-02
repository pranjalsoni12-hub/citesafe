import base64

import pytest

from src import auth, crypto
from src.auth import AuthError
from src.crypto import CryptoError


def test_roundtrip_and_every_encryption_is_different():
    a, b = crypto.encrypt("brief text", "u|r"), crypto.encrypt("brief text", "u|r")
    assert a != b and a.startswith("v1.") and "brief" not in a
    assert crypto.decrypt(a, "u|r") == crypto.decrypt(b, "u|r") == "brief text"
    assert crypto.decrypt_json(crypto.encrypt_json({"k": ["é", 1]}, "x"), "x") == {"k": ["é", 1]}


def test_wrong_associated_data_tampering_and_wrong_key_all_fail():
    token = crypto.encrypt("secret", "alice|run1")
    with pytest.raises(CryptoError):
        crypto.decrypt(token, "bob|run1")
    with pytest.raises(CryptoError):
        crypto.decrypt(token[:-4] + "AAAA", "alice|run1")
    with pytest.raises(CryptoError):
        crypto.decrypt("not-a-token", "alice|run1")
    crypto._key = bytes(reversed(range(32)))          # a different key
    with pytest.raises(CryptoError):
        crypto.decrypt(token, "alice|run1")


def test_key_formats_and_missing_key_behaviour(monkeypatch):
    raw = bytes(range(32))
    for value in (base64.urlsafe_b64encode(raw).decode(), base64.b64encode(raw).decode(), raw.hex()):
        monkeypatch.setenv("ENCRYPTION_KEY", value)
        crypto.reset_key_cache()
        assert crypto.get_key() == raw
    monkeypatch.setenv("ENCRYPTION_KEY", "too-short")
    crypto.reset_key_cache()
    with pytest.raises(CryptoError):
        crypto.get_key()
    monkeypatch.delenv("ENCRYPTION_KEY")
    monkeypatch.setenv("CITESAFE_ENV", "production")
    crypto.reset_key_cache()
    with pytest.raises(CryptoError):                  # fail closed: never store unencrypted in production
        crypto.encrypt("x", "y")


def test_session_tokens_roundtrip_and_expire(monkeypatch):
    t = auth.mint_session("Alice@Example.test", "Alice")
    assert auth.decode_session(t)["sub"] == "alice@example.test"
    monkeypatch.setattr(auth, "SESSION_DAYS", -1)
    with pytest.raises(AuthError):
        auth.decode_session(auth.mint_session("a@b.co"))


def test_bearer_parsing():
    assert auth.bearer_token("Bearer abc") == "abc"
    for bad in (None, "", "Basic abc", "abc"):
        with pytest.raises(AuthError):
            auth.bearer_token(bad)


def test_admin_list_comes_from_config_with_the_owner_as_default(monkeypatch):
    assert auth.is_admin("PranjalSoni12@gmail.com") and not auth.is_admin("someone@else.test")
    monkeypatch.setenv("ADMIN_EMAILS", "a@x.test, b@x.test")
    assert auth.is_admin("b@x.test") and not auth.is_admin("pranjalsoni12@gmail.com")


def test_google_verification_rejects_unverified_or_foreign_tokens(monkeypatch):
    import google.oauth2.id_token as gid
    good = {"iss": "https://accounts.google.com", "email": "A@b.test", "email_verified": True, "name": "A"}
    monkeypatch.setattr(gid, "verify_oauth2_token", lambda t, r, cid: dict(good))
    assert auth.verify_google_credential("tok") == {"email": "a@b.test", "name": "A"}
    monkeypatch.setattr(gid, "verify_oauth2_token", lambda t, r, cid: {**good, "email_verified": False})
    with pytest.raises(AuthError):
        auth.verify_google_credential("tok")
    monkeypatch.setattr(gid, "verify_oauth2_token", lambda t, r, cid: {**good, "iss": "evil.example"})
    with pytest.raises(AuthError):
        auth.verify_google_credential("tok")

    def boom(*a):
        raise ValueError("bad signature")
    monkeypatch.setattr(gid, "verify_oauth2_token", boom)
    with pytest.raises(AuthError):
        auth.verify_google_credential("tok")
    monkeypatch.delenv("GOOGLE_CLIENT_ID")
    with pytest.raises(AuthError):
        auth.verify_google_credential("tok")
