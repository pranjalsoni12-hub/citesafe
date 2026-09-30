import json

import pytest

from src import extractor
from src.resilience import APIUnavailable
from src.extractor import (
    extract_citations,
    extract_citations_with_fallback,
    gemini_extract_citations,
    is_reported_format,
)

KEYS = {"id", "raw_text", "case_name", "reporter", "year", "court", "claimed_holding"}


@pytest.mark.parametrize("text,raw,year,court", [
    ("Held in State of Maharashtra v. Ram Kumar, (2010) 5 SCC 100, that bail is a right.",
     "(2010) 5 SCC 100", 2010, "Supreme Court of India"),
    ("See Ram Lal v. State of Bihar, AIR 1973 SC 1461, on evidence.",
     "AIR 1973 SC 1461", 1973, "Supreme Court of India"),
    ("See Ram Lal v. State of Delhi, AIR 2005 Del 12, on evidence.",
     "AIR 2005 Del 12", 2005, "Delhi High Court"),
    ("Kesavananda Bharati v. State of Kerala [1973] Supp. 1 SCR 1 laid down the doctrine.",
     "[1973] Supp. 1 SCR 1", 1973, "Supreme Court of India"),
    ("Sharma v. Union of India, (1995) 2 SCR 10 is relevant.",
     "(1995) 2 SCR 10", 1995, "Supreme Court of India"),
    ("Mehta v. Singh, 2023 SCC OnLine Del 45 held so.",
     "2023 SCC OnLine Del 45", 2023, "Delhi High Court"),
    ("Mehta v. Singh, 2023:DHC:1234 held so.",
     "2023:DHC:1234", 2023, "Delhi High Court"),
    ("Mehta v. Singh, 2023 DHC 456 held so.",
     "2023 DHC 456", 2023, "Delhi High Court"),
    ("Rao v. Gupta, ILR (1990) 2 Kar 100 held so.",
     "ILR (1990) 2 Kar 100", 1990, "Karnataka High Court"),
    ("Rao v. Gupta, (2020) ILR 1 Delhi 5 held so.",
     "(2020) ILR 1 Delhi 5", 2020, "Delhi High Court"),
    ("Anil Kumar v. Union of India, 2024 INSC 123 held so.",
     "2024 INSC 123", 2024, "Supreme Court of India"),
])
def test_reporter_formats(text, raw, year, court):
    cites = extract_citations(text)
    assert len(cites) == 1
    c = cites[0]
    assert set(c) == KEYS
    assert c["raw_text"] == raw and c["reporter"] == raw
    assert c["year"] == year
    assert c["court"] == court
    assert " v. " in c["case_name"]


def test_case_name_and_holding():
    text = ("In State of Maharashtra vs. Ram Kumar, (2010) 5 SCC 100, "
            "the Supreme Court held that bail is a right. Unrelated sentence.")
    c = extract_citations(text)[0]
    assert c["case_name"] == "State of Maharashtra v. Ram Kumar"
    assert "bail is a right" in c["claimed_holding"]
    assert "5 SCC" not in c["claimed_holding"]
    assert "Unrelated" not in c["claimed_holding"]


def test_holding_uses_previous_sentence_when_citation_sentence_is_bare():
    text = ("The right to privacy is a fundamental right under Article 21. "
            "K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1.")
    c = extract_citations(text)[0]
    assert c["case_name"] == "K.S. Puttaswamy v. Union of India"
    assert "right to privacy" in c["claimed_holding"]


def test_v_dot_and_ltd_do_not_end_sentence():
    text = "Tata Motors Ltd. v. Union of India, (2015) 3 SCC 200 held that duty is payable."
    c = extract_citations(text)[0]
    assert c["case_name"] == "Tata Motors Ltd. v. Union of India"
    assert "duty is payable" in c["claimed_holding"]


def test_multiple_citations_ids_and_order():
    text = ("A Corp v. B Corp, (2001) 1 SCC 1 held X. "
            "C Man v. D Man, AIR 2002 SC 2 held Y.")
    cites = extract_citations(text)
    assert [c["id"] for c in cites] == ["c1", "c2"]
    assert [c["year"] for c in cites] == [2001, 2002]
    assert "held X" in cites[0]["claimed_holding"]
    assert "held Y" in cites[1]["claimed_holding"]


def test_parallel_citation_inherits_case_name():
    text = "Ram Lal v. State of Bihar, (2010) 5 SCC 100 : AIR 2010 SC 500 held so."
    cites = extract_citations(text)
    assert [c["case_name"] for c in cites] == ["Ram Lal v. State of Bihar"] * 2


def test_missing_case_name_is_empty_string():
    c = extract_citations("As reported in (2010) 5 SCC 100 the rule holds.")[0]
    assert c["case_name"] == ""


def test_no_citations():
    assert extract_citations("The court considered the matter carefully.") == []
    assert extract_citations("") == []


def test_is_reported_format():
    assert is_reported_format("(2010) 5 SCC 100")
    assert is_reported_format("2024 INSC 123")
    assert not is_reported_format("Civil Suit 45 of 2019")
    assert not is_reported_format(None)


# ---- Gemini fallback (fake client; no network) ----

class _FakeModels:
    def __init__(self, payload=None, exc=None):
        self.payload, self.exc, self.calls = payload, exc, 0

    def generate_content(self, **kwargs):
        self.calls += 1
        if self.exc:
            raise self.exc
        return type("R", (), {"text": self.payload})()


class _FakeClient:
    def __init__(self, payload=None, exc=None):
        self.models = _FakeModels(payload, exc)


NARRATIVE = "The Supreme Court in Vishaka vs State of Rajasthan (1997) laid down guidelines."


def test_gemini_parses_and_validates():
    payload = json.dumps([{
        "raw_text": "Vishaka vs State of Rajasthan (1997)", "case_name": "Vishaka v. State of Rajasthan",
        "reporter": None, "year": 1997, "court": "Supreme Court of India",
        "claimed_holding": "laid down guidelines",
    }])
    out = gemini_extract_citations(NARRATIVE, client=_FakeClient(payload))
    assert len(out) == 1 and set(out[0]) == KEYS
    assert out[0]["id"] == "c1"
    assert out[0]["reporter"] == "Vishaka vs State of Rajasthan (1997)"


def test_gemini_drops_citations_not_in_text():
    payload = json.dumps([{
        "raw_text": "(2099) 9 SCC 999", "case_name": "Fake v. Case",
        "claimed_holding": "x",
    }])
    assert gemini_extract_citations(NARRATIVE, client=_FakeClient(payload)) == []


@pytest.mark.parametrize("client", [
    _FakeClient("not json"),
    _FakeClient('[{"case_name": 1}]'),
    _FakeClient(exc=RuntimeError("quota")),
])
def test_gemini_failures_retry_then_raise_api_unavailable(client, no_real_backoff_sleeps):
    with pytest.raises(APIUnavailable):
        gemini_extract_citations(NARRATIVE, client=client)
    assert client.models.calls == 3 and no_real_backoff_sleeps == [2, 4]


def test_gemini_extraction_recovers_after_a_transient_error(no_real_backoff_sleeps):
    payload = json.dumps([{"raw_text": "Vishaka vs State of Rajasthan (1997)",
                           "case_name": "Vishaka v. State of Rajasthan", "claimed_holding": "guidelines"}])

    class Once:
        def __init__(self):
            self.calls, self.models = 0, self

        def generate_content(self, **kw):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("429")
            return type("R", (), {"text": payload})()

    out = gemini_extract_citations(NARRATIVE, client=Once())
    assert len(out) == 1 and no_real_backoff_sleeps == [2]


def test_gemini_without_api_key_returns_empty(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert gemini_extract_citations(NARRATIVE) == []


def test_fallback_only_when_regex_finds_nothing():
    client = _FakeClient("[]")
    assert extract_citations_with_fallback("Ram v. State, (2010) 5 SCC 100 held so.", client)
    assert client.models.calls == 0
    assert extract_citations_with_fallback(NARRATIVE, client) == []
    assert client.models.calls == 1
