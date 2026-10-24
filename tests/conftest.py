import base64
import os

os.environ["CITESAFE_NO_DOTENV"] = "1"  # tests never read the developer's .env

import pytest

from src import auth, crypto, llm, memory, resilience, retriever, telemetry, tracing, vetcache


class FakeMemory:
    """Stands in for the hosted Mem0 client; records calls and never touches the network."""

    def __init__(self):
        self.added, self.deleted, self.items = [], [], []

    def add(self, text, **kw):
        self.added.append({"text": text, **kw})
        self.items.append({"memory": text, "metadata": kw.get("metadata"), "created_at": "2026-10-02T10:00:00Z"})
        return {"results": []}

    def get_all(self, **kw):
        return {"results": list(self.items)}

    def delete_all(self, **kw):
        self.deleted.append(kw)
        self.items = []
        return {"message": "ok"}


@pytest.fixture
def fake_memory():
    return memory._client


@pytest.fixture(autouse=True)
def offline_no_ik_token(monkeypatch):
    """Keep the suite offline: never pick up a real IndianKanoon token from st.secrets or the env."""
    monkeypatch.delenv("INDIANKANOON_API_TOKEN", raising=False)
    monkeypatch.delenv("CITESAFE_ADMIN_KEY", raising=False)
    monkeypatch.setenv("CITESAFE_CONCURRENCY", "1")  # order-dependent fakes; parallel tests opt in
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "0")  # cache tests opt in
    monkeypatch.setenv("CITESAFE_PROPOSITION_CACHE", "0")  # likewise the persistent proposition cache
    monkeypatch.setenv("CITESAFE_PACING_S", "0")  # request pacing off by default; pacer tests turn it on
    monkeypatch.delenv("CITESAFE_USER_AGENT", raising=False)
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    import streamlit
    monkeypatch.setattr(streamlit, "secrets", {})  # never read the developer's real secrets.toml
    monkeypatch.setenv("CITESAFE_NO_SHADCN", "1")  # shadcn components are opaque to AppTest; use fallbacks
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setattr(llm, "get_groq_key", lambda: None)  # never pick up the real Groq key
    monkeypatch.setattr(retriever, "get_ik_token", lambda: None)
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-0123456789abcdef0123456789")
    monkeypatch.setenv("ENCRYPTION_KEY", base64.urlsafe_b64encode(bytes(range(32))).decode())
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    monkeypatch.delenv("MEM0_API_KEY", raising=False)
    monkeypatch.delenv("CITESAFE_TRIAL_UNITS", raising=False)
    auth.reset_secret_cache()
    auth.reset_rate_limits()
    crypto.reset_key_cache()
    memory.set_client(FakeMemory())
    retriever.reset_ik_state()
    llm._WINDOW.reset()
    llm._DAY.reset()
    monkeypatch.delenv("GROQ_DAILY_TOKEN_LIMIT", raising=False)
    monkeypatch.delenv("POSTHOG_API_KEY", raising=False)   # the suite never reaches PostHog, whatever a developer's .env holds
    monkeypatch.delenv("POSTHOG_HOST", raising=False)
    telemetry.reset()
    for var in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL", "LANGFUSE_HOST", "LANGFUSE_CAPTURE_CONTENT", "LANGFUSE_SAMPLE_RATE",
                "LANGFUSE_TRACING_ENVIRONMENT"):
        monkeypatch.delenv(var, raising=False)   # the suite never reaches Langfuse, whatever a developer's .env holds
    tracing.reset()
    monkeypatch.delenv("GROQ_TPM", raising=False)
    resilience.reset_daily_limits()
    vetcache.clear()
    yield
    retriever.reset_ik_state()


@pytest.fixture(autouse=True)
def no_real_backoff_sleeps(monkeypatch):
    """Gemini retry backoff (2s, 4s) must never slow the suite; tests can inspect `slept`."""
    slept = []
    monkeypatch.setattr(resilience, "_sleep", slept.append)
    return slept


@pytest.fixture(autouse=True)
def _second_reviewer_agrees(monkeypatch):
    """Offline fakes answer every prompt with one canned JSON, so the second-reviewer call (verifier.confirm_inversion) is stubbed to
    agree; tests of the real function call verifier._confirm_inversion_impl with their own client."""
    from src import verifier
    monkeypatch.setattr(verifier, "confirm_inversion", lambda claim, passage, client=None: True)
