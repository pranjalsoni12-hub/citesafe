"""The derived taxonomy: citation_status + substance_status, the court analysis and the (initially empty) external resources, exactly in the
specified schema, from the engine's own verdict dict. The engine statuses and scoring are untouched."""
import pytest

from src.taxonomy import derive

KEYS = {"citation_verification", "substance_verification", "court_analysis", "external_resources"}


def v(kind, **extra):
    base = {"verdict": kind, "citation": "(2009) 1 SCC 267", "case_name": "A v. B", "claim": "Counsel says rule X applies.",
            "actual_holding": "The court held rule X applies.", "reason": "ok", "url": "https://indiankanoon.org/doc/1/", "court": "Supreme Court of India",
            "source_anchor": {"para": 52, "line": 3}, "judgment_holding_snippet": "We hold that rule X applies.", "evidence": {}}
    base.update(extra)
    return base


@pytest.mark.parametrize("kind,sub,badge,colour", [
    ("VERIFIED_GOOD_LAW", "PRINCIPLE_MATCHES", "Legal Principle Matches", "emerald"),
    ("RATIO_UNCONFIRMED", "PRINCIPLE_NOT_FOUND", "Principle Not Found in Judgment", "amber"),
    ("MISQUOTED_JUDGMENT", "CONTRARY_RULING", "Contrary Ruling by Court", "rose"),
    ("UNVERIFIED_REFERENCE", "NOT_ASSESSED", "Not Assessed", "slate"),
    ("FABRICATED_PRECEDENT", "NOT_ASSESSED", "Not Assessed", "slate"),
])
def test_every_engine_status_maps_to_a_substance_badge(kind, sub, badge, colour):
    a = derive(v(kind))
    assert set(a) == KEYS
    s = a["substance_verification"]
    assert (s["status"], s["badge_text"], s["badge_color"]) == (sub, badge, colour) and s["tooltip_explanation"]


def test_a_plain_citation_is_verified_and_a_fabricated_one_is_unindexed():
    c = derive(v("VERIFIED_GOOD_LAW"))["citation_verification"]
    assert (c["status"], c["badge_text"], c["badge_color"], c["typo_details"]["has_typo"]) == ("VERIFIED", "Citation Verified", "emerald", False)
    f = derive(v("FABRICATED_PRECEDENT"))["citation_verification"]
    assert (f["status"], f["badge_text"], f["badge_color"]) == ("FABRICATED_OR_UNINDEXED", "Unindexed / Unknown Citation", "rose")


def test_a_corrected_citation_logs_the_correction():
    d = {"kind": "corrected", "original_citation": "56 (1997) DLT 166", "locations": [], "verified_citation": "65 (1997) DLT 166", "court": "Delhi High Court"}
    c = derive(v("VERIFIED_GOOD_LAW", discrepancy=d, original_citation="56 (1997) DLT 166", citation="65 (1997) DLT 166"))["citation_verification"]
    assert c["status"] == "TYPO_CORRECTED" and c["badge_text"] == "Citation Corrected" and c["badge_color"] == "amber"
    t = c["typo_details"]
    assert t["has_typo"] and t["original_citation"] == "56 (1997) DLT 166" and t["corrected_citation"] == "65 (1997) DLT 166"
    assert "56" in t["note"] and "65" in t["note"]


def test_a_pending_typo_card_and_a_name_typo_and_an_internal_discrepancy_are_typo_corrected():
    ext = {"kind": "external", "action": "required", "cited": "56 (1997) DLT 166", "court_records": "65 (1997) DLT 166", "brief_cites": ["56 (1997) DLT 166"],
           "suggested_citation": "Classic Motors Ltd. v. Maruti Udyog Ltd., 65 (1997) DLT 166"}
    a = derive(v("UNVERIFIED_REFERENCE", discrepancy=ext))
    assert a["citation_verification"]["status"] == "TYPO_CORRECTED" and a["citation_verification"]["typo_details"]["corrected_citation"].endswith("65 (1997) DLT 166")
    name = {"kind": "name", "cited": "(2009) 1 SCC 267", "cited_name": "Bogara Polifab", "suggested_case_name": "Boghara Polyfab", "suggested_citation": "Boghara Polyfab, (2009) 1 SCC 267"}
    assert derive(v("VERIFIED_GOOD_LAW", discrepancy=name))["citation_verification"]["status"] == "TYPO_CORRECTED"
    internal = {"kind": "internal", "valid": {"citation": "(2009) 1 SCC 267", "locations": []}, "typos": [{"citation": "(2009) 1 SCC 269", "locations": []}]}
    t = derive(v("VERIFIED_GOOD_LAW", discrepancy=internal))["citation_verification"]
    assert t["status"] == "TYPO_CORRECTED" and t["typo_details"]["original_citation"] == "(2009) 1 SCC 269"


def test_a_matching_principle_points_to_the_paragraph_and_the_correspondence():
    a = derive(v("VERIFIED_GOOD_LAW"))["court_analysis"]
    assert a["what_counsel_argued"] == "Counsel says rule X applies." and a["what_court_actually_held"] == "The court held rule X applies."
    assert a["closest_passage"] == {"text": "We hold that rule X applies.", "paragraph_or_line": "Para 52, Line 3"}
    assert a["diff_analysis"]["is_distortion"] is False and a["diff_analysis"]["summary_of_contrast"]


def test_a_missing_principle_states_why_the_closest_passage_stops_short():
    a = derive(v("RATIO_UNCONFIRMED", judgment_holding_snippet="The court discussed limitation.", actual_holding="The court dealt with limitation."))["court_analysis"]
    assert a["closest_passage"]["text"] == "The court discussed limitation."
    s = a["diff_analysis"]["summary_of_contrast"].lower()
    assert a["diff_analysis"]["is_distortion"] is False and "does not" in s and "closest" in s


def test_a_contrary_ruling_carries_the_redline():
    ops = [{"op": "equal", "text": "the State is"}, {"op": "del", "text": "liable"}, {"op": "ins", "text": "immune"}]
    a = derive(v("MISQUOTED_JUDGMENT", claim="the State is immune", actual_holding="the State is liable", diff_ops=ops))["court_analysis"]["diff_analysis"]
    assert a["is_distortion"] is True and a["counsel_claimed"] == "the State is immune" and a["court_actual_holding"] == "the State is liable"
    assert any(o["op"] == "del" for o in a["text_difference"]) and any(o["op"] == "ins" for o in a["text_difference"])


def test_external_resources_start_empty_with_official_source_and_search_terms():
    e = derive(v("VERIFIED_GOOD_LAW", claim="Section 70 of the Indian Contract Act applies to the State."))["external_resources"]
    assert e["official_sources"] == {"indiankanoon_url": "https://indiankanoon.org/doc/1/", "has_official_court_copy": False, "court_copy_download_url": None}
    assert e["commentary_and_analysis"] == [] and e["suggested_query_terms"][0] == "A v. B"
    assert any("70" in t for t in e["suggested_query_terms"])


def test_an_unverified_or_unindexed_card_has_no_court_analysis_text():
    a = derive(v("UNVERIFIED_REFERENCE", actual_holding=None, judgment_holding_snippet=None, source_anchor=None))["court_analysis"]
    assert a["what_court_actually_held"] is None and a["closest_passage"] == {"text": None, "paragraph_or_line": None}


def test_old_saved_cards_without_new_fields_still_derive():
    a = derive({"verdict": "VERIFIED_GOOD_LAW", "citation": "x", "case_name": "A v. B", "claim": "c", "reason": "r"})
    assert set(a) == KEYS


# ---------- legacy / damaged cards never crash the web or the PDF ----------

JUNK = [None, {}, [], "text", {"verdict": None}, {"verdict": "VERIFIED_GOOD_LAW", "discrepancy": "oops", "source_anchor": "para 3", "diff_ops": "x"},
        {"verdict": "MISQUOTED_JUDGMENT", "claim": None, "actual_holding": None, "diff_ops": None, "discrepancy": None},
        {"verdict": "VERIFIED_GOOD_LAW", "discrepancy": {"kind": "internal", "valid": "(2009) 1 SCC 267", "typos": ["(2009) 1 SCC 269"]}},
        {"verdict": "VERIFIED_GOOD_LAW", "discrepancy": {"kind": "internal", "valid": None, "typos": None}},
        {"verdict": "VERIFIED_GOOD_LAW", "discrepancy": {"kind": "corrected"}, "citation": None},
        {"verdict": "FABRICATED_PRECEDENT", "citation": 5, "claim": 7, "judgment_holding_snippet": {"x": 1}},
        {"verdict": "SOMETHING_NEW", "analysis": "old"}]


@pytest.mark.parametrize("card", JUNK)
def test_derive_never_raises_and_always_returns_every_key(card):
    a = derive(card)
    assert set(a) == KEYS
    assert set(a["citation_verification"]) >= {"status", "badge_text", "badge_color", "tooltip_explanation", "typo_details"}
    assert set(a["substance_verification"]) == {"status", "badge_text", "badge_color", "tooltip_explanation"}
    assert set(a["court_analysis"]) == {"what_counsel_argued", "what_court_actually_held", "closest_passage", "diff_analysis"}
    assert set(a["court_analysis"]["closest_passage"]) == {"text", "paragraph_or_line"}
    assert set(a["external_resources"]) >= {"official_sources", "commentary_and_analysis", "suggested_query_terms"}
    assert isinstance(a["external_resources"]["commentary_and_analysis"], list)


def test_attach_on_a_damaged_card_keeps_working():
    from src.taxonomy import attach
    v = {"verdict": "VERIFIED_GOOD_LAW", "analysis": "old", "case_name": "A v. B"}
    assert set(attach(v)["analysis"]) == KEYS
