"""The principle test: a citation is judged on whether ANY paragraph of the judgment (ratio or obiter) endorses, defines or applies the claimed
principle, not on a summary of the whole case. It fails only on three objective grounds: (A) a submission of counsel the bench did not adopt,
(B) rejected or distinguished, (C) absent. Hard-wrapped judgments are read as paragraphs, not as single lines."""
import json
import textwrap

import pytest

from src import case_assist as ca
from src import retrieval, verifier
from src.taxonomy import attach
from src.verifier import _PROMPT, _PROMPT_ADJUDICATE, _PROMPT_QUOTE, make_audit, verify_citation
from tests.test_verifier import FakeClient, cit, ret

CLAIM = ("a discharge voucher obtained under duress, coercion, fraud or undue influence does not constitute a valid discharge of contract by accord "
         "and satisfaction, and the dispute as to its validity remains open for adjudication.")
RULE = ("27. If it found that the discharge voucher had been obtained by fraud, undue influence or coercion, the court will ignore the voucher and "
        "examine the claim on merits; a discharge of contract by accord and satisfaction obtained under duress is not a valid discharge, and the "
        "dispute as to its validity remains open for adjudication before the arbitrator.")
FACTS = "The appellant insurer issued a policy and the claimant raised a claim for loss of goods which was settled on a discharge voucher. " * 12
OTHER = "The statute governs the appointment of arbitrators and the procedure to be followed in making a reference to arbitration. " * 12
DECREE = "The appeal is dismissed. No order as to costs."


def judgment(*paras, wrap=False):
    body = "\n\n".join(paras)
    if wrap:   # every printed line followed by a blank line: how some judgments are stored
        body = "\n\n".join(l for p in paras for l in textwrap.wrap(p, 66) + [""]).strip()
    return "National Insurance Co. vs Boghara Polyfab on 8 January, 2009\n\nJUDGMENT\n\n" + body


def model(finding, quote="", notes="why"):
    return FakeClient({"holding_supported": finding not in ("inverted",), "confidence": 0.9, "notes": notes, "supporting_quote": quote,
                       "actual_holding": "", "finding": finding})


def _cit():
    return {**cit(name="National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.", reporter="(2009) 1 SCC 267", hold=CLAIM), "year": 2009}


def run(text, finding, quote="", notes="why"):
    return verify_citation(_cit(), ret(title="National Insurance Co. vs Boghara Polyfab on 8 January, 2009", snippet=text), model(finding, quote, notes))


def reason(r):
    return (r.get("audit") or {}).get("reason")


# ---------- hard-wrapped judgments are read as paragraphs ----------

def test_a_hard_wrapped_judgment_is_joined_back_into_real_paragraphs():
    t = judgment(FACTS, RULE, OTHER, "28. " + OTHER, wrap=True)
    ps = retrieval.paragraphs(t)
    assert max(len(p.text) for p in ps) > 400 and len(ps) < 25
    assert retrieval.corroborated(t, CLAIM)
    near = retrieval.closest_passage(t, CLAIM)
    assert near["snippet"][0].isupper() and near["snippet"].rstrip().endswith((".", "…")) and near["anchor"]["para"] == 27


def test_normal_paragraph_per_line_text_is_unchanged():
    t = "1. First paragraph of the judgment which is reasonably long and ends properly.\n2. Second paragraph also ends properly with a full stop."
    assert [p.text for p in retrieval.paragraphs(t)] == t.split("\n")


# ---------- verified: the court adopts the rule anywhere ----------

def test_the_rule_adopted_in_a_reasoning_paragraph_is_verified_even_when_the_model_says_not_addressed():
    t = judgment(FACTS, RULE, OTHER, DECREE, wrap=True)
    r = run(t, "not_addressed")
    assert r["status"] == "VERIFIED_GOOD_LAW" and reason(r) == "ADOPTED"
    assert r["audit"]["outcome"] == "VERIFIED" and r["audit"]["title"] == "Principle Verified in Judicial Reasoning"
    assert "Para 27" in r["audit"]["paragraph"] and "obtained by fraud" in r["audit"]["passage"]
    assert "obtained by fraud" in r["judgment_holding_snippet"] and r["source_anchor"]["para"] == 27


def test_an_obiter_adoption_is_enough():
    obiter = ("14. We may add, by way of observation, that where a discharge voucher is obtained under duress, coercion, fraud or undue influence "
              "it is not a valid discharge by accord and satisfaction and the dispute as to its validity remains open for adjudication, in our view.")
    r = run(judgment(FACTS, obiter, OTHER, DECREE), "not_addressed")
    assert r["status"] == "VERIFIED_GOOD_LAW" and reason(r) == "ADOPTED"


def test_a_submission_the_bench_accepts_is_adopted():
    t = judgment(FACTS, "9. Mr. Rao, learned counsel for the appellant, submitted that " + CLAIM, "10. We agree with this submission and hold accordingly.", OTHER, DECREE)
    assert reason(run(t, "not_addressed")) == "ADOPTED"


# ---------- A: counsel's argument trap ----------

COUNSEL = "9. Mr. Rao, learned counsel for the appellant, submitted that " + CLAIM


def test_a_submission_only_is_ratio_unconfirmed_with_the_paragraph():
    r = run(judgment(FACTS, COUNSEL, OTHER, DECREE), "counsel_only", quote=COUNSEL[3:])
    assert r["status"] == "RATIO_UNCONFIRMED" and reason(r) == "COUNSEL_SUBMISSION"
    assert "submission by counsel" in r["audit"]["explanation"] and "not adopted as a finding" in r["audit"]["explanation"] and "Para 9" in r["audit"]["explanation"]


def test_the_model_saying_not_addressed_still_finds_the_counsel_trap_deterministically():
    r = run(judgment(FACTS, COUNSEL, OTHER, DECREE), "not_addressed")
    assert r["status"] == "RATIO_UNCONFIRMED" and reason(r) == "COUNSEL_SUBMISSION"


def test_a_model_support_that_is_only_a_submission_is_not_trusted():
    r = run(judgment(FACTS, COUNSEL, OTHER, DECREE), "supports", quote=COUNSEL[3:])
    assert r["status"] == "RATIO_UNCONFIRMED" and reason(r) == "COUNSEL_SUBMISSION"


def test_a_model_support_stands_when_the_bench_also_adopts_the_rule_elsewhere():
    r = run(judgment(FACTS, COUNSEL, RULE, DECREE), "supports", quote=COUNSEL[3:])
    assert r["status"] == "VERIFIED_GOOD_LAW" and reason(r) == "ADOPTED"


# ---------- B: rejected or distinguished ----------

def test_a_proposition_the_court_rejects_is_ratio_unconfirmed_not_verified():
    rej = ("12. The contention that " + CLAIM.rstrip(".") + " cannot be accepted on the facts of this case, and the decision relied upon is distinguished.")
    r = run(judgment(FACTS, rej, OTHER, DECREE), "rejected", quote=rej[4:])
    assert r["status"] == "RATIO_UNCONFIRMED" and reason(r) == "REJECTED_OR_DISTINGUISHED"
    assert "rejected or distinguished" in r["audit"]["explanation"] and "Para 12" in r["audit"]["explanation"]


def test_a_strict_inversion_with_a_quote_and_a_second_reviewer_is_still_a_contrary_ruling(monkeypatch):
    opposite = "The court held that a discharge voucher signed by the claimant is a complete and valid discharge, whatever the allegation of duress."
    monkeypatch.setattr(verifier, "confirm_inversion", lambda *a, **k: True)
    t = judgment(FACTS, "20. " + opposite, OTHER, DECREE)
    r = run(t, "inverted", quote="")
    j = {"holding_supported": False, "confidence": 0.9, "notes": "n", "supporting_quote": "", "actual_holding": "valid discharge", "finding": "inverted",
         "contradicting_quote": opposite}
    r = verify_citation(_cit(), ret(title="National Insurance Co. vs Boghara Polyfab on 8 January, 2009", snippet=t), FakeClient(j))
    assert r["status"] == "MISQUOTED_JUDGMENT" and r["audit"]["outcome"] == "CONTRARY" and r["audit"]["title"] == "Contrary Ruling"


# ---------- C: absent ----------

def test_a_principle_absent_from_the_text_is_unconfirmed_with_the_models_one_sentence():
    r = run(judgment(FACTS.replace("discharge voucher", "invoice"), OTHER, DECREE), "not_addressed", notes="The judgment examines the appointment of arbitrators")
    assert r["status"] == "RATIO_UNCONFIRMED" and reason(r) == "ABSENT"
    assert r["audit"]["explanation"] == "The judgment examines the appointment of arbitrators. The judgment does not state or apply the specific principle asserted in the brief."


def test_every_verified_or_unconfirmed_result_carries_an_audit_and_it_reaches_the_card():
    from src.vetstream import _verdict_dict
    t = judgment(FACTS, RULE, OTHER, DECREE)
    r = run(t, "supports")
    c = {**_cit(), 'serial_no': 1}
    v = attach(_verdict_dict(c, r))
    assert v["audit"]["outcome"] == "VERIFIED" and v["audit"]["passage"]


@pytest.mark.parametrize("o,r,expect", [("VERIFIED", "ADOPTED", "Principle Verified in Judicial Reasoning"), ("UNCONFIRMED", "COUNSEL_SUBMISSION", "Principle Not Verified"),
                                         ("CONTRARY", "OPPOSITE_RULE", "Contrary Ruling")])
def test_audit_titles(o, r, expect):
    assert make_audit(o, r)["title"] == expect


def test_a_legacy_card_gets_a_derived_audit():
    v = attach({"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "claim": "x", "judgment_holding_snippet": "We hold that x.", "source_anchor": {"para": 5, "line": 1}})
    assert v["audit"]["outcome"] == "VERIFIED" and v["audit"]["paragraph"] == "Para 5, Line 1"


# ---------- prompts ----------

def test_prompts_carry_the_principle_test_and_never_rank_obiter_below_ratio():
    for p in (_PROMPT, _PROMPT_QUOTE):
        assert "ANY paragraph" in p and "obiter dictum" in p and "counsel_only" in p and "rejected" in p
    for p in (_PROMPT, _PROMPT_QUOTE, _PROMPT_ADJUDICATE):
        low = p.lower()
        assert "weaker evidence" not in low and "only when the bench goes on to adopt" not in low


# ---------- attribution ----------

@pytest.mark.parametrize("text,following,expected", [
    ("Mr. Rao, learned counsel, submitted that the voucher is void.", (), "COUNSEL"),
    ("The appellant contends that the voucher is void.", (), "COUNSEL"),
    ("The appellant contends that the voucher is void.", ("We agree with this submission.",), "ADOPTED"),
    ("We are of the view that the voucher is void for duress.", (), "ADOPTED"),
    ("The contention that the voucher is valid cannot be accepted.", (), "REJECTED"),
    ("The voucher was signed on a stamp paper by the claimant.", (), "ADOPTED"),
])
def test_attribution(text, following, expected):
    assert retrieval.attribution(text, following) == expected


# ---------- universal link injection ----------

@pytest.mark.parametrize("href,expected", [("https://indiankanoon.org/doc/1243245/", "https://indiankanoon.org/doc/1243245/"),
                                           ("http://www.indiankanoon.org/doc/1243245/?formInput=x", "https://indiankanoon.org/doc/1243245/"),
                                           ("https://indiankanoon.org/docfragment/1243245/?formInput=x", None), ("https://example.com/doc/1/", None), (None, None)])
def test_canonical_doc_url(href, expected):
    assert ca.canonical_doc_url(href) == expected


def test_every_card_and_alternate_carries_a_qualified_indiankanoon_url():
    from tests.regression.test_case_assist import CITED, HIT, HIT_TEXT, UNRELATED, card_in, verdict
    h2 = {**HIT, "href": "https://indiankanoon.org/doc/88/", "title": "Gamma vs Delta on 3 June, 2010", "docsource": "Supreme Court of India"}
    docs = {"https://indiankanoon.org/doc/1/": UNRELATED, "https://indiankanoon.org/doc/77/": HIT_TEXT, "https://indiankanoon.org/doc/88/": HIT_TEXT}
    c = card_in(verdict(), doc_fn=docs.get, search_fn=lambda q: [HIT, h2] if "supremecourt" in q else [])[0]
    assert c["target_citation"]["url"] == "https://indiankanoon.org/doc/77/" and c["alternates"][0]["target_citation"]["url"] == "https://indiankanoon.org/doc/88/"
    a = card_in(verdict())[0]
    assert a["type"] == "SCENARIO_A_PINPOINT" and a["target_citation"]["url"] == "https://indiankanoon.org/doc/1/"


def test_a_hit_without_a_document_id_is_never_suggested():
    from tests.regression.test_case_assist import HIT, HIT_TEXT, UNRELATED, card_in, verdict
    bad = {**HIT, "href": "https://example.com/somewhere"}
    assert card_in(verdict(), doc_fn=lambda u: UNRELATED if u.endswith("/1/") else HIT_TEXT, search_fn=lambda q: [bad]) == []
