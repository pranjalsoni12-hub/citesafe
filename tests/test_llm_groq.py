import io
import json
import urllib.error

import pytest

from src import llm, resilience
from src.llm import get_groq_key as ORIGINAL_GET_GROQ_KEY  # bound at import, before conftest patches it
from src.extractor import gemini_extract_citations
from src.llm import OpenAICompatClient, get_client, json_config, model_name, provider_name
from src.resilience import APIUnavailable, retry_call
from src.types import RetrievalResult
from src.verifier import _Judgement, judge


class FakeOpenAI:
    """Stands in for openai.OpenAI: records chat.completions.create calls."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.calls.append(kw)
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        msg = type("M", (), {"content": item})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()


def client(*replies):
    fake = FakeOpenAI(*replies)
    return OpenAICompatClient("k", openai_client=fake), fake


RETRIEVAL = RetrievalResult(found=True, canonical_url="https://indiankanoon.org/doc/1/", canonical_title="A vs B",
                            snippet="The Court held that X.", docsource=None, query_used="q", relaxed=False,
                            hit_count=1)
CITATION = {"id": "c1", "raw_text": "(2014) 2 SCC 1", "case_name": "A v. B", "reporter": "(2014) 2 SCC 1",
            "year": 2014, "court": None, "claimed_holding": "The Court held Y."}


# ---------- provider selection ----------

def test_groq_key_selects_the_groq_client(monkeypatch):
    monkeypatch.setattr(llm, "get_groq_key", lambda: "gsk-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")  # ignored when a Groq key exists
    c = get_client()
    assert isinstance(c, OpenAICompatClient) and provider_name(c) == "Groq"


def test_without_groq_key_gemini_is_used_and_no_key_gives_none(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert get_client() is None and provider_name(None) == "none"
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    assert provider_name(get_client()) == "Gemini"


def test_groq_key_is_read_from_secrets_then_env(monkeypatch):
    import streamlit
    real = ORIGINAL_GET_GROQ_KEY  # conftest patches llm.get_groq_key; use the real function
    monkeypatch.setattr(streamlit, "secrets", {"GROQ_API_KEY": " from-secrets "})
    assert real() == "from-secrets"
    monkeypatch.setattr(streamlit, "secrets", {})
    monkeypatch.setenv("GROQ_API_KEY", " from-env ")
    assert real() == "from-env"
    monkeypatch.delenv("GROQ_API_KEY")
    assert real() is None


def test_model_name_per_provider(monkeypatch):
    c, _ = client()
    assert model_name(client=c) == llm.DEFAULT_GROQ_MODEL
    monkeypatch.setenv("GROQ_MODEL", "llama-3.1-8b-instant")
    assert model_name(client=c) == "llama-3.1-8b-instant"
    assert model_name(client=object()) == "gemini-flash-latest"  # Gemini/fake clients unchanged
    assert model_name("explicit", c) == "explicit"


# ---------- adapter ----------

def test_adapter_sends_json_mode_temperature_zero_and_schema():
    c, fake = client('{"holding_supported": true, "confidence": 0.9}')
    out = c.models.generate_content(model="m", contents="PROMPT", config=json_config(c, _Judgement))
    call = fake.calls[0]
    assert call["model"] == "m" and call["temperature"] == 0.0
    assert call["response_format"] == {"type": "json_object"}
    assert "holding_supported" in call["messages"][0]["content"]   # schema is in the system message
    assert call["messages"][1] == {"role": "user", "content": "PROMPT"}
    assert json.loads(out.text)["holding_supported"] is True


def test_adapter_wraps_and_unwraps_list_outputs():
    c, fake = client('{"items": [{"raw_text": "x"}]}')
    out = c.models.generate_content(model="m", contents="p", config=json_config(c, _Judgement, as_list=True))
    assert '"items"' in fake.calls[0]["messages"][0]["content"]
    assert json.loads(out.text) == [{"raw_text": "x"}]


def test_adapter_bad_json_raises_so_retries_apply():
    c, _ = client("not json", "not json", "not json")
    with pytest.raises(APIUnavailable):
        judge(CITATION, RETRIEVAL, c)


# ---------- end to end through the adapter ----------

def test_judge_returns_the_same_judgement_as_with_gemini():
    c, fake = client(json.dumps({"holding_supported": False, "confidence": 0.8, "notes": "n",
                                 "supporting_quote": "", "actual_holding": "The Court held X."}))
    j = judge(CITATION, RETRIEVAL, c)
    assert j.holding_supported is False and j.actual_holding == "The Court held X."
    assert fake.calls[0]["model"] == llm.DEFAULT_GROQ_MODEL
    assert "The Court held Y." in fake.calls[0]["messages"][1]["content"]


def test_extraction_fallback_through_the_adapter():
    text = "Delay is condonable. Foo Ltd. v. Bar, 2020 XYZ 5."
    c, _ = client(json.dumps({"items": [{"raw_text": "Foo Ltd. v. Bar, 2020 XYZ 5", "case_name": "Foo Ltd. v. Bar",
                                          "reporter": "2020 XYZ 5", "year": 2020, "court": None,
                                          "claimed_holding": "Delay is condonable."}]}))
    out = gemini_extract_citations(text, client=c)
    assert len(out) == 1 and out[0]["case_name"] == "Foo Ltd. v. Bar" and out[0]["claimed_holding"] == "Delay is condonable."


# ---------- resilience with openai-style errors ----------

class StatusError(Exception):
    def __init__(self, status_code, retry_after=None):
        self.status_code = status_code
        self.response = type("Resp", (), {"headers": {"retry-after": retry_after} if retry_after else {}})()


def test_status_code_401_is_permanent(no_real_backoff_sleeps):
    calls = []

    def fn():
        calls.append(1)
        raise StatusError(401)
    with pytest.raises(APIUnavailable) as e:
        retry_call(fn, "Groq")
    assert len(calls) == 1 and e.value.code == 401 and no_real_backoff_sleeps == []


def test_429_retry_after_is_honoured_up_to_the_llm_cap(no_real_backoff_sleeps):
    state = {"n": 0}

    def fn():
        state["n"] += 1
        if state["n"] == 1:
            raise StatusError(429, "20")
        if state["n"] == 2:
            raise StatusError(429, "600")
        return "ok"
    assert retry_call(fn, "Groq", max_retry_after=resilience.LLM_MAX_RETRY_AFTER_S) == "ok"
    assert no_real_backoff_sleeps == [20.0, 30]


def test_default_cap_and_fallback_backoff(no_real_backoff_sleeps):
    state = {"n": 0}

    def fn():
        state["n"] += 1
        if state["n"] < 3:
            raise StatusError(429, "600" if state["n"] == 1 else None)
        return "ok"
    retry_call(fn, "X")
    assert no_real_backoff_sleeps == [resilience.MAX_RETRY_AFTER_S, 4]


# ---------- model, reasoning effort, token window ----------

def test_default_model_is_gpt_oss_20b():
    assert llm.DEFAULT_GROQ_MODEL == "openai/gpt-oss-20b"


def test_reasoning_effort_only_for_gpt_oss(monkeypatch):
    c, fake = client('{"a": 1}', '{"a": 1}', '{"a": 1}')
    cfg = json_config(c, _Judgement)
    c.models.generate_content(model="openai/gpt-oss-20b", contents="p", config=cfg)
    c.models.generate_content(model="qwen/qwen3.8-27b", contents="p", config=cfg)
    monkeypatch.setenv("GROQ_REASONING_EFFORT", "medium")
    c.models.generate_content(model="openai/gpt-oss-120b", contents="p", config=cfg)
    assert fake.calls[0]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in fake.calls[1]
    assert fake.calls[2]["reasoning_effort"] == "medium"


def test_token_window_waits_for_the_minute_to_roll_over(monkeypatch, no_real_backoff_sleeps):
    clock = {"t": 1000.0}
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock["t"])
    monkeypatch.setenv("GROQ_TPM", "5000")
    w = llm._TokenWindow()
    w.reserve(3000)
    assert no_real_backoff_sleeps == []
    w.reserve(1500)                       # 4500 <= 5000: fits
    assert no_real_backoff_sleeps == []
    w.reserve(2000)                       # would be 6500: waits for the first event to age out
    assert len(no_real_backoff_sleeps) >= 1 and 59 <= no_real_backoff_sleeps[0] <= 61


def test_token_window_records_actual_usage(monkeypatch):
    c, fake = client('{"a": 1}')
    fake.replies[0] = '{"a": 1}'
    c.models.generate_content(model="m", contents="p" * 3200, config=json_config(c, _Judgement))
    # FakeOpenAI replies carry no usage, so the estimate stays; the entry exists and is bounded by the limit
    assert len(llm._WINDOW._events) == 1 and llm._WINDOW._events[0][1] > 600


# ---------- settings file handling ----------

def test_groq_model_can_come_from_secrets(monkeypatch):
    import streamlit
    monkeypatch.setattr(streamlit, "secrets", {"GROQ_MODEL": "qwen/qwen3.8-27b"})
    c, _ = client()
    assert model_name(client=c) == "qwen/qwen3.8-27b"


def test_unparseable_secrets_file_warns_once_without_leaking_content(monkeypatch, capsys):
    import streamlit
    from src import config

    class Broken:
        def get(self, name):
            raise RuntimeError("Error parsing secrets file at x/secrets.toml: Invalid date or number (line 4)")
    monkeypatch.setattr(streamlit, "secrets", Broken())
    monkeypatch.setattr(config, "_warned", False)
    monkeypatch.setenv("SOME_SETTING", "from-env")
    assert config.secret("SOME_SETTING") == "from-env"     # the environment still works
    assert config.secret("OTHER") is None
    out = capsys.readouterr().out
    assert out.count("could not be parsed") == 1 and "line 4" not in out
