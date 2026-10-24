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
                      ground_fn=lambda d, p, *f: dict(ground), draft_fn=draft, support_fn=support or (lambda *a: [AUTH]), audit_fn=audit)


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


# ---------- generalisation and gates (QA 2026-10-21: 'Breach of Contract' proposed for a suit for breach; section numbers from model memory) ----------

IBC = ("BEFORE THE NATIONAL COMPANY LAW TRIBUNAL, NEW DELHI BENCH\nWRITTEN SUBMISSIONS ON BEHALF OF THE FINANCIAL CREDITOR IN THE APPLICATION "
       "UNDER SECTION 7 OF THE INSOLVENCY AND BANKRUPTCY CODE, 2016\n\n1. The Corporate Debtor defaulted on the instalment due on 30 June 2021.\n\n"
       "2. The Corporate Debtor acknowledged the debt in its audited balance sheet for the financial year 2022-23, signed by its directors on 28 August 2023.\n\n"
       "3. The Application was filed on 12 February 2025.\n")
PLAINT = ("IN THE HIGH COURT OF DELHI (ORIGINAL SIDE)\nCS (COMM) NO. 1 OF 2026\nPLAINT UNDER SECTION 10 OF THE SPECIFIC RELIEF ACT, 1963 READ WITH THE "
          "COMMERCIAL COURTS ACT, 2015\nMOST RESPECTFULLY SHOWETH:\n\n1. THAT the Defendant agreed to sell the premises to the Plaintiff for Rs. 18 crores.\n\n"
          "2. THAT the Plaintiff tendered the balance consideration by demand draft on 3 June 2016, which the Defendant refused.\n\nPRAYER\n"
          "It is prayed that a decree of specific performance be passed.\n")
LIMITATION = {"missing_ground": "Limitation saved by acknowledgement of debt", "legal_basis": "Section 18, Limitation Act, 1963",
              "proposition": "An acknowledgement of debt in a balance sheet signed before the period expires gives a fresh period of limitation.",
              "factual_anchor": "acknowledged the debt in its audited balance sheet for the financial year 2022-23",
              "insertion_after": "The Application was filed on 12 February 2025.", "search_terms": ["acknowledgement", "balance sheet"],
              # 2026-10-24: a limitation ground is suggested only when its dates and period check out
              "ground_kind": "limitation", "limitation_claim": "within_time", "period_text": "three years", "start_date": "28 August 2023",
              "end_date": "12 February 2025"}
LIM_JUDGMENT = "The period of limitation for an application under Section 7 is three years. " 
LIM_EXCERPT = "an entry made in the balance sheet of a corporate debtor would amount to an acknowledgement of liability under Section 18 of the Limitation Act"
LIM_AUTH = {"target": {"case_name": "Asset Reconstruction Co. v. Bishal Jaiswal", "reporter": "(2021) 6 SCC 366", "court": "Supreme Court of India",
                       "url": "https://indiankanoon.org/doc/88/"}, "excerpt": LIM_EXCERPT}


@pytest.mark.parametrize("text,forum", [(IBC, "NCLT (Insolvency and Bankruptcy Code, 2016)"), (PETITION, "Writ court (Article 226)"),
                                        (PLAINT, "Commercial Court (Commercial Courts Act, 2015)"),
                                        ("PETITION UNDER SECTION 34 OF THE ARBITRATION AND CONCILIATION ACT, 1996", "Section 34 court (Arbitration and Conciliation Act, 1996)"),
                                        ("Some note", "")])
def test_the_forum_is_read_from_the_document(text, forum):
    assert pf.detect_forum(text) == forum


def test_the_model_is_told_the_forum_and_walks_forum_prerequisite_gap_hook():
    seen = []
    pf.fortify(IBC, [], ground_fn=lambda d, p, f="": seen.append(f) or dict(LIMITATION), draft_fn=None, support_fn=lambda *a: [LIM_AUTH])
    assert seen == ["NCLT (Insolvency and Bankruptcy Code, 2016)"]
    for k in ("FORUM", "statutory_prerequisite", "factual_anchor"):
        assert k in pf._GROUND_PROMPT


def test_an_ibc_ground_backed_by_its_authority_keeps_its_section_and_uses_numbered_submissions():
    r = pf.fortify(IBC, [], ground_fn=lambda *a: dict(LIMITATION), draft_fn=None, support_fn=lambda *a: [LIM_AUTH], doc_fn=lambda u: LIM_JUDGMENT)
    b = r["block"]
    assert r["status"] == "found" and b["legal_basis"] == "Section 18, Limitation Act, 1963" and not b.get("legal_basis_note")
    assert b["drafting_format"] == "submissions" and b["forum"] == "NCLT (Insolvency and Bankruptcy Code, 2016)"


def test_a_section_number_nobody_states_is_dropped_and_flagged():
    b = run(ground={**GROUND, "legal_basis": "Section 99, Indian Contract Act, 1872"})["block"]
    assert b["legal_basis"] == "Indian Contract Act, 1872" and "Section 99" in b["legal_basis_note"]
    # on a limitation ground an unconfirmed section stops the suggestion altogether
    unsure = {**LIMITATION, "legal_basis": "Section 19, Limitation Act, 1963"}
    r = pf.fortify(IBC, [], ground_fn=lambda *a: dict(unsure), draft_fn=None, support_fn=lambda *a: [LIM_AUTH], doc_fn=lambda u: LIM_JUDGMENT)
    assert r["status"] == "none" and "section was not confirmed" in r["note"]


def test_a_section_stated_in_the_full_judgment_is_kept():
    unsure = {**LIMITATION, "legal_basis": "Section 19, Limitation Act, 1963"}
    b = pf.fortify(IBC, [], ground_fn=lambda *a: dict(unsure), draft_fn=None, support_fn=lambda *a: [LIM_AUTH],
                   doc_fn=lambda u: LIM_JUDGMENT + "... payment made before the expiry under Section 19 of the Limitation Act gives a fresh period ...")["block"]
    assert b["legal_basis"] == "Section 19, Limitation Act, 1963" and not b.get("legal_basis_note")


@pytest.mark.parametrize("title", ["Breach of Contract", "Specific performance of the agreement"])
def test_a_ground_that_is_the_cause_of_action_or_the_relief_is_never_suggested(title):
    g = {**GROUND, "missing_ground": title, "factual_anchor": "tendered the balance consideration by demand draft on 3 June 2016",
         "insertion_after": "PRAYER"}
    r = pf.fortify(PLAINT, [], ground_fn=lambda *a: dict(g), draft_fn=None, support_fn=lambda *a: [AUTH])
    assert r["status"] == "none" and "already" in r["note"]


def test_a_ground_already_pleaded_is_never_suggested():
    g = {**GROUND, "missing_ground": "The Respondent acted arbitrarily"}
    r = run(ground=g)
    assert r["status"] == "none" and "already" in r["note"]
