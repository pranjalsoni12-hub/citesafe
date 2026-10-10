"""One legal dispute = one entity = one credit, however many times and under however many citation strings the brief cites it.

Regression for run 2eebc701: 8 raw hits for 6 authorities, a typo twin shown as 'Not checked' beside the same case 'Verified',
Classic Motors missed (its 'volume (year) DLT page' citation was not recognised), and the table header 'Principle' glued
onto a party name."""
import io

import pytest
from pypdf import PdfReader

from src import graph
from src.compilation import Parsed, cluster_entities, parse_text
from src.entities import cluster_indices, near_citations, same_parties
from src.extractor import extract_with_offsets, sanitize_case_name
from src.graph import registry_citation, vet_entity
from src.report_pdf import build_pdf
from src.types import RawCitation
from src.userdb import units_for
from src.vetstream import discrepancy_block, verdict_dict

BRIEF = """II. SUBMISSIONS
A. The certificate was not voluntary
The Respondent signed it under duress, applying the four-factor test in Classic Motors Ltd. v. Maruti Udyog Ltd., 65 (1999) DLT 166.

B. Authorities relied on (see the table at Part V): National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 269; Chairman & MD, NTPC Ltd. v. Reshmi Constructions, Builders & Contractors, (2004) 2 SCC 663 ; Ambica Construction v. Union of India, (2006) 13 SCC 475; and Larsen & Toubro Ltd. v. Puri Construction (P) Ltd., 2025 INSC 529, dated 21.04.2025, affirming that a supplementary agreement extracted from a dependent party is vitiated.

C. Duress and accord
1.\tNational Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 267 — a discharge voucher obtained under duress is not a valid discharge and the dispute stays open.
2.\tState of West Bengal v. B.K. Mondal, AIR 1962 SC 779 — an agreement under economic pressure is voidable.

V. CONSOLIDATED TABLE
Case | Principle
Larsen & Toubro Ltd. v. Puri Construction (P) Ltd., 2025 INSC 523 (SC, 21.04.2025) | A supplementary agreement extracted from a dependent counterparty is vitiated by economic duress.
National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 267 | A discharge voucher obtained under duress is not valid accord and satisfaction.
Major (Retd.) Inder Singh Rekhi v. Delhi Development Authority, (1988) 2 SCC 338 | Cause of action accrues on denial of the final claim.
"""


def _entities(text=BRIEF):
    return parse_text(text)


def test_the_dlt_volume_year_form_is_recognised_as_a_citation():
    found = extract_with_offsets("See Classic Motors Ltd. v. Maruti Udyog Ltd., 65 (1999) DLT 166.")
    assert [c["raw_text"] for c, _, _ in found] == ["65 (1999) DLT 166"]
    assert found[0][0]["court"] == "Delhi High Court" and found[0][0]["case_name"] == "Classic Motors Ltd. v. Maruti Udyog Ltd."


def test_a_table_header_is_never_part_of_a_party_name():
    assert sanitize_case_name("Principle Larsen & Toubro Ltd. v. Puri Construction (P) Ltd.") == "Larsen & Toubro Ltd. v. Puri Construction (P) Ltd."
    names = [c["case_name"] for c, _, _ in extract_with_offsets(BRIEF)]
    assert not any(n.lower().startswith(("principle", "case")) for n in names)


def test_every_raw_mention_of_one_dispute_is_one_entity():
    parsed = _entities()
    names = sorted(c["case_name"] for c in parsed.citations)
    assert parsed.raw_mentions > len(parsed.citations) and len(parsed.citations) == 7   # six authorities + Classic Motors
    assert sum("Boghara" in n for n in names) == 1 and sum("Larsen" in n for n in names) == 1
    assert any("Classic Motors" in n for n in names)
    assert [c["serial_no"] for c in parsed.citations] == list(range(1, 8))   # one running Sr. No. per entity
    assert len(parsed.authorities["authorities"]) == 7


def test_the_variants_and_where_each_is_cited_travel_with_the_entity():
    parsed = _entities()
    by = {c["case_name"].split()[0]: parsed.meta[c["id"]] for c in parsed.citations}
    boghara = {v["citation"]: v for v in by["National"]["variants"]}
    assert set(boghara) == {"(2009) 1 SCC 267", "(2009) 1 SCC 269"}
    assert boghara["(2009) 1 SCC 267"]["count"] == 2 and boghara["(2009) 1 SCC 269"]["count"] == 1
    assert all(v["locations"] for v in boghara.values())
    assert {v["citation"] for v in by["Larsen"]["variants"]} == {"2025 INSC 523", "2025 INSC 529"}


def test_the_most_cited_table_sourced_variant_leads():
    parsed = _entities()
    lead = {c["case_name"].split()[0]: c["reporter"] for c in parsed.citations}
    assert lead["National"] == "(2009) 1 SCC 267" and lead["Larsen"] == "2025 INSC 523"


def test_the_charge_follows_the_entities_not_the_raw_mentions():
    parsed = _entities()
    assert units_for(len(parsed.citations)) == 1 and parsed.raw_mentions >= 9
    many = "\n".join(f"{i}. Maneka Gandhi v. Union of India, (1978) 1 SCC 248 — a law must be fair, just and reasonable." for i in range(12))
    once = parse_text(many)
    assert len(once.citations) == 1 and units_for(len(once.citations)) == 1


@pytest.mark.parametrize("a,b", [("(2009) 1 SCC 267", "(2009) 1 SCC 269"), ("2025 INSC 523", "2025 INSC 529"),
                                 ("65 (1997) DLT 166", "65 (1999) DLT 166"), ("(1997) 65 DLT 166", "65 (1997) DLT 166"),
                                 ("AIR 1962 SC 779", "AIR 1962 SC 778")])
def test_a_one_number_slip_is_the_same_report(a, b):
    assert near_citations(a, b)


@pytest.mark.parametrize("a,b", [("(2009) 1 SCC 267", "(2010) 2 SCC 267"), ("(2009) 1 SCC 267", "AIR 2009 SC 267"),
                                 ("2025 INSC 523", "(2025) 5 SCC 523")])
def test_different_series_or_several_numbers_are_different_reports(a, b):
    assert not near_citations(a, b)


def test_two_decisions_between_the_same_parties_in_different_series_stay_apart():
    items = [("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248"), ("Maneka Gandhi v. Union of India", "AIR 1978 SC 597")]
    assert cluster_indices(items) == [[0], [1]]


def test_a_shared_party_never_merges_different_cases():
    items = [("State of Punjab v. Singh", "AIR 1962 SC 779"), ("State of Gujarat v. Singh", "AIR 1962 SC 780"),
             ("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248"), ("Kesavananda Bharati v. State of Kerala", "(1973) 4 SCC 225")]
    assert cluster_indices(items) == [[0], [1], [2], [3]]
    assert not same_parties("Union of India v. Raj", "Union of India v. Rao")


def test_clustering_does_not_depend_on_citation_order():
    items = [("National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.", "(2009) 1 SCC 269"), ("Ambica Construction v. Union of India", "(2006) 13 SCC 475"),
             ("National Insurance Co. v. Boghara Polyfab (P) Ltd.", "(2009) 1 SCC 267")]
    fwd = {frozenset(items[i][1] for i in g) for g in cluster_indices(items)}
    rev = {frozenset(items[i][1] for i in g) for g in cluster_indices(items[::-1])}
    assert fwd == rev and len(fwd) == 2


def test_abbreviated_and_expanded_party_names_are_one_entity():
    assert same_parties("Inder Singh Rekhi v. DDA", "Major (Retd.) Inder Singh Rekhi v. Delhi Development Authority")


# ---------- reconciliation scenarios (variant resolution) ----------

def _c(cite="(2009) 1 SCC 269"):
    return RawCitation(id="c1", raw_text=cite, case_name="National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.", reporter=cite,
                       year=2009, court="Supreme Court of India", claimed_holding="A discharge voucher obtained under duress is invalid.", serial_no=1)


def _verdict(status="VERIFIED_GOOD_LAW", basis="CITATION", confirmed=True, **kw):
    return {"citation_id": "c1", "status": status, "confidence": 0.9, "canonical_title": "Boghara", "canonical_url": "https://indiankanoon.org/doc/1/",
            "retrieved_text": None, "discrepancy_notes": "ok", "evidence_quote": None, "actual_holding": None, "source": "LIVE_SCRAPE",
            "court": "Supreme Court of India", "match_basis": basis, "citation_confirmed": confirmed, **kw}


def _script(monkeypatch, answers):
    calls = []

    def fake(c, deps, *, fresh=False, brief_cites=None):
        calls.append(c["reporter"])
        return answers[c["reporter"]]
    monkeypatch.setattr(graph, "vet_citation", fake)
    return calls


def test_scenario_a_the_valid_variant_is_audited_and_the_typo_is_reported(monkeypatch):
    calls = _script(monkeypatch, {"(2009) 1 SCC 269": ("typo", {"registry": "(2009) 1 SCC 267", "known": True, "retrieval": {}}, {}),
                                  "(2009) 1 SCC 267": ("verdict", _verdict(), {})})
    kind, v, _ = vet_entity(_c(), ["(2009) 1 SCC 269", "(2009) 1 SCC 267"], None)
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["resolved_citation"] == "(2009) 1 SCC 267"
    assert v["discrepancy"] == {"kind": "internal", "valid": "(2009) 1 SCC 267", "typos": ["(2009) 1 SCC 269"]}
    variants = [{"citation": "(2009) 1 SCC 267", "locations": [{"page": None, "para": 8, "line": 11}]},
                {"citation": "(2009) 1 SCC 269", "locations": [{"page": None, "para": 3, "line": 11}]}]
    block = discrepancy_block(v, variants)
    assert block["valid"]["locations"] == ["Para 8, Line 11"] and block["typos"][0]["locations"] == ["Para 3, Line 11"]
    d = verdict_dict(_c(), v, None, variants)
    assert d["citation"] == "(2009) 1 SCC 267" and d["reporter"] == "(2009) 1 SCC 267"


def test_scenario_a_stops_at_the_first_exact_hit_and_spends_nothing_more(monkeypatch):
    calls = _script(monkeypatch, {"(2009) 1 SCC 267": ("verdict", _verdict(), {}), "(2009) 1 SCC 269": ("verdict", _verdict("FABRICATED_PRECEDENT"), {})})
    _, v, _ = vet_entity(_c("(2009) 1 SCC 267"), ["(2009) 1 SCC 267", "(2009) 1 SCC 269"], None)
    assert calls == ["(2009) 1 SCC 267"] and v["discrepancy"]["typos"] == ["(2009) 1 SCC 269"]


def test_scenario_a_a_failed_twin_never_becomes_a_second_card_or_a_penalty(monkeypatch):
    _script(monkeypatch, {"(2009) 1 SCC 269": ("verdict", _verdict("FABRICATED_PRECEDENT", None, None), {}),
                          "(2009) 1 SCC 267": ("verdict", _verdict(), {})})
    kind, v, _ = vet_entity(_c(), ["(2009) 1 SCC 269", "(2009) 1 SCC 267"], None)
    assert v["status"] == "VERIFIED_GOOD_LAW"


def test_scenario_b_a_near_miss_citation_is_suggested_and_not_audited(monkeypatch):
    r = {"canonical_title": "Classic Motors v. Maruti Udyog", "canonical_url": "https://indiankanoon.org/doc/9/", "docsource": "Delhi High Court"}
    _script(monkeypatch, {"65 (1999) DLT 166": ("typo", {"registry": "65 (1997) DLT 166", "known": False, "retrieval": r}, r)})
    kind, v, _ = vet_entity(_c("65 (1999) DLT 166"), ["65 (1999) DLT 166"], None)
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE" and v["actual_holding"] is None
    assert v["discrepancy"]["kind"] == "external" and v["discrepancy"]["court_records"] == "65 (1997) DLT 166"
    assert "has not been audited" in v["discrepancy_notes"]
    block = discrepancy_block(v, [{"citation": "65 (1999) DLT 166", "locations": [{"page": None, "para": 2, "line": 4}]}])
    assert block == {"kind": "external", "action": "required", "cited": "65 (1999) DLT 166", "brief_cites": ["65 (1999) DLT 166"],
                     "court_records": "65 (1997) DLT 166", "court": "Delhi High Court", "locations": ["Para 2, Line 4"],
                     "suggested_citation": f'{_c()["case_name"]}, 65 (1997) DLT 166', "suggested_case_name": _c()["case_name"]}


def test_scenario_c_a_clean_entity_has_no_discrepancy(monkeypatch):
    _script(monkeypatch, {"(2004) 2 SCC 663": ("verdict", _verdict(), {})})
    _, v, _ = vet_entity(_c("(2004) 2 SCC 663"), ["(2004) 2 SCC 663"], None)
    assert not v.get("discrepancy") and v["status"] == "VERIFIED_GOOD_LAW"


def test_when_every_variant_fails_there_is_one_fabricated_entity_not_two(monkeypatch):
    _script(monkeypatch, {"(2009) 1 SCC 269": ("verdict", _verdict("FABRICATED_PRECEDENT", None, None), {}),
                          "(2009) 1 SCC 267": ("verdict", _verdict("FABRICATED_PRECEDENT", None, None), {})})
    kind, v, _ = vet_entity(_c(), ["(2009) 1 SCC 269", "(2009) 1 SCC 267"], None)
    assert kind == "verdict" and v["status"] == "FABRICATED_PRECEDENT" and not v.get("discrepancy")


def test_a_lookup_outage_on_one_variant_does_not_hide_a_verdict_from_another(monkeypatch):
    _script(monkeypatch, {"(2009) 1 SCC 269": ("unresolved", "lookup", None), "(2009) 1 SCC 267": ("verdict", _verdict(), {})})
    kind, v, _ = vet_entity(_c(), ["(2009) 1 SCC 269", "(2009) 1 SCC 267"], None)
    assert kind == "verdict" and v["resolved_citation"] == "(2009) 1 SCC 267"


def test_registry_citation_reads_the_courts_own_citation_from_the_header():
    text = "Classic Motors vs Maruti Udyog on 3 March, 1997\nEquivalent citations: 65 (1997) DLT 166, 1997 IVAD Delhi 12\n" + "The Court held. " * 200
    assert registry_citation(["65 (1999) DLT 166"], text) == ("65 (1997) DLT 166", False)
    assert registry_citation(["65 (1997) DLT 166"], text) is None                      # already right: nothing to suggest
    sibling = "X vs Y\nEquivalent citations: (2009) 1 SCC 267\n" + "The Court held. " * 200
    assert registry_citation(["(2009) 1 SCC 269", "(2009) 1 SCC 267"], sibling) == ("(2009) 1 SCC 267", True)
    assert registry_citation(["65 (1999) DLT 166"], "short") is None


# ---------- the report ----------

def _text(run):
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages)


def _run(verdicts, unresolved=(), total=None):
    return {"run_id": "2eebc701", "score": 100, "mode": "full", "citations_total": total or len(verdicts) + len(unresolved),
            "verdicts": verdicts, "unresolved": list(unresolved), "authorities": {"authorities": []},
            "summary": {"good": len(verdicts), "unverified": 0, "misquoted": 0, "fabricated": 0, "score": 100}}


def _card(**kw):
    return {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "citation": "(2009) 1 SCC 267", "case_name": "National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.",
            "reporter": "(2009) 1 SCC 267", "title": "Boghara", "claim": "A discharge voucher obtained under duress is invalid.", "actual_holding": None,
            "reason": "The judgment says so.", "url": "https://indiankanoon.org/doc/1/", "court": "Supreme Court of India", "serial_no": 1,
            "brief_locations": ["Mentioned in brief: Para 8, Line 11"], "evidence": {"quotation_accuracy": "paraphrased"}, **kw}


def test_the_pdf_prints_the_internal_discrepancy_notice_once_per_entity():
    d = {"kind": "internal", "valid": {"citation": "(2009) 1 SCC 267", "locations": ["Para 8, Line 11"]},
         "typos": [{"citation": "(2009) 1 SCC 269", "locations": ["Para 3, Line 11"]}]}
    text = " ".join(_text(_run([_card(discrepancy=d)])).split())
    assert "Internal Discrepancy Detected" in text and "Cited as (2009) 1 SCC 269 in the brief at Para 3, Line 11" in text
    assert "Also cited as (2009) 1 SCC 267 in the brief at Para 8, Line 11" in text
    assert "verified the authority using the authentic record ((2009) 1 SCC 267)" in text
    assert "Please correct the typo in your brief before filing" in text
    assert "Total citations checked: 1 of 1" in text and "Not checked" not in text
    assert text.count("Boghara Polyfab") >= 1 and "Mentioned in brief: Para 8, Line 11" in text


def test_the_pdf_refuses_a_pending_typo_and_prints_the_declined_note_and_a_diagnostic_card():
    d = {"kind": "external", "cited": "65 (1999) DLT 166", "brief_cites": ["65 (1999) DLT 166"], "court_records": "65 (1997) DLT 166",
         "court": "Delhi High Court", "locations": ["Para 2, Line 4"]}
    semi = _card(verdict="UNVERIFIED_REFERENCE", citation="65 (1999) DLT 166", case_name="Classic Motors Ltd. v. Maruti Udyog Ltd.",
                 reporter="65 (1999) DLT 166", discrepancy=d, evidence={})
    with pytest.raises(ValueError):
        build_pdf(_run([semi]))
    declined = _card(verdict="FABRICATED_PRECEDENT", citation="65 (1999) DLT 166", case_name="Classic Motors Ltd. v. Maruti Udyog Ltd.", evidence={},
                     reason="Counsel chose to verify original citation 65 (1999) DLT 166; no official reported decision found.",
                     discrepancy={"kind": "declined", "cited": "65 (1999) DLT 166", "court_records": "65 (1997) DLT 166", "court": "Delhi High Court", "locations": []})
    gone = {"id": "c2", "serial_no": 2, "name": "Larsen & Toubro Ltd. v. Puri Construction (P) Ltd.", "citation": "2025 INSC 523", "claim": "x",
            "reason": "IndianKanoon lookup failed", "citations_tried": ["2025 INSC 523", "2025 INSC 529"],
            "brief_locations": ["Mentioned in brief: Para 8, Line 10"]}
    text = " ".join(_text(_run([declined], [gone])).split())
    assert "Counsel kept the original citation (65 (1999) DLT 166)" in text and "Court records locate this case as 65 (1997) DLT 166 (Delhi High Court)" in text
    assert "Citations tried: 2025 INSC 523 ; 2025 INSC 529" in text and "Reason: IndianKanoon lookup failed" in text
    assert "Mentioned in brief: Para 8, Line 10" in text


def test_a_fabricated_card_names_the_brief_pinpoint_and_the_failure_reason():
    fab = _card(verdict="FABRICATED_PRECEDENT", reason="No matching judgment found on IndianKanoon (searched 4 ways).", evidence={})
    text = " ".join(_text(_run([fab])).split())
    assert "Mentioned in brief: Para 8, Line 11" in text and "No matching judgment found on IndianKanoon" in text


def test_indiankanoons_compact_dlt_header_still_yields_the_typo_suggestion():
    """Live Classic Motors: IK prints 'Equivalent citations: ..., 65(1997)DLT166, ...' with no spaces."""
    from src.retriever import citation_in_text
    text = "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996\n\nEquivalent citations: 1997IAD(DELHI)190, 1(1997)CLT65, 65(1997)DLT166, 1997(40)DRJ462\n" + "x. " * 1000
    assert citation_in_text("65 (1999) DLT 166", text) is False and citation_in_text("65 (1997) DLT 166", text) is True
    assert registry_citation(["65 (1999) DLT 166"], text) == ("65 (1997) DLT 166", False)


def test_a_sibling_order_does_not_hide_the_reported_judgment_and_its_typo(tmp_path):
    """Live Classic Motors: the date-windowed search returned an arbitration order of the same parties (no header citations);
    the reported suit judgment (header: 65(1997)DLT166) only surfaces without the window."""
    from src import db
    from src.graph import Deps, _retrieve_one
    sibling = "M/S. Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996\n\nJUDGMENT\n" + "This is a petition under Section 20. " * 120
    reported = ("Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996\n\nEquivalent citations: 1997IAD(DELHI)190, 65(1997)DLT166\n\nJUDGMENT\n"
                + "The suit is for a declaration. " * 120)
    hit = lambda i, t: {"href": f"https://indiankanoon.org/doc/{i}/", "title": t, "body": ""}  # noqa: E731

    def search(q):
        if "fromdate" in q:
            return [hit(892437, "M/S. Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996")]
        return [hit(1073965, "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996"), hit(892437, "M/S. Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996")]

    db.init_db(tmp_path / "s.db")
    d = Deps(search_fn=search, client=None, db_path=tmp_path / "s.db", doc_fn=lambda u: {"892437": sibling, "1073965": reported}[u.rstrip("/").rsplit("/", 1)[-1]])
    c = RawCitation(id="c1", raw_text="65 (1999) DLT 166", case_name="Classic Motors Ltd. v. Maruti Udyog Ltd.", reporter="65 (1999) DLT 166",
                    year=1999, court="Delhi High Court", claimed_holding="four-factor test", serial_no=1)
    kind, r, _ = _retrieve_one(c, d)
    assert kind == "retrieval" and r["canonical_url"].endswith("/1073965/") and r["citation_confirmed"] is False
    assert registry_citation(["65 (1999) DLT 166"], r["snippet"]) == ("65 (1997) DLT 166", False)


# ---------- run 405d0413: the Internal Discrepancy notice must not depend on the cache path ----------

@pytest.mark.parametrize("order", [["(2009) 1 SCC 267", "(2009) 1 SCC 269"], ["(2009) 1 SCC 269", "(2009) 1 SCC 267"]])
def test_a_warm_cache_still_reports_the_internal_discrepancy(monkeypatch, order):
    """Served from the precedent cache a retrieval carries no match_basis and no header check, so nothing ranks as 'exact'; the notice was dropped."""
    warm = _verdict(basis=None, confirmed=None, source="CACHE")
    _script(monkeypatch, {"(2009) 1 SCC 267": ("verdict", dict(warm), {}), "(2009) 1 SCC 269": ("verdict", dict(warm), {})})
    kind, v, _ = vet_entity(_c(order[0]), order, None)
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW"
    assert v["discrepancy"]["kind"] == "internal" and len(v["discrepancy"]["typos"]) == 1
    assert v["discrepancy"]["valid"] == v["resolved_citation"] and v["resolved_citation"] not in v["discrepancy"]["typos"]


def test_a_confirmed_variant_beats_a_cache_sourced_one_for_the_valid_citation(monkeypatch):
    _script(monkeypatch, {"(2009) 1 SCC 269": ("verdict", _verdict(basis=None, confirmed=None, source="CACHE"), {}),
                          "(2009) 1 SCC 267": ("verdict", _verdict(), {})})
    _, v, _ = vet_entity(_c("(2009) 1 SCC 269"), ["(2009) 1 SCC 269", "(2009) 1 SCC 267"], None)
    assert v["discrepancy"] == {"kind": "internal", "valid": "(2009) 1 SCC 267", "typos": ["(2009) 1 SCC 269"]}


def test_no_internal_notice_for_a_semi_verified_or_fabricated_entity(monkeypatch):
    _script(monkeypatch, {"(2009) 1 SCC 269": ("verdict", _verdict("UNVERIFIED_REFERENCE", None, None), {}),
                          "(2009) 1 SCC 267": ("verdict", _verdict("UNVERIFIED_REFERENCE", None, None), {})})
    _, v, _ = vet_entity(_c(), ["(2009) 1 SCC 269", "(2009) 1 SCC 267"], None)
    assert not v.get("discrepancy")


def test_the_pdf_prints_the_corrected_citation_notice_and_pairs_the_labels():
    d = {"kind": "corrected", "original_citation": "65 (1999) DLT 166", "locations": ["Para 2, Line 4"],
         "verified_citation": "65 (1997) DLT 166", "court": "Delhi High Court"}
    good = _card(citation="65 (1997) DLT 166", case_name="Classic Motors Ltd. v. Maruti Udyog Ltd.", discrepancy=d, original_citation="65 (1999) DLT 166")
    semi = _card(id="c2", serial_no=2, verdict="UNVERIFIED_REFERENCE", evidence={}, reason="Seen on a legal digest.")
    ref = _card(id="c3", serial_no=3, evidence={"quotation_accuracy": "reference_only"}, reason="Citation confirmed. The brief quotes no holding.")
    text = " ".join(_text(_run([good, semi, ref])).split())
    assert "Citation Corrected During Audit" in text
    assert "Originally cited in brief as: 65 (1999) DLT 166 at Para 2, Line 4." in text
    assert "Verified against authentic court record: 65 (1997) DLT 166 (Delhi High Court)." in text
    assert "Please update this citation in your brief prior to court filing." in text
    assert text.count("Court Held:") == 1 and text.count("Note: Citation confirmed") == 1       # Verified states what the court held; reference-only says so honestly
    assert "Finding: Seen on a legal digest." in text and "Finding: The judgment says so" not in text
    assert text.count("Claimed in brief:") >= 2
