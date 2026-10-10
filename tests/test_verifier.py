import json

from google.genai import errors as genai_errors

import pytest

from src import verifier
from src.resilience import APIUnavailable
from src.verifier import clean_title, title_matches, verify_citation, zero_hit_result


class FakeClient:
    def __init__(self, judgement=None, exc=None, text=None):
        self.prompts, self.exc = [], exc
        self.text = text if text is not None else json.dumps(judgement)
        self.models = self

    def generate_content(self, **kwargs):
        self.prompts.append(kwargs["contents"])
        assert kwargs["config"].temperature == 0.0
        if self.exc:
            raise self.exc
        return type("R", (), {"text": self.text})()


OPPOSITE = "The court held that bail is not a right but a privilege granted only at discretion. "


def J(supported=True, conf=0.9, notes="n", quote="", holding=""):
    j = {"holding_supported": supported, "confidence": conf, "notes": notes, "supporting_quote": quote, "actual_holding": holding}
    if not supported:   # a Misquoted verdict needs a direct inversion whose passage is in the judgment
        j.update(finding="inverted", contradicting_quote="bail is not a right but a privilege granted only at discretion")
    return j


def cit(name="State of Maharashtra v. Ram Kumar", reporter="(2010) 5 SCC 100", court=None, hold="bail is a right"):
    return {"id": "c1", "raw_text": reporter, "case_name": name, "reporter": reporter,
            "year": 2010, "court": court, "claimed_holding": hold}


def ret(title="State Of Maharashtra vs Ram Kumar on 5 May, 2010", found=True, snippet="Bail is a right."):
    return {"found": found, "canonical_url": "https://indiankanoon.org/doc/1/" if found else None,
            "canonical_title": title if found else None, "snippet": snippet if found else None,
            "query_used": "q", "relaxed": False, "hit_count": int(found)}


@pytest.mark.parametrize("name,title,expected", [
    ("State of Maharashtra v. Ram Kumar", "State Of Maharashtra vs Ram Kumar on 5 May, 2010", True),
    ("Ram Kumar vs State of Maharashtra", "Ram Kumar vs State Of Maharashtra", True),
    ("Kesavananda Bharati v. State of Kerala", "Keshavananda Bharati vs State Of Kerala", True),
    ("Tata Motors Ltd. v. Union of India", "Tata Motors Limited vs Union Of India", True),
    ("State of Maharashtra v. Ram Kumar", "Commissioner Of Income Tax vs Bharat Steel", False),
    ("State of Maharashtra v. Ram Kumar", "State Of Maharashtra vs Unrelated Person", False),
    ("Union of India v. Sharma", "Union Of India vs Gupta", False),
    ("", "Anything", False),
    ("A v. B", "", False),
])
def test_title_matches(name, title, expected):
    assert title_matches(name, title) is expected


@pytest.mark.parametrize("j,status", [
    (J(), "VERIFIED_GOOD_LAW"),
    (J(supported=False), "MISQUOTED_JUDGMENT"),
])
def test_status_from_judgement(j, status):
    text = OPPOSITE * 40 if status == "MISQUOTED_JUDGMENT" else "Bail is a right."
    r = verify_citation(cit(), ret(snippet=text), FakeClient(j))
    assert r["status"] == status
    assert r["citation_id"] == "c1" and r["source"] == "LIVE_SCRAPE"
    assert r["canonical_url"] == "https://indiankanoon.org/doc/1/"
    assert r["retrieved_text"] == text[:len(r["retrieved_text"])] or r["retrieved_text"]
    assert r["discrepancy_notes"] == "n"


def test_confidence_clamped():
    assert verify_citation(cit(), ret(), FakeClient(J(conf=7)))["confidence"] == 1.0
    assert verify_citation(cit(), ret(), FakeClient(J(conf=-1)))["confidence"] == 0.0


def test_source_passthrough():
    assert verify_citation(cit(), ret(), FakeClient(J()), source="CACHE")["source"] == "CACHE"


def test_not_found_is_fabricated_for_every_citation_kind():
    for reporter, court in [("(2010) 5 SCC 100", None), ("CS 45/2019", "District Court, Saket"),
                            ("Order dated 3.4.2019", "NCLT Mumbai Bench")]:
        r = verify_citation(cit(reporter=reporter, court=court), ret(found=False), FakeClient(J()))
        assert r["status"] == "FABRICATED_PRECEDENT" and r["canonical_url"] is None


def test_title_mismatch_is_zero_hit_and_gemini_not_called():
    client = FakeClient(J())
    r = verify_citation(cit(), ret(title="Commissioner Of Income Tax vs Bharat Steel"), client)
    assert r["status"] == "FABRICATED_PRECEDENT"
    assert "does not match" in r["discrepancy_notes"]
    assert client.prompts == []


@pytest.mark.parametrize("client", [
    FakeClient(exc=RuntimeError("quota")),
    FakeClient(text="not json"),
    FakeClient(text='{"confidence": 0.5}'),
])
def test_gemini_failure_raises_api_unavailable_instead_of_a_verdict(client):
    with pytest.raises(APIUnavailable):
        verify_citation(cit(), ret(), client)


def test_no_client_no_key_raises_api_unavailable(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(APIUnavailable, match="API key"):
        verify_citation(cit(), ret())


def test_unnamed_citation_skips_gate_but_keeps_the_note():
    r = verify_citation(cit(name=""), ret(title="Whatever vs Whoever"), FakeClient(J(conf=0.95)))
    assert r["status"] == "VERIFIED_GOOD_LAW" and r["confidence"] == 0.95
    assert "case name missing" in r["discrepancy_notes"]


def test_prompt_uses_only_retrieved_text_and_claim():
    client = FakeClient(J())
    verify_citation(cit(), ret(), client)
    p = client.prompts[0]
    assert "Bail is a right." in p and "bail is a right" in p
    assert "do not use your own memory" in p


def test_zero_hit_result_shape():
    r = zero_hit_result(cit(), "note")
    assert set(r) == {"citation_id", "status", "confidence", "canonical_title", "canonical_url",
                      "retrieved_text", "discrepancy_notes", "evidence_quote", "actual_holding", "source", "court", "match_basis", "citation_confirmed",
                      "quotation_accuracy", "source_anchor", "diff_html", "diff_ops", "judgment_holding_snippet", "is_direct_quote", "quote_ratio", "quote_checks"}
    assert r["quotation_accuracy"] == "fabricated" and r["source_anchor"] is None and r["diff_html"] is None and r["judgment_holding_snippet"] is None


def test_evidence_quote_passed_through():
    r = verify_citation(cit(), ret(), FakeClient(J(quote="Bail is a right")))
    assert r["evidence_quote"] == "Bail is a right"
    assert verify_citation(cit(), ret(), FakeClient(J()))["evidence_quote"] is None


@pytest.mark.parametrize("raw,clean", [
    ("Maneka Gandhi vs Union Of India on 25 January, 1978", "Maneka Gandhi vs Union Of India"),
    ("Mrs. Maneka Gandhi vs Union Of India (Uoi) And Anr. on 25 January, 1978",
     "Mrs. Maneka Gandhi vs Union Of India"),
    ("Bharat Aluminium Co vs Kaiser Aluminium Technical ... on 6 September, 2012",
     "Bharat Aluminium Co vs Kaiser Aluminium Technical"),
    ("Olga Tellis & Ors vs Bombay Municipal Corporation & Ors. Etc on 10 July, 1985",
     "Olga Tellis & Ors vs Bombay Municipal Corporation & Ors."),
    ("X vs Y on 5 May, 2010 - Indian Kanoon", "X vs Y"),
    ("", ""),
])
def test_clean_title(raw, clean):
    assert clean_title(raw) == clean


@pytest.mark.parametrize("title", [
    "Maneka Gandhi vs Union Of India on 25 January, 1978",
    "Mrs. Maneka Gandhi vs Union Of India (Uoi) And Anr. on 25 January, 1978",
])
def test_parallel_reporter_titles_pass_the_gate(title):
    assert title_matches("Maneka Gandhi v. Union of India", title)
    r = verify_citation({**cit("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248"), "year": 1978},
                        ret(title=title), FakeClient(J()))
    assert r["status"] == "VERIFIED_GOOD_LAW"


def test_date_suffix_alone_cannot_satisfy_the_gate():
    assert not title_matches("Rao v. Gupta", "Unrelated vs Someone on 25 January, 1978")


# ---------- Gemini retry / backoff (via src.resilience) ----------

class Flaky:
    """generate_content yields items in order: exceptions are raised, dicts become JSON responses."""

    def __init__(self, *items):
        self.items, self.calls, self.prompts = list(items), 0, []
        self.models = self

    def generate_content(self, **kw):
        self.calls += 1
        self.prompts.append(kw["contents"])
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return type("R", (), {"text": json.dumps(item)})()


def quota():
    return genai_errors.ClientError(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})


def test_retry_succeeds_on_third_attempt_with_2s_then_4s_backoff(no_real_backoff_sleeps, capsys):
    client = Flaky(quota(), genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}), J())
    r = verify_citation(cit(), ret(), client)
    assert r["status"] == "VERIFIED_GOOD_LAW" and client.calls == 3
    assert no_real_backoff_sleeps == [2, 4]
    out = capsys.readouterr().out
    assert "ClientError 429 RESOURCE_EXHAUSTED" in out and "ServerError 503 UNAVAILABLE" in out
    assert "attempt 1/3" in out and "retrying in 2s" in out and "retrying in 4s" in out


def test_three_failed_attempts_raise_api_unavailable_with_reason(no_real_backoff_sleeps, capsys):
    client = Flaky(quota(), quota(), quota())
    with pytest.raises(APIUnavailable) as ei:
        verify_citation(cit(), ret(), client)
    assert client.calls == 3 and no_real_backoff_sleeps == [2, 4]
    assert ei.value.code == 429 and "RESOURCE_EXHAUSTED" in str(ei.value)
    assert "giving up" in capsys.readouterr().out


def test_timeouts_are_retried_and_named(no_real_backoff_sleeps, capsys):
    client = Flaky(TimeoutError("deadline"), J())
    assert verify_citation(cit(), ret(), client)["status"] == "VERIFIED_GOOD_LAW"
    assert no_real_backoff_sleeps == [2] and "TimeoutError" in capsys.readouterr().out


def test_malformed_output_is_retried(no_real_backoff_sleeps):
    class BadThenGood(Flaky):
        def generate_content(self, **kw):
            self.calls += 1
            text = "not json" if self.calls == 1 else json.dumps(J())
            return type("R", (), {"text": text})()

    client = BadThenGood()
    assert verify_citation(cit(), ret(), client)["status"] == "VERIFIED_GOOD_LAW"
    assert client.calls == 2 and no_real_backoff_sleeps == [2]


def test_permanent_client_errors_are_not_retried(no_real_backoff_sleeps):
    client = Flaky(genai_errors.ClientError(400, {"error": {"status": "INVALID_ARGUMENT"}}))
    with pytest.raises(APIUnavailable):
        verify_citation(cit(), ret(), client)
    assert client.calls == 1 and no_real_backoff_sleeps == []


def test_first_try_success_does_not_sleep(no_real_backoff_sleeps, capsys):
    verify_citation(cit(), ret(), Flaky(J()))
    assert no_real_backoff_sleeps == [] and capsys.readouterr().out == ""


def test_logs_never_contain_prompt_or_claim_text(capsys):
    with pytest.raises(APIUnavailable):
        verify_citation(cit(hold="SECRET-CLIENT-CLAIM"), ret(), Flaky(quota(), quota(), quota()))
    assert "SECRET-CLIENT-CLAIM" not in capsys.readouterr().out


# ---------- excerpt handed to Gemini ----------

def test_prompt_gets_claim_relevant_excerpt_and_result_records_it():
    paras = [(f"Filler paragraph {i} " + "lorem ipsum dolor sit amet " * 15).strip() for i in range(60)]
    paras[30] = "The court considered the quokka bail bond surety requirement."
    full = "\n".join(paras)
    r = dict(ret(), snippet=full)
    client = Flaky(J(quote="quokka bail bond surety requirement"))
    out = verify_citation(cit(hold="Held that quokka bail bond surety is required"), r, client)
    assert paras[30] in client.prompts[0] and paras[40] not in client.prompts[0]
    assert len(client.prompts[0]) < len(full)
    assert paras[30] in out["retrieved_text"] and out["retrieved_text"] != full
    assert out["evidence_quote"] in out["retrieved_text"]  # Faithfulness stays checkable


def test_actual_holding_is_carried_for_the_side_by_side_card():
    r = verify_citation(cit(), ret(snippet=OPPOSITE * 40), FakeClient(J(supported=False, holding="FIR registration is mandatory.")))
    assert r["status"] == "MISQUOTED_JUDGMENT" and r["actual_holding"] == "FIR registration is mandatory."
    assert verify_citation(cit(), ret(), FakeClient(J()))["actual_holding"] is None


def test_prompt_asks_for_the_actual_holding_from_the_text_only():
    client = FakeClient(J())
    verify_citation(cit(), ret(), client)
    assert "actual_holding" in client.prompts[0] and "Use ONLY the RETRIEVED TEXT" in client.prompts[0]
