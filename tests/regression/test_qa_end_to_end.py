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
    assert vetstream.audit_eligible(v, d)
    resilience._DAILY_UNTIL["Groq"] = __import__("time").time() + 600
    assert not vetstream.assist_qualifies({**v, "verdict": "RATIO_UNCONFIRMED"}, d)
    assert vetstream.audit_eligible(v, d)   # still queued: a cached check is served under the cap; a miss is 'not checked' (finish_audit)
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
    monkeypatch.setattr(vetstream, "audit_eligible", lambda v, deps: True)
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


# ---------- one verdict per proposition (Saw Pipes cited at Para 7 for public policy and Para 8 for liquidated damages: only one was checked) ----------

SAW_PP = ("A. BECAUSE an award contrary to the substantive provisions of law and the terms of the contract is patently illegal and opposed to the "
          "public policy of India under Section 34: Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd., (2003) 5 SCC 705.")
SAW_LD = ("B. BECAUSE liquidated damages stipulated in the contract under Section 74 are a genuine pre-estimate and the party claiming them need "
          "not prove actual loss: Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd., (2003) 5 SCC 705.")


def _saw_entity(*paras):
    from src.compilation import parse_text
    parsed = parse_text("GROUNDS\n\n" + "\n\n".join(paras))
    saw = [c for c in parsed.citations if "Saw Pipes" in c["case_name"]]
    assert len(saw) == 1                                         # still ONE authority, ONE credit
    return saw[0], parsed.meta[saw[0]["id"]]


def test_every_distinct_proposition_for_one_authority_is_kept_with_where_it_is_made():
    c, meta = _saw_entity(SAW_PP, SAW_LD)
    props = meta.get("propositions") or []
    claims = [c["claimed_holding"]] + [p["claim"] for p in props]
    assert len(props) == 1 and any("public policy" in x for x in claims) and any("liquidated damages" in x for x in claims)
    assert props[0]["locations"]


def test_the_same_proposition_cited_twice_is_one_proposition():
    _, meta = _saw_entity(SAW_PP, SAW_PP.replace("A. BECAUSE", "C. BECAUSE"))
    assert not meta.get("propositions")


def _vet_props(monkeypatch, lead_status="VERIFIED_GOOD_LAW", audit_fn=None):
    import asyncio, json
    from src import vetstream, graph
    from src.graph import Deps
    from src.types import RawCitation
    calls = []

    def fake_entity(c, cites, deps, fresh=False):
        return "verdict", _result(c, lead_status), {"snippet": "full judgment text " * 200, "query_used": "x", "canonical_title": "ONGC vs Saw Pipes",
                                                    "canonical_url": "https://indiankanoon.org/doc/919241/", "docsource": "Supreme Court of India"}

    def fake_verify(c, r, deps, test_proposition=True):
        calls.append(c["claimed_holding"])
        return "verdict", _result(c, "RATIO_UNCONFIRMED" if "liquidated" in c["claimed_holding"] else "VERIFIED_GOOD_LAW")
    monkeypatch.setattr(vetstream, "vet_entity", fake_entity)
    monkeypatch.setattr(vetstream, "_verify_one", fake_verify)
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    monkeypatch.setattr(vetstream, "audit_eligible", lambda v, deps: audit_fn is not None)
    if audit_fn:
        monkeypatch.setattr(vetstream, "authority_audit_for", audit_fn)
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))
    c = RawCitation(id="c1", raw_text="(2003) 5 SCC 705", case_name="Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd.", reporter="(2003) 5 SCC 705",
                    year=2003, court="Supreme Court of India", claimed_holding=SAW_PP, serial_no=1)
    props = {"c1": [{"claim": SAW_LD, "locations": [{"para": 8, "line": 1}]}]}
    verdicts, _ = asyncio.run(vetstream.vet_all([c], Deps(web_search_fn=None), emit, propositions=props))
    return verdicts, wire, calls


def _result(c, status):
    return {"citation_id": c["id"], "status": status, "confidence": 0.9, "canonical_title": "ONGC vs Saw Pipes", "canonical_url": "https://indiankanoon.org/doc/919241/",
            "discrepancy_notes": "why", "court": "Supreme Court of India", "quotation_accuracy": "paraphrased" if status == "VERIFIED_GOOD_LAW" else "unconfirmed",
            "source": "LIVE_SCRAPE", "citation_confirmed": True}


def test_each_extra_proposition_gets_its_own_verdict_against_the_judgment_already_read(monkeypatch):
    verdicts, wire, calls = _vet_props(monkeypatch)
    assert len(verdicts) == 1 and calls == [SAW_LD]               # one more model call, no second card
    p = verdicts[0]["propositions"][0]
    assert p["verdict"] == "RATIO_UNCONFIRMED" and "liquidated damages" in p["claim"] and p["brief_locations"]
    assert verdicts[0]["verdict"] == "VERIFIED_GOOD_LAW"


def test_a_typo_card_does_not_judge_its_propositions_until_counsel_decides(monkeypatch):
    verdicts, _, calls = _vet_props(monkeypatch, lead_status="UNVERIFIED_REFERENCE")
    assert calls == [] and verdicts[0]["propositions"][0]["verdict"] is None


def test_each_proposition_gets_its_own_later_treatment(monkeypatch):
    def audit(v, deps):
        return {"treatment_status": "SUPERSEDED_BY_STATUTE" if "public policy" in v["claim"] else "NO_ADVERSE_TREATMENT_FOUND"}
    verdicts, wire, _ = _vet_props(monkeypatch, audit_fn=audit)
    v = verdicts[0]
    assert v["authority_audit"]["treatment_status"] == "SUPERSEDED_BY_STATUTE"
    assert v["propositions"][0]["authority_audit"]["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND"
    ev = [e for e in wire if e["type"] == "authority_audit"]
    assert {e.get("proposition") for e in ev} == {None, 0}


def test_the_score_counts_every_judged_proposition():
    v = {**_good(), "propositions": [{"claim": "y", "verdict": "RATIO_UNCONFIRMED"}, {"claim": "z", "verdict": None}]}
    assert runs.summarize([v])["score"] == 75                    # (1 + 0.5) / 2; an unjudged proposition is not counted


def test_the_pdf_prints_each_proposition_with_its_own_verdict_and_good_law_status():
    v = {**_good(), "claim": "public policy point", "propositions": [
        {"claim": "liquidated damages need no proof of actual loss", "verdict": "RATIO_UNCONFIRMED", "reason": "not located",
         "brief_locations": ["Mentioned in brief: Para 8, Line 1"],
         "authority_audit": {"treatment_status": "NO_ADVERSE_TREATMENT_FOUND", "treatment_label": "No adverse treatment found",
                             "status_analysis": "No adverse treatment found in 5 later judgments checked on 2026-10-21."}}]}
    t = _pdf_text(_run([v]))
    assert "ALSO RELIED ON FOR" in t and "liquidated damages need no proof of actual loss" in t and "Para 8" in t
    assert "Ratio Unconfirmed" in t and "No adverse treatment found in 5 later judgments" in t


# ---------- report polish (the QA PDF review) ----------

def test_narrow_and_non_breaking_spaces_print_as_spaces():
    from src.report_pdf import _t
    assert _t("Part I of the Act and pre‑amendment") == "Part I of the Act and pre-amendment"


def test_the_redline_says_which_side_each_colour_is_and_summarises_the_changes():
    from src.diff_engine import change_summary
    ops = [{"op": "eq", "text": "susceptible to"}, {"op": "del", "text": "narrow or"}, {"op": "ins", "text": "a"}, {"op": "eq", "text": "wider meaning"}]
    assert change_summary(ops) == "2 changes: 'narrow or' omitted; 'a' added"
    v = {**_good(), "diff_ops": ops, "quote_ratio": 0.93, "evidence": {"quotation_accuracy": "altered"}}
    t = _pdf_text(_run([v]))
    assert "in the judgment, missing from your quote" in t and "in your quote, not in the judgment" in t and "2 changes: 'narrow or' omitted; 'a' added" in t
    assert "omitted from the judgment" not in t


def _superseded_card():
    block = {"treatment_status": "SUPERSEDED_BY_STATUTE", "treatment_label": "Superseded by statute", "status_analysis": "long text",
             "do_not_cite_for": "the award is contrary to the substantive provisions of law", "safe_to_cite_for": "",
             "statutory_override": {"act": "Arbitration and Conciliation (Amendment) Act, 2015", "act_number": "Act 3 of 2016",
                                    "commencement_text": "23 October 2015", "sections": "Section 34(2A)", "what_changed": "Explanations 1 and 2 ...",
                                    "applies_to": "Section 34 applications made on or after 23 October 2015."},
             "better_alternative": {"case_name": "Ssangyong Engineering v. NHAI", "citation": "AIR 2019 SC 5041", "url": "https://indiankanoon.org/doc/95111828/",
                                    "bench_metric": "Supreme Court of India", "reason_to_substitute": "Post-amendment governing law."},
             "coverage": "Source: Static Legislative Registry (curated; every entry confirmed on IndianKanoon) · 2026-10-21"}
    return {**_good(), "claim": "the award is contrary to law", "authority_audit": block, "authority_audit_status": "done"}


def test_a_superseded_card_leads_with_the_red_status_and_a_structured_block():
    t = _pdf_text(_run([_superseded_card()]))
    assert t.index("SUPERSEDED BY STATUTE") < t.index("Court Held")              # adverse status comes before what the court held
    for k in ("Amending Act", "In force", "What changed", "Applies to", "Current law"):
        assert k in t, k
    assert "Source: Static Legislative Registry (curated; every entry confirmed on IndianKanoon)" in t and "long text" not in t


def test_hygiene_notes_are_a_table_and_the_legend_explains_good_law_status():
    hyg = [{"kind": "placeholder", "severity": "high", "text": "[insert date]", "location": "Para 1, Line 1", "suggestion": "Fill in or delete this placeholder."}]
    t = _pdf_text(_run([_good()], hygiene=hyg))
    assert "Type Where Text Suggestion" in t and "Part 4: Good Law Status" in t and "Superseded by statute" in t


def test_the_table_and_the_card_use_one_name_for_a_fabricated_citation():
    from src.taxonomy import derive
    assert derive({"verdict": "FABRICATED_PRECEDENT", "claim": "x"})["citation_verification"]["badge_text"] == "Fabricated Precedent"


def test_an_audit_skipped_for_the_daily_cap_is_reported_not_checked(monkeypatch):
    """Live rerun 2026-10-21: the cap was reached mid-run, Bhatia's audit never started and its card said nothing about later treatment."""
    import asyncio, json
    from src import vetstream
    from src.graph import Deps
    from src.types import RawCitation
    monkeypatch.setattr(vetstream, "vet_entity", lambda c, cites, deps, fresh=False: ("verdict", {**_result(c, "VERIFIED_GOOD_LAW"), "canonical_url": "https://indiankanoon.org/doc/110552/"}, {"snippet": "x"}))
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    resilience._DAILY_UNTIL["Groq"] = __import__("time").time() + 600
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))
    c = RawCitation(id="c1", raw_text="(2002) 4 SCC 105", case_name="Bhatia International v. Bulk Trading S.A.", reporter="(2002) 4 SCC 105", year=2002,
                    court="Supreme Court of India", claimed_holding="Part I applies to arbitrations held outside India.", serial_no=1)
    verdicts, _ = asyncio.run(vetstream.vet_all([c], Deps(citedby_fn=lambda q: [], search_fn=lambda q: []), emit))
    assert verdicts[0]["authority_audit_status"] == "unavailable" and verdicts[0].get("authority_audit") is None


# ---------- a rejected inversion never prints the first reader's 'the court held the opposite' (live rerun: Saw Pipes s.74, green card) ----------

def test_a_rejected_inversion_never_shows_the_opposite_reading(monkeypatch):
    from src import verifier
    from tests.regression import test_principle_audit as pa
    monkeypatch.setattr(verifier, "confirm_inversion", lambda *a, **k: False)   # the second reviewer reads it as consistent
    wrong = "The court held the opposite: a discharge voucher binds the claimant even under duress."
    for text in (pa.judgment(pa.FACTS, pa.RULE, pa.OTHER, pa.DECREE), pa.judgment(pa.FACTS, pa.OTHER, pa.DECREE)):
        r = pa.run(text, "inverted", notes=wrong)
        # a rejected accusation stays Verified (Paraphrased), as the invariant says; it never prints the reading that was rejected
        assert r["status"] == "VERIFIED_GOOD_LAW" and wrong not in (r.get("discrepancy_notes") or "") and not r.get("actual_holding")
        assert "not borne out" in r["discrepancy_notes"]
