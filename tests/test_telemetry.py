"""PostHog telemetry: a no-op without a key, never a failure, and never any client content (prompts, replies, users)."""
import pytest

from src import llm, telemetry
from tests.test_llm_groq import FakeOpenAI


class Spy:
    def __init__(self, fail=False):
        self.events, self.fail = [], fail

    def capture(self, event, **kw):
        if self.fail:
            raise RuntimeError("posthog down")
        self.events.append((event, kw))


@pytest.fixture
def spy(monkeypatch):
    s = Spy()
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    monkeypatch.setattr(telemetry, "_build", lambda key, host: s)
    telemetry.reset()
    return s


def test_without_a_key_nothing_is_built_or_sent(monkeypatch):
    built = []
    monkeypatch.delenv("POSTHOG_API_KEY", raising=False)
    monkeypatch.setattr(telemetry, "_build", lambda key, host: built.append(1))
    telemetry.reset()
    assert telemetry.capture("api_call_made", {"model": "m"}) is False and built == []


def test_a_key_forwards_the_event_anonymously(spy):
    assert telemetry.capture("api_call_made", {"model": "m", "total_tokens": 5}) is True
    (event, kw), = spy.events
    assert event == "api_call_made" and kw["distinct_id"] == "citesafe-api"
    assert kw["properties"] == {"model": "m", "total_tokens": 5, "$process_person_profile": False}


def test_the_host_comes_from_the_environment(monkeypatch):
    seen = []
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    monkeypatch.setenv("POSTHOG_HOST", "https://eu.i.posthog.com")
    monkeypatch.setattr(telemetry, "_build", lambda key, host: (seen.append((key, host)), Spy())[1])
    telemetry.reset()
    telemetry.capture("x", {})
    assert seen == [("phc_test", "https://eu.i.posthog.com")]


def test_a_failing_client_never_propagates(monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    monkeypatch.setattr(telemetry, "_build", lambda key, host: Spy(fail=True))
    telemetry.reset()
    assert telemetry.capture("x", {}) is False
    monkeypatch.setattr(telemetry, "_build", lambda key, host: (_ for _ in ()).throw(RuntimeError("no network")))
    telemetry.reset()
    assert telemetry.capture("x", {}) is False


# ---------- the Groq call ----------

class Usage:
    prompt_tokens, completion_tokens, total_tokens = 120, 30, 150


def _client(reply='{"a": 1}', usage=None, error=None):
    fake = FakeOpenAI(error or reply)
    if usage is not None:
        real = fake.create

        def create(**kw):
            r = real(**kw)
            r.usage = usage
            return r
        fake.create = create
    return llm.OpenAICompatClient("k", openai_client=fake)


def test_a_successful_groq_call_reports_its_token_usage_and_nothing_else(spy, capsys):
    _client(usage=Usage()).models.generate_content(model="openai/gpt-oss-20b", contents="SECRET CLIENT PARAGRAPH", config={})
    (event, kw), = spy.events
    assert event == "$ai_generation"   # PostHog's LLM-analytics event
    assert kw["properties"] == {"$ai_provider": "groq", "$ai_model": "openai/gpt-oss-20b", "$ai_input_tokens": 120, "$ai_output_tokens": 30,
                                "$ai_total_tokens": 150, "$process_person_profile": False}
    assert "SECRET" not in repr(spy.events) and kw["distinct_id"] == "citesafe-api"
    assert "[Telemetry] Sent $ai_generation (150 tokens)" in capsys.readouterr().out


def test_usage_the_provider_did_not_report_is_omitted_not_guessed(spy):
    _client().models.generate_content(model="m", contents="p", config={})
    (_, kw), = spy.events
    assert kw["properties"] == {"$ai_provider": "groq", "$ai_model": "m", "$process_person_profile": False}


def test_without_a_key_the_log_says_it_was_skipped(monkeypatch, capsys):
    monkeypatch.delenv("POSTHOG_API_KEY", raising=False)
    telemetry.reset()
    _client(usage=Usage()).models.generate_content(model="m", contents="p", config={})
    assert "[Telemetry] Skipped (no key)" in capsys.readouterr().out


def test_events_are_delivered_synchronously(monkeypatch):
    seen = {}

    class Fake:
        def __init__(self, key, **kw):
            seen.update(kw)
    import posthog
    monkeypatch.setattr(posthog, "Posthog", Fake)
    telemetry._build("phc_test", "https://us.i.posthog.com")
    assert seen.get("sync_mode") is True and seen.get("disable_geoip") is True


def test_a_failed_call_emits_no_event(spy):
    with pytest.raises(Exception):
        _client(error=ValueError("boom")).models.generate_content(model="m", contents="p", config={})
    assert spy.events == []


def test_the_model_call_still_succeeds_when_telemetry_fails(monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    monkeypatch.setattr(telemetry, "_build", lambda key, host: Spy(fail=True))
    telemetry.reset()
    assert _client(usage=Usage()).models.generate_content(model="m", contents="p", config={}).text == '{"a": 1}'
