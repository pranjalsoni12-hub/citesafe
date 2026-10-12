"""Universal Case Assist: the proposition distiller works for any branch of law, every unconfirmed card always resolves (a card or the uniform
notice), and the result reaches the browser as an event instead of mutating a card that was already sent."""
import asyncio
import copy
import json

import pytest

from src import case_assist as ca
from src import vetstream

# (claim as a brief would phrase it, party-ish / procedural words that must NOT survive, terms or provision that MUST be searched)
DOMAINS = {
    "criminal": ("The Petitioner contends that in Ramesh Kumar v. State of Bihar the High Court ought to quash the FIR under Section 482 CrPC where the "
                 "dispute is purely civil in nature, dated 12.03.2021.", ["petitioner", "ramesh", "bihar", "12.03"], ['section 482']),
    "tax": ("Respondent submits that reassessment under Section 148 of the Income-tax Act is invalid where there is no tangible material, as held on 5th May 2019.",
            ["respondent", "2019", "submits"], ["section 148", "tangible material"]),
    "labour": ("Learned counsel for the appellant argued that retrenchment without compensation under Section 25F of the Industrial Disputes Act is void ab initio.",
               ["appellant", "learned", "argued"], ["section 25f", "retrenchment"]),
    "constitutional": ("2 - ARBITRARINESS AND ARTICLE 14 A. State's Argument The State submits that a classification must have a rational nexus with the object "
                       "sought to be achieved, applying the test of reasonable classification.", ["state's", "submits"], ["article 14", "rational nexus"]),
    "service": ("The Appellant contends that promotion cannot be denied on the ground of a pending departmental inquiry where no charge-sheet has been issued.",
                ["appellant", "contends"], ["pending departmental inquiry"]),
    "regulatory": ("It is submitted by the Respondent that the SEBI may not impose a penalty under Section 15HA without a finding of fraudulent intent.",
                   ["respondent", "submitted"], ["section 15ha"]),
}


@pytest.mark.parametrize("domain", list(DOMAINS))
def test_distiller_keeps_the_legal_rule_and_drops_parties_dates_and_framing(domain):
    claim, banned, wanted = DOMAINS[domain]
    d = ca.distill(claim, case_name="Ramesh Kumar v. State of Bihar")
    blob = " ".join(d["terms"] + d["provisions"] + [d["rule"]]).lower()
    for b in banned:
        assert b not in " ".join(d["terms"] + d["provisions"]).lower(), (domain, b)
    for w in wanted:
        assert w in " ".join(d["terms"] + d["provisions"]).lower() or w in blob, (domain, w, d)
    assert d["rule"] and len(d["terms"]) <= 4


def test_provisions_are_generic_and_normalised():
    assert ca.distill("Section 34 and Article 226 and Order XXXVII Rule 3 apply; see Section 143(3).")["provisions"] == [
        "Section 34", "Article 226", "Order XXXVII Rule 3", "Section 143(3)"]
    assert ca.distill("no statute here")["provisions"] == []


def test_the_distiller_is_deterministic_and_never_raises():
    c = DOMAINS["tax"][0]
    assert ca.distill(c) == ca.distill(c)
    assert ca.distill("")["terms"] == [] and ca.distill(None)["rule"] == ""


def test_party_names_of_the_card_are_stripped_from_the_search():
    d = ca.distill("Sunrise Infra Pvt. Ltd. was denied relief although a written contract for sale exists.", case_name="Sunrise Infra Pvt. Ltd. v. Beta Bank")
    assert "sunrise" not in " ".join(d["terms"]).lower() and "infra" not in " ".join(d["terms"]).lower()


# ---------- canonical model terms widen the SEARCH only ----------

def test_canonical_terms_are_searched_but_never_used_to_corroborate():
    from tests.regression.test_case_assist import ANALYSIS, CLAIM, HIT, HIT_TEXT, UNRELATED, verdict
    seen = []

    def search(q):
        seen.append(q)
        return [HIT] if "supremecourt" in q else []
    # the model offers a canonical doctrine name that the brief never uses; it appears in the query...
    cards = ca.build_cards(verdict(), doc_fn=lambda u: UNRELATED if u.endswith("/1/") else HIT_TEXT, search_fn=search, terms_fn=lambda c: ["limitation accrual"])
    assert seen and "limitation accrual" in seen[0] and cards and cards[0]["type"] == "SCENARIO_B_REPLACEMENT"
    # ...but a judgment that only matches the canonical term (and not the claim's own words) is never accepted
    off = HIT_TEXT.replace(ANALYSIS, "Limitation accrual is discussed in an entirely different setting of tenancy law and eviction. ")
    assert ca.build_cards(verdict(), doc_fn=lambda u: UNRELATED if u.endswith("/1/") else off, search_fn=search, terms_fn=lambda c: ["limitation accrual"]) == []


# ---------- every unconfirmed card resolves ----------

def _unconfirmed(**kw):
    from tests.regression.test_case_assist import verdict
    return {**verdict(), **kw}


def test_resolution_found():
    from tests.regression.test_case_assist import CITED
    v = ca.resolve(_unconfirmed(), doc_fn=lambda u: CITED, search_fn=lambda q: [])
    assert v["case_assist_status"] == "found" and v["case_assist"] and not v.get("case_assist_notice")


def test_resolution_none_gets_the_uniform_notice():
    from tests.regression.test_case_assist import UNRELATED
    v = ca.resolve(_unconfirmed(), doc_fn=lambda u: UNRELATED, search_fn=lambda q: [])
    assert v["case_assist_status"] == "none" and v["case_assist"] == [] and v["case_assist_notice"] == ca.NO_AUTHORITY_NOTICE
    assert ca.NO_AUTHORITY_NOTICE == ("No binding Supreme Court or High Court authority meeting the corroboration threshold was identified for this "
                                      "proposition. Manual primary-record review required.")


def test_resolution_never_blank_when_the_index_fails():
    def boom(u):
        raise OSError("down")
    v = ca.resolve(_unconfirmed(), doc_fn=boom, search_fn=lambda q: [])
    assert v["case_assist_status"] == "none" and v["case_assist_notice"] == ca.UNAVAILABLE_NOTICE


def test_a_card_that_does_not_qualify_gets_no_status():
    v = ca.resolve(_unconfirmed(verdict="VERIFIED_GOOD_LAW"), doc_fn=lambda u: "x", search_fn=lambda q: [])
    assert v.get("case_assist_status") is None and v["case_assist"] == []


def test_principle_not_found_on_any_status_qualifies():
    from tests.regression.test_case_assist import UNRELATED
    v = _unconfirmed(verdict="VERIFIED_GOOD_LAW")
    v["analysis"] = {"substance_verification": {"status": "PRINCIPLE_NOT_FOUND"}}
    assert ca.resolve(v, doc_fn=lambda u: UNRELATED, search_fn=lambda q: [])["case_assist_status"] == "none"


def test_legacy_runs_resolve_on_load():
    from src import userdb
    old = {"verdicts": [{"id": "c1", "verdict": "RATIO_UNCONFIRMED", "claim": "x", "citation": "(2000) 1 SCC 1"},
                        {"id": "c2", "verdict": "VERIFIED_GOOD_LAW", "claim": "x", "citation": "(2000) 1 SCC 2"}]}
    out = userdb.upgrade_legacy(old)["verdicts"]
    assert out[0]["case_assist_status"] == "none" and out[0]["case_assist_notice"] == ca.NO_AUTHORITY_NOTICE
    assert out[1].get("case_assist_status") is None


# ---------- delivery: an event, never a mutation after emit ----------

def _run_vet_all(monkeypatch, assist, *, timeout=None, qualifies=True):
    from src import db
    from src.graph import Deps
    from src.types import RawCitation
    from tests.test_api import Client, search
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    db.init_db(d / "c.db")
    deps = Deps(search_fn=search, client=Client(), db_path=d / "c.db", web_search_fn=lambda q: [])
    c = RawCitation(id="c1", raw_text="(1978) 1 SCC 248", case_name="Maneka Gandhi v. Union of India", reporter="(1978) 1 SCC 248", year=1978,
                    court="Supreme Court of India", claimed_holding="Liberty includes travel abroad.", serial_no=1)
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: qualifies)
    monkeypatch.setattr(vetstream, "case_assist_for", assist)
    if timeout is not None:
        monkeypatch.setattr(vetstream, "CASE_ASSIST_TIMEOUT_S", timeout)
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))   # exactly what a browser would receive

    verdicts, _ = asyncio.run(vetstream.vet_all([c], deps, emit))
    return wire, verdicts


def test_a_slow_assist_arrives_as_an_event_and_the_first_card_says_pending(monkeypatch):
    import time

    def slow(v, deps):
        time.sleep(0.3)
        v["case_assist"] = [{"id": "k1", "type": "SCENARIO_B_REPLACEMENT"}]
        v["case_assist_status"] = "found"
        return v
    wire, verdicts = _run_vet_all(monkeypatch, slow)
    kinds = [e["type"] for e in wire]
    assert kinds.index("citation_resolved") < kinds.index("case_assist")
    first = next(e for e in wire if e["type"] == "citation_resolved")["data"]
    assert first["case_assist_status"] == "pending" and first["case_assist"] == []
    late = next(e for e in wire if e["type"] == "case_assist")
    assert late["id"] == "c1" and late["status"] == "found" and late["cards"][0]["id"] == "k1"
    assert verdicts[0]["case_assist"][0]["id"] == "k1" and verdicts[0]["case_assist_status"] == "found"   # the stored card equals what the browser has


def test_a_timeout_resolves_to_none_with_the_notice_and_a_late_thread_cannot_change_it(monkeypatch):
    import time

    def very_slow(v, deps):
        time.sleep(0.6)
        v["case_assist"] = [{"id": "late"}]
        v["case_assist_status"] = "found"
        return v
    wire, verdicts = _run_vet_all(monkeypatch, very_slow, timeout=0.1)
    ev = next(e for e in wire if e["type"] == "case_assist")
    assert ev["status"] == "none" and ev["cards"] == [] and ev["notice"] in (ca.NO_AUTHORITY_NOTICE, ca.UNAVAILABLE_NOTICE)
    time.sleep(0.8)   # the abandoned thread finishes; it works on a copy
    assert verdicts[0]["case_assist"] == [] and verdicts[0]["case_assist_status"] == "none"


def test_a_failing_assist_still_sends_a_resolution(monkeypatch):
    def boom(v, deps):
        raise RuntimeError("x")
    wire, verdicts = _run_vet_all(monkeypatch, boom)
    assert next(e for e in wire if e["type"] == "case_assist")["status"] == "none" and verdicts[0]["case_assist_status"] == "none"


def test_no_event_is_sent_for_a_card_that_does_not_qualify(monkeypatch):
    wire, verdicts = _run_vet_all(monkeypatch, lambda v, d: v, qualifies=False)
    assert not [e for e in wire if e["type"] == "case_assist"] and verdicts[0].get("case_assist_status") is None
