"""Typo gating loop (run 405d0413): a card whose citation looks like a typo of a court record holds back the score and the PDF until
counsel decides. Accept re-verifies (free); Keep Original does a verbatim lookup of the string as written (1 draft unit)."""
import pytest

from src import runs, userdb
from src.retriever import SearchUnavailable
from tests.test_api import ADMIN, ALICE, env, login  # noqa: F401  (env is a fixture)

NOTE = "Counsel chose to verify original citation (1985) 1 SCC 248; no official reported decision found."


def _good(i="c2"):
    return {"id": i, "verdict": "VERIFIED_GOOD_LAW", "citation": "(2014) 2 SCC 1", "case_name": "Lalita Kumari v. Govt. of U.P.",
            "reporter": "(2014) 2 SCC 1", "title": "Lalita Kumari", "claim": "x", "actual_holding": None, "reason": "ok", "url": None,
            "court": None, "serial_no": 2, "evidence": {"quotation_accuracy": "paraphrased"}, "brief_locations": []}


def _pending(i="c1"):
    return {"id": i, "verdict": "UNVERIFIED_REFERENCE", "citation": "(1985) 1 SCC 248", "case_name": "Maneka Gandhi v. Union of India",
            "reporter": "(1985) 1 SCC 248", "title": "Maneka Gandhi", "claim": "Liberty includes travel.", "actual_holding": None,
            "reason": "Potential citation typo", "url": "https://indiankanoon.org/doc/1031794/", "court": "Supreme Court of India",
            "serial_no": 1, "evidence": {}, "brief_locations": ["Mentioned in brief: Para 2, Line 4"], "sources": [],
            "discrepancy": {"kind": "external", "action": "required", "cited": "(1985) 1 SCC 248", "brief_cites": ["(1985) 1 SCC 248"],
                            "court_records": "(1978) 1 SCC 248", "court": "Supreme Court of India", "locations": ["Para 2, Line 4"]}}


def _seed(state, email):
    """A finished run holding one pending typo card and one verified card."""
    verdicts = [_pending(), _good()]
    summary = runs.summarize(verdicts)
    path = state["db_path"]
    run_id = userdb.create_run(email, "brief", "t", 2, 1, "general", path, {"authorities": {"authorities": []}, "hierarchy": "flat", "notes": [], "analysis": None, "mode": "full"})
    userdb.save_state(run_id, email, {"verdicts": verdicts, "unresolved": [], "summary": summary, "authorities": {"authorities": []},
                                      "hierarchy": "flat", "notes": [], "analysis": None, "mode": "full"},
                      status="completed", score=summary["score"], counts=summary, db_path=path)
    return run_id


def test_a_pending_typo_card_withholds_the_score_and_is_not_counted_as_semi_verified():
    s = runs.summarize([_pending(), _good()])
    assert s["score"] is None and s["pending"] == 1 and s["unverified"] == 0 and s["good"] == 1
    assert runs.summarize([_good()])["score"] == 100 and runs.summarize([_good()])["pending"] == 0


def test_the_pdf_is_locked_while_a_typo_awaits_counsel_and_opens_after_accept(env):
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    r = c.get(f"/api/runs/{rid}/pdf", headers=h)
    assert r.status_code == 409 and "needs your decision" in r.json()["detail"]
    before = c.get("/api/me", headers=h).json()["units_left"]
    a = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248",
                                                     "claim": "Liberty includes travel.", "run_id": rid, "citation_id": "c1"}).json()
    assert a["status"] == "resolved" and a["data"]["verdict"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT")
    assert a["summary"]["pending"] == 0 and a["summary"]["score"] is not None
    assert c.get("/api/me", headers=h).json()["units_left"] == before            # Accept costs nothing
    assert c.get(f"/api/history/{rid}", headers=h).json()["rechecks"] == 0       # and never uses the recheck allowance
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 200


def test_keep_original_costs_one_unit_and_ends_fabricated_with_the_diagnostic(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_TRIAL_UNITS", "2")
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    assert c.get("/api/me", headers=h).json()["units_left"] == 2
    r = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1985) 1 SCC 248",
                                                     "claim": "Liberty includes travel.", "run_id": rid, "citation_id": "c1", "strict_original": True}).json()
    assert r["status"] == "resolved" and r["data"]["verdict"] == "FABRICATED_PRECEDENT" and r["units_left"] == 1
    assert r["data"]["reason"].startswith(NOTE) and "(1978) 1 SCC 248" in r["data"]["reason"]
    assert r["data"]["discrepancy"]["kind"] == "declined"
    assert r["summary"]["pending"] == 0 and r["summary"]["score"] == 50          # (1.0 + 0.0) / 2
    run = c.get(f"/api/history/{rid}", headers=h).json()
    assert run["units_charged"] == 2 and run["rechecks"] == 0
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 200


def test_keep_original_with_no_unit_left_is_refused_and_changes_nothing(env):
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    assert userdb.reserve_units(ALICE, userdb.units_available(ALICE, state["db_path"]), state["db_path"])   # spend the trial unit
    r = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1985) 1 SCC 248",
                                                     "claim": "x", "run_id": rid, "citation_id": "c1", "strict_original": True})
    assert r.status_code == 402 and r.json()["detail"] == {"code": "quota_exceeded", "needed": 1, "available": 0, "citations": 1}
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 409           # still pending
    ok = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248",
                                                      "claim": "Liberty includes travel.", "run_id": rid, "citation_id": "c1"})
    assert ok.status_code == 200 and ok.json()["status"] == "resolved"           # Accept is always available


def test_keep_original_is_free_for_the_admin_and_refunds_when_the_lookup_fails(env):
    c, state = env
    adm = login(c, ADMIN)
    rid = _seed(state, ADMIN)
    r = c.post("/api/vet-citation", headers=adm, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1985) 1 SCC 248",
                                                       "claim": "x", "run_id": rid, "citation_id": "c1", "strict_original": True}).json()
    assert r["data"]["verdict"] == "FABRICATED_PRECEDENT" and r["units_left"] is None
    h = login(c, ALICE)
    rid2 = _seed(state, ALICE)
    def down(q):
        raise SearchUnavailable("down")
    state["search_fn"] = down
    left = c.get("/api/me", headers=h).json()["units_left"]
    r2 = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1985) 1 SCC 248",
                                                      "claim": "x", "run_id": rid2, "citation_id": "c1", "strict_original": True}).json()
    assert r2["status"] == "unresolved" and c.get("/api/me", headers=h).json()["units_left"] == left   # the unit comes back


def test_keep_original_only_applies_to_a_card_awaiting_a_decision(env):
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    r = c.post("/api/vet-citation", headers=h, json={"case_name": "Lalita Kumari v. Govt. of U.P.", "reporter": "(2014) 2 SCC 1",
                                                     "claim": "x", "run_id": rid, "citation_id": "c2", "strict_original": True})
    assert r.status_code == 422


# ---------- graph.verify_original ----------
import json  # noqa: E402

from src import db  # noqa: E402
from src.graph import Deps, verify_original  # noqa: E402
from src.types import RawCitation  # noqa: E402


class _Llm:
    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "ok", "finding": "supports",
                                                  "supporting_quote": "", "actual_holding": "x"})})()


def _cit():
    return RawCitation(id="c1", raw_text="65 (1999) DLT 166", case_name="Classic Motors Ltd. v. Maruti Udyog Ltd.", reporter="65 (1999) DLT 166",
                       year=1999, court="Delhi High Court", claimed_holding="The four-factor test applies to economic duress.", serial_no=1)


def _deps(tmp_path, search, doc=None, web=None):
    db.init_db(tmp_path / "v.db")
    return Deps(search_fn=search, client=_Llm(), db_path=tmp_path / "v.db", doc_fn=doc, web_search_fn=web)


def test_verbatim_zero_hits_is_fabricated_with_the_exact_diagnostic(tmp_path):
    seen = []
    d = _deps(tmp_path, lambda q: seen.append(q) or [])
    kind, v, _ = verify_original(_cit(), d, registry="65 (1997) DLT 166", court="Delhi High Court")
    assert kind == "verdict" and v["status"] == "FABRICATED_PRECEDENT"
    assert v["discrepancy_notes"].startswith("Counsel chose to verify original citation 65 (1999) DLT 166; no official reported decision found.")
    assert "65 (1997) DLT 166" in v["discrepancy_notes"] and v["discrepancy"]["kind"] == "declined"
    assert seen == ['site:indiankanoon.org "65 (1999) DLT 166"']          # the string as written, nothing relaxed


def test_a_judgment_whose_header_carries_the_original_string_is_audited_normally(tmp_path):
    text = "Classic Motors Ltd. vs Maruti Udyog Ltd. on 3 March, 1999\nEquivalent citations: 65 (1999) DLT 166\n" + "The Court applied the four-factor test. " * 120
    hit = {"href": "https://indiankanoon.org/doc/5/", "title": "Classic Motors Ltd. vs Maruti Udyog Ltd. on 3 March, 1999", "body": ""}
    kind, v, _ = verify_original(_cit(), _deps(tmp_path, lambda q: [hit], doc=lambda u: text))
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["match_basis"] == "CITATION"


def test_a_hit_that_does_not_carry_the_string_is_not_a_hit(tmp_path):
    text = "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996\nEquivalent citations: 65(1997)DLT166\n" + "x. " * 1000
    hit = {"href": "https://indiankanoon.org/doc/9/", "title": "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996", "body": ""}
    kind, v, _ = verify_original(_cit(), _deps(tmp_path, lambda q: [hit], doc=lambda u: text))
    assert kind == "verdict" and v["status"] == "FABRICATED_PRECEDENT"


def test_a_web_page_naming_the_case_with_the_exact_string_is_a_semi_verified_record(tmp_path):
    web = lambda q: [{"href": "https://www.scconline.com/x", "title": "Classic Motors Ltd. v. Maruti Udyog Ltd.", "body": "65 (1999) DLT 166"}]  # noqa: E731
    kind, v, _ = verify_original(_cit(), _deps(tmp_path, lambda q: [], web=web))
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE"


def test_an_outage_is_never_a_fabrication(tmp_path):
    def down(q):
        raise SearchUnavailable("down")
    assert verify_original(_cit(), _deps(tmp_path, down))[:2] == ("unresolved", "lookup")


# ---------- legacy runs: stored by backends before the `action` flag existed ----------

def _legacy_pending():
    v = _pending()
    del v["discrepancy"]["action"]
    return v


def test_a_legacy_typo_card_without_the_action_flag_is_still_pending():
    s = runs.summarize([_legacy_pending(), _good()])
    assert s["score"] is None and s["pending"] == 1 and s["unverified"] == 0


def test_a_legacy_run_locks_the_pdf_and_both_actions_resolve_it(env):
    c, state = env
    h = login(c, ALICE)
    verdicts = [_legacy_pending(), _good()]
    summary = runs.summarize(verdicts)
    rid = userdb.create_run(ALICE, "brief", "t", 2, 1, "general", state["db_path"], {"authorities": {"authorities": []}, "hierarchy": "flat", "notes": [], "analysis": None, "mode": "full"})
    userdb.save_state(rid, ALICE, {"verdicts": verdicts, "unresolved": [], "summary": summary, "authorities": {"authorities": []},
                                   "hierarchy": "flat", "notes": [], "analysis": None, "mode": "full"},
                      status="completed", score=summary["score"], counts=summary, db_path=state["db_path"])
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 409
    ok = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248",
                                                      "claim": "Liberty includes travel.", "run_id": rid, "citation_id": "c1"}).json()
    assert ok["status"] == "resolved" and ok["summary"]["pending"] == 0 and ok["summary"]["score"] is not None
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 200


# ---------- Citation Corrected During Audit ----------

CORRECTED = {"kind": "corrected", "original_citation": "(1985) 1 SCC 248", "locations": ["Para 2, Line 4"],
             "verified_citation": "(1978) 1 SCC 248", "court": "Supreme Court of India"}
ACCEPT = {"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248", "claim": "Liberty includes travel.", "citation_id": "c1"}


def test_accepting_a_suggestion_records_the_original_citation_from_the_stored_card(env):
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    r = c.post("/api/vet-citation", headers=h, json={**ACCEPT, "run_id": rid, "original_citation": "forged", "discrepancy": {"kind": "corrected"}}).json()
    assert r["data"]["discrepancy"] == CORRECTED and r["data"]["original_citation"] == "(1985) 1 SCC 248"
    assert r["summary"]["pending"] == 0 and r["summary"]["score"] is not None          # a resolved card, not a pending one
    stored = next(v for v in c.get(f"/api/history/{rid}", headers=h).json()["verdicts"] if v["id"] == "c1")
    assert stored["discrepancy"] == CORRECTED and stored["original_citation"] == "(1985) 1 SCC 248"


def test_a_later_ordinary_recheck_keeps_the_corrected_notice(env):
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    c.post("/api/vet-citation", headers=h, json={**ACCEPT, "run_id": rid})
    again = c.post("/api/vet-citation", headers=h, json={**ACCEPT, "run_id": rid}).json()
    assert again["data"]["discrepancy"] == CORRECTED
    other = c.post("/api/vet-citation", headers=h, json={**ACCEPT, "reporter": "(1980) 1 SCC 1", "run_id": rid}).json()
    assert not (other["data"].get("discrepancy") or {}).get("kind") == "corrected"     # a different citation is a different audit


def test_other_paths_never_claim_a_correction(env):
    c, state = env
    h = login(c, ALICE)
    rid = _seed(state, ALICE)
    lalita = c.post("/api/vet-citation", headers=h, json={"case_name": "Lalita Kumari v. Govt. of U.P.", "reporter": "(2014) 2 SCC 1",
                                                          "claim": "x", "run_id": rid, "citation_id": "c2"}).json()
    assert not lalita["data"].get("discrepancy") and not lalita["data"].get("original_citation")
    kept = c.post("/api/vet-citation", headers=h, json={**ACCEPT, "reporter": "(1985) 1 SCC 248", "run_id": rid, "strict_original": True}).json()
    assert kept["data"]["discrepancy"]["kind"] == "declined" and not kept["data"].get("original_citation")


# ---------- end to end: a run produced by the real pipeline, then Accept exactly as the web sends it, then Export ----------

def test_accepting_a_live_typo_suggestion_unlocks_the_pdf(env):
    from tests.test_api import stream
    c, state = env
    text = ("Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996\n\nEquivalent citations: 1997IAD(DELHI)190, 65(1997)DLT166\n\nJUDGMENT\n"
            + "The suit is for a declaration. " * 120)
    hit = {"href": "https://indiankanoon.org/doc/1073965/", "title": "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996", "body": "",
           "docsource": "Delhi High Court"}
    state["search_fn"] = lambda q: [hit] if ("DLT 166" in q and "56 (1997)" not in q and "Clasic" not in q and "Moters" not in q) or "Maruti" in q and "Moters" not in q else []
    state["doc_fn"] = lambda u: text
    h = login(c, ALICE)
    ev, _ = stream(c, h, "The four-factor test applies to economic duress. Clasic Moters Ltd. v. Maruti Udyog Ltd., 56 (1997) DLT 166.")
    done = next(e for e in ev if e["type"] == "completed")
    card = next(e["data"] for e in ev if e["type"] == "citation_resolved")
    assert card["discrepancy"]["kind"] == "external" and done.get("pending") == 1
    rid = ev[0]["run_id"]
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 409
    d = card["discrepancy"]
    r = c.post("/api/vet-citation", headers=h, json={"case_name": d["suggested_case_name"], "reporter": d["court_records"], "claim": card["claim"],
                                                     "fresh": True, "run_id": rid, "citation_id": card["id"], "strict_original": False}).json()
    assert r["status"] == "resolved" and r["data"]["discrepancy"]["kind"] == "corrected" and r["summary"]["pending"] == 0
    stored = c.get(f"/api/history/{rid}", headers=h).json()
    assert not [v for v in stored["verdicts"] if v["verdict"] == "UNVERIFIED_REFERENCE" and (v.get("discrepancy") or {}).get("kind") == "external"], stored["verdicts"]
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 200


def test_two_overlapping_decisions_on_one_run_both_survive(env):
    """Each decision is slow (live lookups). One that finishes while another is still verifying must not be undone by it: the stored run is
    re-read right before a decision is applied, never taken from a snapshot made when the request started."""
    c, state = env
    h = login(c, ALICE)
    verdicts = [_pending("c1"), {**_pending("c3"), "serial_no": 3}, _good("c2")]
    summary = runs.summarize(verdicts)
    base = {"authorities": {"authorities": []}, "hierarchy": "flat", "notes": [], "analysis": None, "mode": "full"}
    path = state["db_path"]
    rid = userdb.create_run(ALICE, "brief", "t", 3, 1, "general", path, base)
    userdb.save_state(rid, ALICE, {"verdicts": verdicts, "unresolved": [], "summary": summary, **base}, status="completed", score=None, counts=summary, db_path=path)
    inner, fired = state["search_fn"], []

    def racing(q):
        if not fired:   # while c1 is being verified, a second decision (c3) completes and is stored
            fired.append(1)
            run = userdb.get_run(rid, ALICE, path)
            resolved = {**_good("c3"), "serial_no": 3}
            new = runs.apply_recheck(run, "c3", resolved)
            userdb.save_state(rid, ALICE, new, score=new["summary"]["score"], counts=new["summary"], db_path=path)
        return inner(q)

    state["search_fn"] = racing
    r = c.post("/api/vet-citation", headers=h, json={"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248",
                                                     "claim": "Liberty includes travel.", "run_id": rid, "citation_id": "c1"}).json()
    assert r["status"] == "resolved" and fired
    stored = c.get(f"/api/history/{rid}", headers=h).json()
    assert runs.pending_count(stored) == 0 and r["summary"]["pending"] == 0
    assert c.get(f"/api/runs/{rid}/pdf", headers=h).status_code == 200
