"""Document Hygiene & Polish: read-only, deterministic findings about a brief (model-output leftovers, placeholders, inconsistent nomenclature,
statutory citation format). Never rewrites the brief, never calls a model, never flags text quoted from a judgment."""
import pytest

from src import hygiene


def kinds(text):
    return [f["kind"] for f in hygiene.scan(text)]


def texts(text, kind=None):
    return [f["text"] for f in hygiene.scan(text) if kind in (None, f["kind"])]


# ---------- LLM artifacts and placeholders ----------

@pytest.mark.parametrize("s", ["Here is the draft of the written submissions.", "As an AI language model, I cannot give legal advice.",
                               "Certainly! Here is the revised argument.", "I hope this helps with your brief.",
                               "As of my last knowledge update the position is settled.", "```\nGround 1\n```", "## Ground 1", "The **Contractor** failed to pay.",
                               "Dated: [insert date]", "Filed for [Client Name]", "TODO: check this", "lorem ipsum dolor sit amet", "Amount of Rs. [●] only"])
def test_leftovers_are_flagged(s):
    assert any(k in ("ai_artifact", "placeholder") for k in kinds(s)), s


@pytest.mark.parametrize("s", ["The Court observed that 'as an AI model' is not a phrase found in any statute.",
                               "The tribunal held “I cannot assist the appellant in this regard” and dismissed the claim.",
                               "The Contractor failed to pay the running bill under Clause 43.", "Section 34 of the Arbitration and Conciliation Act, 1996."])
def test_legal_prose_and_quoted_judgment_text_are_not_flagged(s):
    assert not [f for f in hygiene.scan(s) if f["kind"] in ("ai_artifact", "placeholder")], s


# ---------- nomenclature ----------

def test_mixed_capitalisation_of_a_party_term_is_flagged_with_the_dominant_form():
    t = ("The Claimant filed the claim. The Claimant relied on Clause 43. The claimant also sought interest. Thereafter the Claimant rested.")
    f = [x for x in hygiene.scan(t) if x["kind"] == "nomenclature"]
    assert len(f) == 1 and f[0]["text"] == "claimant" and "Claimant" in f[0]["suggestion"]


def test_consistent_usage_is_not_flagged():
    assert not [f for f in hygiene.scan("The Claimant filed. The Claimant relied. The Respondent denied. The Respondent appealed.") if f["kind"] == "nomenclature"]
    assert not [f for f in hygiene.scan("the claimant is a company. the claimant sued.") if f["kind"] == "nomenclature"]


def test_a_sentence_initial_capital_is_not_inconsistency():
    assert not [f for f in hygiene.scan("The claimant sued. Claimant then amended the plaint. The claimant lost.") if f["kind"] == "nomenclature"]


def test_honble_spellings_are_unified():
    f = [x for x in hygiene.scan("Before the Hon'ble Court. The Honourable Tribunal. The Hon'ble Board.") if x["kind"] == "nomenclature"]
    assert any("Honourable" in x["text"] for x in f)
    assert not [x for x in hygiene.scan("The Hon'ble Court and the Hon'ble Tribunal.") if x["kind"] == "nomenclature"]


def test_a_malformed_honble_is_flagged():
    assert any(x["text"].lower().startswith("honble") or "hon ble" in x["text"].lower() for x in hygiene.scan("The Honble Court held.") if x["kind"] == "nomenclature")


# ---------- statutory format ----------

@pytest.mark.parametrize("s,bad,good", [("Section 16 clause 3 applies.", "Section 16 clause 3", "Section 16(3)"),
                                        ("under Section 16, sub-section (3) of the Act", "Section 16, sub-section (3)", "Section 16(3)"),
                                        ("see Sec. 34 of the Act", "Sec. 34", "Section 34"), ("u/s 11 of the Act", "u/s 11", "Section 11"),
                                        ("Article 21 of Constitution", "of Constitution", "of the Constitution"),
                                        ("sub section (2) applies", "sub section", "sub-section")])
def test_statutory_format_is_flagged_with_the_standard_form(s, bad, good):
    f = [x for x in hygiene.scan(s) if x["kind"] == "statute_format"]
    assert f and bad in f[0]["text"] and good in f[0]["suggestion"], s


@pytest.mark.parametrize("s", ["Section 16(3) of the Contract Act", "Article 21 of the Constitution", "Section 34 of the Arbitration and Conciliation Act, 1996",
                               "Order XXXVII Rule 3(5) CPC", "Section 154 Cr.P.C."])
def test_correct_citations_are_untouched(s):
    assert not [f for f in hygiene.scan(s) if f["kind"] == "statute_format"], s


# ---------- shape ----------

def test_findings_carry_a_location_severity_and_suggestion_and_the_text_is_never_rewritten():
    t = "1. Intro.\n\n2. Before the Hon'ble Court. Here is the draft of the plea under Sec. 16.\n"
    before = t
    f = hygiene.scan(t)
    assert t == before and f
    for x in f:
        assert {"kind", "severity", "text", "location", "suggestion"} <= set(x) and x["severity"] in ("high", "medium", "low")
    assert any(x["location"] and "Para 2" in x["location"] for x in f)


def test_scan_is_deterministic_bounded_and_safe():
    t = "Sec. 5 and Sec. 6. " * 400
    assert hygiene.scan(t) == hygiene.scan(t) and len(hygiene.scan(t)) <= hygiene.MAX_FINDINGS
    assert hygiene.scan("") == [] and hygiene.scan(None) == []


def test_runs_store_hygiene_and_legacy_runs_default_to_empty():
    from src import userdb
    assert userdb.upgrade_legacy({"verdicts": []})["hygiene"] == []


def test_a_recheck_keeps_the_runs_hygiene_findings():
    from src import runs
    run = {"verdicts": [{"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "evidence": {}}], "unresolved": [], "mode": "full",
           "hygiene": [{"kind": "placeholder", "severity": "high", "text": "[insert date]", "location": None, "suggestion": "x"}]}
    assert runs.apply_recheck(run, "c1", {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "evidence": {}})["hygiene"] == run["hygiene"]
