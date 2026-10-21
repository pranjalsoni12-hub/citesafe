"""Premium Fortifier: one missing ground, anchored in the draft's own facts, backed by an audited Supreme Court authority, drafted in the
draft's own format (Mogha THAT / BECAUSE for pleadings, numbered submissions otherwise). Nothing unanchored or unbacked is ever suggested."""
import pytest

from src import premium_fortifier as pf

PETITION = ("IN THE HIGH COURT OF DELHI\nWRIT PETITION (C) NO. 1 OF 2026\nMOST RESPECTFULLY SHOWETH:\n\n"
            "1. THAT the Petitioner executed the Supplementary Agreement while its admitted dues of Rs. 40 crores were withheld by the Respondent.\n\n"
            "2. THAT the Petitioner had no option but to sign.\n\nGROUNDS\n\nA. BECAUSE the Respondent acted arbitrarily.\n\nPRAYER\n")
SUBMISSIONS = ("WRITTEN SUBMISSIONS ON BEHALF OF THE CLAIMANT\n\n1. The Claimant executed the Supplementary Agreement while its admitted dues of "
               "Rs. 40 crores were withheld by the Respondent.\n\n2. The Respondent acted arbitrarily.\n")
GROUND = {"missing_ground": "Economic duress vitiating the Supplementary Agreement", "legal_basis": "Section 16, Indian Contract Act, 1872",
          "proposition": "An agreement extracted by withholding admitted dues from a financially dependent contractor is voidable for economic duress.",
          "factual_anchor": "executed the Supplementary Agreement while its admitted dues of Rs. 40 crores were withheld by the Respondent",
          "insertion_after": "THAT the Petitioner had no option but to sign.", "search_terms": ["economic duress", "admitted dues"]}
EXCERPT = "A person may sometimes have to succumb to the pressure of the other party to the bargain who is in a stronger position."
AUTH = {"target": {"case_name": "Alpha Infra Ltd. v. Beta Corp", "reporter": "(2019) 7 SCC 55", "court": "Supreme Court of India",
                   "url": "https://indiankanoon.org/doc/77/", "bench_strength": "Three-Judge Bench", "pinpoint_paragraph": "21"}, "excerpt": EXCERPT}


def run(text=PETITION, ground=GROUND, draft=None, support=None, audit=None):
    return pf.fortify(text, [{"case_name": "X v. Y", "claim": "z", "verdict": "VERIFIED_GOOD_LAW", "url": "https://indiankanoon.org/doc/1/"}],
                      ground_fn=lambda d, p: dict(ground), draft_fn=draft, support_fn=support or (lambda *a: [AUTH]), audit_fn=audit)


@pytest.mark.parametrize("text,fmt", [(PETITION, "pleading"), (SUBMISSIONS, "submissions"), ("SPECIAL LEAVE PETITION (CIVIL)\nThe humble petition", "pleading"),
                                      ("STATEMENT OF CLAIM\nThe Claimant states", "submissions"), ("Some note without a heading", "submissions")])
def test_drafting_format_follows_the_document_type(text, fmt):
    assert pf.drafting_format(text) == fmt


def test_a_pleading_gets_a_mogha_block_and_every_schema_key():
    r = run()
    assert r["status"] == "found"
    b = r["block"]
    for k in ("identified_missing_gap", "recommended_authority_name", "recommended_authority_citation", "recommended_authority_url",
              "insertion_point_in_draft", "mogha_drafted_block"):
        assert b[k], k
    assert b["drafting_format"] == "pleading" and pf.format_ok(b["mogha_drafted_block"], "pleading")
    paras = [p for p in b["mogha_drafted_block"].split("\n\n") if p.strip()]
    assert paras[0].startswith("THAT") and any(p.startswith("BECAUSE") for p in paras) and EXCERPT in b["mogha_drafted_block"]
    assert b["recommended_authority_url"] == "https://indiankanoon.org/doc/77/" and "Para 2" in b["insertion_point_in_draft"]


def test_written_submissions_get_numbered_paragraphs_never_that_because():
    b = run(text=SUBMISSIONS, ground={**GROUND, "factual_anchor": "executed the Supplementary Agreement while its admitted dues of Rs. 40 crores were withheld",
                                      "insertion_after": "The Respondent acted arbitrarily."})["block"]
    assert b["drafting_format"] == "submissions" and pf.format_ok(b["mogha_drafted_block"], "submissions")
    assert "THAT" not in b["mogha_drafted_block"] and "BECAUSE" not in b["mogha_drafted_block"]


def test_a_model_draft_that_breaks_the_format_falls_back_to_the_template():
    bad = lambda fmt, g, a: "It is submitted that duress applies.\n\nBECAUSE it does."   # noqa: E731  first paragraph lacks THAT
    b = run(draft=bad)["block"]
    assert pf.format_ok(b["mogha_drafted_block"], "pleading") and EXCERPT in b["mogha_drafted_block"]


def test_a_model_draft_that_puts_invented_words_in_the_courts_mouth_falls_back():
    lying = lambda fmt, g, a: 'THAT duress applies.\n\nBECAUSE the Court held "every supplementary agreement is void ab initio in all cases".'   # noqa: E731
    assert "void ab initio in all cases" not in run(draft=lying)["block"]["mogha_drafted_block"]


def test_a_faithful_model_draft_is_kept():
    good = lambda fmt, g, a: f'THAT it is respectfully submitted that duress applies.\n\nBECAUSE the Court held "{EXCERPT}"'   # noqa: E731
    assert run(draft=good)["block"]["mogha_drafted_block"].startswith("THAT it is respectfully submitted that duress applies.")


@pytest.mark.parametrize("mutate,phrase", [({"factual_anchor": "the Respondent bribed the Petitioner's officers on many occasions"}, "could not be tied"),
                                           ({"missing_ground": ""}, "No additional ground")])
def test_an_unanchored_or_empty_ground_is_never_suggested(mutate, phrase):
    r = run(ground={**GROUND, **mutate})
    assert r["status"] == "none" and phrase in r["note"]


def test_no_authority_or_an_adversely_treated_one_means_no_block():
    assert run(support=lambda *a: [])["status"] == "none"
    r = run(audit=lambda v: {"treatment_status": "OVERRULED"})
    assert r["status"] == "none" and "no adverse later treatment" in r["note"]
    assert run(audit=lambda v: {"treatment_status": "NO_ADVERSE_TREATMENT_FOUND"})["status"] == "found"


def test_no_model_or_a_failing_model_never_raises():
    assert pf.fortify(PETITION, [], ground_fn=None, draft_fn=None, support_fn=lambda *a: [AUTH])["status"] == "none"

    def boom(*a):
        raise RuntimeError("quota")
    assert pf.fortify(PETITION, [], ground_fn=boom, draft_fn=None, support_fn=lambda *a: [AUTH])["status"] == "none"


def test_the_search_is_told_the_models_canonical_terms_and_excludes_the_cited_cases():
    seen = []
    run(support=lambda prop, name, exclude, terms: seen.append((prop, exclude, terms)) or [AUTH])
    prop, exclude, terms = seen[0]
    assert prop == GROUND["proposition"] and "https://indiankanoon.org/doc/1/" in exclude and terms == ["economic duress", "admitted dues"]


@pytest.mark.parametrize("block,fmt,ok", [("THAT a.\n\nBECAUSE b.", "pleading", True), ("A. BECAUSE b.\n\nTHAT c.", "pleading", True),
                                          ("THAT a.\n\nTHAT b.", "pleading", False), ("1. a.\n\n2. b.", "submissions", True), ("a.\n\n2. b.", "submissions", False)])
def test_format_ok(block, fmt, ok):
    assert pf.format_ok(block, fmt) is ok


def test_the_fortifier_is_admin_only_unless_switched_on(monkeypatch):
    class U:
        is_admin = False
    monkeypatch.delenv("CITESAFE_FORTIFY_ALL", raising=False)
    assert pf.fortify_enabled(U()) is False
    monkeypatch.setenv("CITESAFE_FORTIFY_ALL", "1")
    assert pf.fortify_enabled(U()) is True
