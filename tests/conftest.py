import pytest

from src import resilience, retriever


@pytest.fixture(autouse=True)
def offline_no_ik_token(monkeypatch):
    """Keep the suite offline: never pick up a real IndianKanoon token from st.secrets or the env."""
    monkeypatch.delenv("INDIANKANOON_API_TOKEN", raising=False)
    monkeypatch.delenv("CITESAFE_ADMIN_KEY", raising=False)
    monkeypatch.setenv("CITESAFE_NO_SHADCN", "1")  # shadcn components are opaque to AppTest; use fallbacks
    monkeypatch.setattr(retriever, "get_ik_token", lambda: None)
    retriever.reset_ik_state()
    yield
    retriever.reset_ik_state()


@pytest.fixture(autouse=True)
def no_real_backoff_sleeps(monkeypatch):
    """Gemini retry backoff (2s, 4s) must never slow the suite; tests can inspect `slept`."""
    slept = []
    monkeypatch.setattr(resilience, "_sleep", slept.append)
    return slept
