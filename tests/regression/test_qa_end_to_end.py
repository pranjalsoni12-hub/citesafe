"""Regressions from the live end-to-end QA panel of 2026-10-21 (a Section 34 petition, a specific-performance plaint, IBC submissions).
Each test is a class of error the panel exposed; the comment names the live symptom."""
import io

from src import runs


def _good():
    return {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "citation": "(2003) 5 SCC 705", "case_name": "A v. B", "claim": "x", "reason": "ok",
            "evidence": {}, "serial_no": 1}


def _pdf_text(run):
    from pypdf import PdfReader
    from src.report_pdf import build_pdf
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())


def _run(verdicts, unresolved=(), **extra):
    return {"run_id": "r1", "created_at": "2026-10-21 10:00:00", "title": "t", "citations_total": len(verdicts) + len(unresolved), "status": "completed",
            "verdicts": list(verdicts), "unresolved": list(unresolved), "summary": runs.summarize(list(verdicts), unresolved=len(unresolved)),
            "mode": "full", **extra}


# ---------- an honest score (draft C: three citations unresolved, the run scored 100/100) ----------

def test_a_run_with_nothing_checked_has_no_score():
    s = runs.summarize([], unresolved=3)
    assert s["score"] is None and s["unchecked"] == 3


def test_a_partly_checked_run_scores_what_was_checked_and_counts_the_rest():
    s = runs.summarize([_good()], unresolved=2)
    assert s["score"] == 100 and s["unchecked"] == 2
    assert runs.summarize([])["score"] == 100 and runs.summarize([])["unchecked"] == 0   # no citations at all: nothing to fault


def test_the_pdf_of_a_run_with_nothing_checked_says_so_instead_of_a_number():
    t = _pdf_text(_run([], unresolved=[{"id": "c1", "name": "A v. B", "citation": "(1996) 5 SCC 589", "reason": "AI verification failed"}]))
    assert "Not scored" in t and "0/100" not in t and "100/100" not in t


# ---------- the model's daily cap (Groq 429 'tokens per day': every call retried 3 x 30 s, then 'AI verification failed') ----------

import pytest  # noqa: E402

from src import resilience  # noqa: E402

TPD_MESSAGE = ("Error code: 429 - {'error': {'message': 'Rate limit reached for model `openai/gpt-oss-20b` in organization `org_x` service tier "
               "`on_demand` on tokens per day (TPD): Limit 200000, Used 199138, Requested 1854. Please try again in 7m8.544s.', 'type': 'tokens', "
               "'code': 'rate_limit_exceeded'}}")


class _RateLimit(Exception):
    status_code = 429

    def __init__(self, message):
        super().__init__(message)


@pytest.fixture(autouse=True)
def _no_daily_limit():
    resilience.reset_daily_limits()
    yield
    resilience.reset_daily_limits()


def test_a_daily_cap_fails_fast_and_stops_further_calls(monkeypatch):
    monkeypatch.setattr(resilience, "_sleep", lambda s: (_ for _ in ()).throw(AssertionError("must not wait out a daily cap")))
    calls = []

    def fn():
        calls.append(1)
        raise _RateLimit(TPD_MESSAGE)
    with pytest.raises(resilience.APIUnavailable) as e:
        resilience.retry_call(fn, "Groq")
    assert e.value.daily_limit and len(calls) == 1
    assert 420 <= resilience.daily_limit_until("Groq") - __import__("time").time() <= 440      # 'try again in 7m8.5s'
    with pytest.raises(resilience.APIUnavailable):
        resilience.retry_call(fn, "Groq")
    assert len(calls) == 1                                                                         # no further call reaches the provider
    assert resilience.retry_call(lambda: "ok", "IndianKanoon") == "ok"                             # other services are unaffected


def test_a_per_minute_rate_limit_still_retries(monkeypatch):
    monkeypatch.setattr(resilience, "_sleep", lambda s: None)
    seen = []

    def fn():
        seen.append(1)
        if len(seen) < 2:
            raise _RateLimit("Error code: 429 - rate limit on tokens per minute (TPM): try again in 2s")
        return "ok"
    assert resilience.retry_call(fn, "Groq") == "ok" and len(seen) == 2 and not resilience.daily_limited()


def test_a_citation_the_cap_blocks_is_unresolved_with_the_reason_and_the_retry_time(monkeypatch):
    from src import graph, vetstream
    monkeypatch.setattr(graph, "verify_citation", lambda *a, **k: (_ for _ in ()).throw(resilience.APIUnavailable("Groq", "429", 429, daily_limit=True)))
    kind, reason = graph._verify_one({"id": "c1"}, {"query_used": "x"}, graph.Deps())
    assert (kind, reason) == ("unresolved", "llm_quota")
    resilience._DAILY_UNTIL["Groq"] = __import__("time").time() + 600
    u = vetstream.unresolved_dict({"id": "c1", "raw_text": "A v. B, (1996) 5 SCC 589", "case_name": "A v. B", "reporter": "(1996) 5 SCC 589",
                                   "claimed_holding": "x", "serial_no": 1}, "llm_quota")
    assert u["reason"].startswith("Daily AI verification limit reached") and "retry after" in u["reason"]


def test_follow_on_work_is_skipped_while_the_cap_holds(monkeypatch):
    from src import vetstream
    from src.graph import Deps
    v = {"verdict": "VERIFIED_GOOD_LAW", "url": "https://indiankanoon.org/doc/1/", "audit": {"outcome": "UNCONFIRMED"}}
    d = Deps(citedby_fn=lambda q: [], search_fn=lambda q: [])
    assert vetstream.audit_qualifies(v, d)
    resilience._DAILY_UNTIL["Groq"] = __import__("time").time() + 600
    assert not vetstream.audit_qualifies(v, d) and not vetstream.assist_qualifies({**v, "verdict": "RATIO_UNCONFIRMED"}, d)
    assert "daily" in vetstream.fortifier_for("text", [], d)["note"].lower()


# ---------- later treatment never silently missing (Bhatia's audit timed out; the PDF printed nothing, so overruled law read as clean) ----------

NOT_CHECKED = "Later treatment not checked for this citation (time or service limit). Check before citing."


@pytest.mark.parametrize("status", ["unavailable", "pending"])
def test_the_pdf_says_when_later_treatment_was_not_checked(status):
    v = {**_good(), "url": "https://indiankanoon.org/doc/110552/", "authority_audit": None, "authority_audit_status": status}
    assert NOT_CHECKED in _pdf_text(_run([v]))


def test_a_card_that_was_never_auditable_prints_no_such_line():
    assert "Later treatment not checked" not in _pdf_text(_run([{**_good(), "authority_audit": None, "authority_audit_status": None}]))


def test_the_web_uses_the_same_words():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "citesafe-web/src/components/AuthorityAuditBlock.tsx").read_text()
    assert NOT_CHECKED in src


# ---------- follow-on work under one shared queue (audits timed out while waiting behind each other for the IndianKanoon pacer) ----------

def _vet(monkeypatch, n, audit_fn, **consts):
    import asyncio, json, tempfile, pathlib, threading
    from src import db, vetstream
    from src.graph import Deps
    from src.types import RawCitation
    from tests.test_api import Client, search
    for k, val in consts.items():
        monkeypatch.setattr(vetstream, k, val)
    d = pathlib.Path(tempfile.mkdtemp())
    db.init_db(d / "c.db")
    deps = Deps(search_fn=search, client=Client(), db_path=d / "c.db", web_search_fn=lambda q: [])
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    monkeypatch.setattr(vetstream, "audit_qualifies", lambda v, deps: True)
    monkeypatch.setattr(vetstream, "authority_audit_for", audit_fn)
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))
    cs = [RawCitation(id=f"c{i}", raw_text="(1978) 1 SCC 248", case_name="Maneka Gandhi v. Union of India", reporter="(1978) 1 SCC 248", year=1978,
                      court="Supreme Court of India", claimed_holding="Liberty includes travel abroad.", serial_no=i) for i in range(1, n + 1)]
    asyncio.run(vetstream.vet_all(cs, deps, emit))
    return [e for e in wire if e["type"] == "authority_audit"]


def test_an_audits_time_limit_runs_from_when_it_starts_not_while_it_queues(monkeypatch):
    import threading, time
    pacer = threading.Lock()              # the shared IndianKanoon pacer: one request at a time

    def slow_audit(v, deps):
        with pacer:
            time.sleep(0.25)
        return {"treatment_status": "NO_ADVERSE_TREATMENT_FOUND"}
    got = _vet(monkeypatch, 6, slow_audit, AUDIT_TIMEOUT_S=0.6, FOLLOW_ON_CONCURRENCY=2, FOLLOW_ON_BUDGET_S=30)
    assert len(got) == 6 and all(e["status"] == "done" for e in got)


def test_work_past_the_run_budget_is_reported_not_checked(monkeypatch):
    import time

    def slow_audit(v, deps):
        time.sleep(0.3)
        return {"treatment_status": "NO_ADVERSE_TREATMENT_FOUND"}
    got = _vet(monkeypatch, 6, slow_audit, AUDIT_TIMEOUT_S=5, FOLLOW_ON_CONCURRENCY=1, FOLLOW_ON_BUDGET_S=0.7)
    assert len(got) == 6 and {e["status"] for e in got} == {"done", "unavailable"}


# ---------- claim segmentation (Kailash Nath's claim was 'but where no loss at all is caused, nothing is payable, as held in.') ----------

def test_a_semicolon_run_gives_each_authority_its_own_clean_proposition():
    from src.extractor import extract_citations
    text = ("B. BECAUSE liquidated damages stipulated in a contract under Section 74 of the Contract Act are a genuine pre-estimate and the party "
            "claiming them need not prove actual loss, as held in Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd., (2003) 5 SCC 705; but where "
            "no loss at all is caused, nothing is payable, as held in Kailash Nath Associates v. Delhi Development Authority, (2015) 4 SCC 136.")
    by = {c["case_name"].split(" v. ")[0][-12:]: c["claimed_holding"] for c in extract_citations(text)}
    kailash = next(v for k, v in by.items() if "Associates" in k)
    assert kailash == "where no loss at all is caused, nothing is payable"
    saw = next(v for k, v in by.items() if "Corporation" in k or "Ltd." in k)
    assert saw.endswith("need not prove actual loss") and not saw.startswith("B.")


def test_a_short_fragment_never_corroborates_on_its_own():
    from src import retrieval
    judgment = ("The question is whether compensation is payable where no loss is caused. " * 3 + "\n\n") * 6
    assert not retrieval.corroborated(judgment, "nothing is payable")


# ---------- no contradictory green (Kailash Nath: 'Legal Principle Matches' over 'the exact point was not located') ----------

def test_a_point_kept_only_by_corroboration_says_pinpoint_not_confirmed(monkeypatch):
    from src import verifier
    from src.taxonomy import derive
    from tests.regression import test_principle_audit as pa
    monkeypatch.setattr(verifier, "decide_principle", lambda *a, **k: ("ABSENT", None))
    monkeypatch.setattr(verifier, "corroborated", lambda *a, **k: True)
    r = pa.run(pa.judgment(pa.FACTS, pa.OTHER, pa.DECREE), "not_addressed")
    assert r["status"] == "VERIFIED_GOOD_LAW"
    a = r["audit"]
    assert a["reason"] == "CORROBORATED" and "pinpoint" in a["explanation"].lower() and "states, defines or applies" not in a["explanation"]
    assert not r.get("judgment_holding_snippet")          # no 'Court holding at Para 6' beside the claim when no paragraph was located
    sub = derive({"verdict": "VERIFIED_GOOD_LAW", "audit": a, "claim": "x"})["substance_verification"]
    assert sub["badge_text"] == "Principle Matches · Pinpoint Not Confirmed" and sub["badge_color"] == "amber"


def test_a_located_principle_keeps_the_green_badge():
    from src.taxonomy import derive
    from src.verifier import make_audit
    sub = derive({"verdict": "VERIFIED_GOOD_LAW", "audit": make_audit("VERIFIED", "ADOPTED"), "claim": "x"})["substance_verification"]
    assert sub["badge_text"] == "Legal Principle Matches" and sub["badge_color"] == "emerald"


# ---------- the long-judgment window carries the closest passage (Associate Builders: 'Closest passage' stated the rule, the model never saw it) ----------

AB_RULE = ("31. It is settled law that where a finding is based on no evidence, or an arbitral tribunal takes into account something irrelevant to "
           "the decision which it arrives at; or ignores vital evidence in arriving at its decision, such decision would necessarily be perverse.")
# the claim as a pleading stores it: ground letter, 'BECAUSE', the case title and the citation dilute the query (the live shape)
AB_CLAIM = ("BECAUSE an award which is perverse, being based on no evidence, is liable to be set aside: Associate Builders v. Delhi Development "
            "Authority, (2015) 3 SCC 49.")


def _long_judgment():
    filler = [f"{i}. Associate Builders executed the works for the Delhi Development Authority under the agreement, and the Authority raised "
              f"objections to the measurement of quantities and the rates applied for extra items during the execution of the contract."
              for i in range(1, 80)]
    return "Associate Builders vs Delhi Development Authority on 25 November, 2014\n\nJUDGMENT\n\n" + "\n\n".join(filler[:15] + [AB_RULE] + filler[15:])


def test_the_models_window_always_carries_the_closest_passage():
    from src import retrieval
    text = _long_judgment()
    assert len(text) > 15_000
    near = retrieval.closest_passage(text, AB_CLAIM)
    assert "necessarily be perverse" in near["snippet"]
    ctx = retrieval.build_context(text, AB_CLAIM)
    assert "necessarily be perverse" in ctx.text
