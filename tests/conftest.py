import pytest

from src import llm, resilience, retriever, vetcache


@pytest.fixture(autouse=True)
def offline_no_ik_token(monkeypatch):
    """Keep the suite offline: never pick up a real IndianKanoon token from st.secrets or the env."""
    monkeypatch.delenv("INDIANKANOON_API_TOKEN", raising=False)
    monkeypatch.delenv("CITESAFE_ADMIN_KEY", raising=False)
    monkeypatch.setenv("CITESAFE_CONCURRENCY", "1")  # order-dependent fakes; parallel tests opt in
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "0")  # cache tests opt in
    monkeypatch.setenv("CITESAFE_PACING_S", "0")  # request pacing off by default; pacer tests turn it on
    monkeypatch.delenv("CITESAFE_USER_AGENT", raising=False)
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    monkeypatch.setenv("CITESAFE_NO_SHADCN", "1")  # shadcn components are opaque to AppTest; use fallbacks
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setattr(llm, "get_groq_key", lambda: None)  # never pick up the real Groq key
    monkeypatch.setattr(retriever, "get_ik_token", lambda: None)
    retriever.reset_ik_state()
    llm._WINDOW.reset()
    vetcache.clear()
    yield
    retriever.reset_ik_state()


@pytest.fixture(autouse=True)
def no_real_backoff_sleeps(monkeypatch):
    """Gemini retry backoff (2s, 4s) must never slow the suite; tests can inspect `slept`."""
    slept = []
    monkeypatch.setattr(resilience, "_sleep", slept.append)
    return slept
