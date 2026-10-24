"""Static Legislative Registry: a holding the legislature took away is flagged Superseded by Statute BEFORE any cited-by search, but only for
the proposition that relies on the pre-amendment standard. One judgment can be dead on one point and binding on another (ONGC v. Saw Pipes:
'public policy' under s.34 is gone, liquidated damages under s.74 of the Contract Act is not), so every guardrail errs towards NOT flagging."""
import pytest

from src import authority_auditor as aa
from src import statutory_registry as sr

SC = "Supreme Court of India"
SAW = dict(case_name="Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd.", citation="(2003) 5 SCC 705", reporter="(2003) 5 SCC 705", court=SC,
           title="Oil & Natural Gas Corporation Ltd vs Saw Pipes Ltd on 17 April, 2003", url="https://indiankanoon.org/doc/919241/")
BOGHARA = dict(case_name="National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.", citation="(2009) 1 SCC 267", reporter="(2009) 1 SCC 267", court=SC,
               title="National Insurance Co. Ltd vs M/S. Boghara Polyfab Pvt.Ltd on 18 September, 2008", url="https://indiankanoon.org/doc/1243245/")
SBP = dict(case_name="SBP & Co. v. Patel Engineering Ltd.", citation="(2005) 8 SCC 618", reporter="(2005) 8 SCC 618", court=SC,
           title="S.B.P. & Co vs Patel Engineering Ltd. & Anr on 26 October, 2005", url="https://indiankanoon.org/doc/1641452/")
SP_2010 = dict(case_name="Alpha Builders v. Beta Estates", citation="(2010) 4 SCC 99", reporter="(2010) 4 SCC 99", court=SC,
               title="Alpha Builders vs Beta Estates on 3 March, 2010", url="https://indiankanoon.org/doc/5550001/")
SP_2021 = dict(SP_2010, citation="(2021) 4 SCC 99", reporter="(2021) 4 SCC 99", title="Alpha Builders vs Beta Estates on 3 March, 2021",
               url="https://indiankanoon.org/doc/5550002/")

BROAD_PUBLIC_POLICY = ("An award which is contrary to the substantive provisions of law or the terms of the contract is patently illegal and "
                       "opposed to the public policy of India under Section 34.")
LIQUIDATED = "Liquidated damages stipulated in the contract under Section 74 are a genuine pre-estimate, and the party need not prove actual loss."


def card(base, claim, **kw):
    return {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "claim": claim, "judgment_holding_snippet": "the relied-on paragraph", **base, **kw}


def screen(base, claim):
    hit = aa.check_statutory_volatility(card(base, claim), claim)
    return hit["verdict"] if hit else None


# ---------- the pre-flight screen (pure, no model) ----------

@pytest.mark.parametrize("base,claim,expected", [
    (SAW, BROAD_PUBLIC_POLICY, "trigger"),
    (SAW, LIQUIDATED, "bypass"),                                                         # the multi-issue trap: s.74 is untouched
    (SAW, "Under Section 34 the court does not sit in appeal and cannot re-appreciate evidence.", "bypass"),   # the amended law itself
    (SAW, "An award is against public policy only if it offends the fundamental policy of Indian law, justice or morality.", "bypass"),
    (SAW, "A domestic award may be set aside for patent illegality appearing on the face of the award.", "note"),   # codified in s.34(2A)
    (SAW, "Patent illegality is a ground to set aside an award in an international commercial arbitration.", "trigger"),
    (SAW, "After the 2015 Amendment, Saw Pipes no longer governs; " + BROAD_PUBLIC_POLICY, "bypass"),   # counsel already flagged it
    (SAW, BROAD_PUBLIC_POLICY + " This was explained in Ssangyong.", "bypass"),
    (BOGHARA, "A discharge voucher obtained under coercion and economic duress is not a valid discharge by accord and satisfaction, and the "
              "claim remains arbitrable.", "bypass"),                                    # the Ambica proposition: still good law
    (BOGHARA, "At the Section 11 stage, the Chief Justice or his designate may decide whether the claim was settled by accord and satisfaction.",
     "trigger"),
    (BOGHARA, "At the Section 11 stage, accord and satisfaction is left to the arbitral tribunal and the court confines itself to the existence "
              "of the arbitration agreement.", "bypass"),
    (SBP, "The power of the Chief Justice under Section 11(6) to appoint an arbitrator is judicial and not administrative.", "bypass"),
    (SBP, "Under Section 11 the Chief Justice may also decide preliminary issues such as whether the claim is a live claim.", "trigger"),
    (SP_2010, "The relief of specific performance is discretionary and may be refused where damages are an adequate remedy.", "trigger"),
    (SP_2021, "The relief of specific performance is discretionary and may be refused where damages are an adequate remedy.", None),   # post-2018
    (SP_2010, "The grant of an interim injunction is discretionary.", "bypass"),         # injunctions remain discretionary
    (SP_2010, "A plaintiff seeking specific performance must prove continuous readiness and willingness.", "bypass"),
    (SP_2010, "Under the unamended Section 10 specific performance was discretionary.", "bypass"),
])
def test_the_screen(base, claim, expected):
    assert screen(base, claim) == expected


def test_case_identity_never_rests_on_a_short_name():
    other_ongc = dict(case_name="Oil and Natural Gas Corporation Ltd. v. Afcons Gunanusa JV", citation="(2024) 4 SCC 481", reporter="(2024) 4 SCC 481",
                      court=SC, title="Oil And Natural Gas Corporation Ltd. vs Afcons Gunanusa Jv on 4 September, 2023",
                      url="https://indiankanoon.org/doc/777/")
    assert screen(other_ongc, BROAD_PUBLIC_POLICY) is None
    gujarat = dict(other_ongc, case_name="State of Gujarat v. Saw Pipes Ltd.", title="The State Of Gujarat And Anr. vs M/S. Saw Pipes Ltd. on 17 April, 2023",
                   url="https://indiankanoon.org/doc/104455380/", citation="(2023) 6 SCC 1", reporter="(2023) 6 SCC 1")
    assert screen(gujarat, BROAD_PUBLIC_POLICY) is None
    # recognised by its citation alone, or by both parties, when the IndianKanoon id differs
    assert screen(dict(SAW, url="https://indiankanoon.org/doc/1/", case_name="ONGC v. X"), BROAD_PUBLIC_POLICY) == "trigger"
    assert screen(dict(SAW, url="https://indiankanoon.org/doc/1/", citation="", reporter=""), BROAD_PUBLIC_POLICY) == "trigger"


def test_a_multi_clause_claim_splits_the_dead_point_from_the_live_one():
    claim = "In Saw Pipes the Court held that " + BROAD_PUBLIC_POLICY.rstrip(".") + "; and that " + LIQUIDATED
    hit = aa.check_statutory_volatility(card(SAW, claim), claim)
    assert hit["verdict"] == "trigger"
    assert any("public policy" in c for c in hit["triggered"]) and any("Section 74" in c for c in hit["surviving"])
    assert not any("Section 74" in c for c in hit["triggered"])


def test_every_active_entry_is_sourced():
    for e in sr.REGISTRY:
        assert e.act and e.act_number and e.commencement and e.sections and e.override_notice and e.transition_note
        assert e.recognised_in.url.startswith("https://indiankanoon.org/doc/") and e.governing.url.startswith("https://indiankanoon.org/doc/")
        assert e.issues and (e.landmarks or e.class_rule)


# ---------- the audit: model concurrence, block, no citedby spend ----------

def SUP(affects=True):
    return {"treatment": "SUPERSEDED_BY_STATUTE", "affects_user_proposition": affects, "struck_down_point": "", "still_good_for": "",
            "reason": "r", "treated_by": ""}


def run(base, claim, judge, hits=()):
    aa._CACHE.clear()
    searches, prompts = [], []

    def search(q):
        searches.append(q)
        return list(hits)

    def j(*a):
        prompts.append(a)
        return judge(*a) if judge else {}
    b = aa.audit(card(base, claim), doc_fn=lambda u: "X vs Y on 1 May, 2000\nBench: A, B\n\nfiller text", search_fn=search,
                 judge_fn=j if judge else None, today="2026-10-21")
    return b, searches, prompts


def test_saw_pipes_on_broad_public_policy_is_superseded_with_the_act_named_and_no_citedby_search():
    b, searches, prompts = run(SAW, BROAD_PUBLIC_POLICY, lambda *a: SUP())
    assert b["treatment_status"] == "SUPERSEDED_BY_STATUTE" and searches == []
    assert "Arbitration and Conciliation (Amendment) Act, 2015" in b["status_analysis"] and "23 October 2015" in b["status_analysis"]
    assert "post-amendment governing law" in b["status_analysis"]
    assert b["better_alternative"]["url"] == "https://indiankanoon.org/doc/95111828/" and b["citing_judgment"] is None
    assert b["statutory_override"]["act"].startswith("Arbitration and Conciliation") and b["do_not_cite_for"]
    assert "CRITICAL STATUTORY OVERRIDE ALERT" in prompts[0][4] and prompts[0][3] == aa.STATUTORY_EXCERPT


def test_saw_pipes_on_liquidated_damages_bypasses_the_registry_and_is_no_adverse_treatment_found():
    b, searches, prompts = run(SAW, LIQUIDATED, lambda *a: SUP())
    assert b["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND" and searches   # the standard IndianKanoon path ran
    assert "statutory_override" not in b and not b.get("statutory_note")
    assert all(len(p) < 5 or not p[4] for p in prompts)


@pytest.mark.parametrize("judge", [None, lambda *a: SUP(affects=False), lambda *a: {"treatment": "NOT_ADVERSE"}])
def test_without_the_models_concurrence_there_is_never_a_red(judge):
    b, searches, _ = run(SAW, BROAD_PUBLIC_POLICY, judge)
    assert b["treatment_status"] != "SUPERSEDED_BY_STATUTE" and searches
    assert "2015" in b["statutory_note"]                                         # a neutral note, not a status


def test_a_failing_model_never_raises_and_never_flags():
    def boom(*a):
        raise RuntimeError("quota")
    b, _, _ = run(SAW, BROAD_PUBLIC_POLICY, boom)
    assert b["treatment_status"] != "SUPERSEDED_BY_STATUTE"


def test_a_note_issue_runs_the_standard_path_and_carries_the_note():
    b, searches, _ = run(SAW, "A domestic award may be set aside for patent illegality appearing on the face of the award.", lambda *a: SUP())
    assert b["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND" and searches and "34(2A)" in b["statutory_note"]
    assert b["coverage"].endswith("; Static Legislative Registry: Arbitration Amendment 2015")   # the Act bears on this point: named
    assert "Specific Relief" not in b["coverage"]


def test_specific_performance_names_the_2018_act_and_the_transition():
    b, _, _ = run(SP_2010, "The relief of specific performance is discretionary and may be refused where damages are an adequate remedy.",
                  lambda *a: SUP())
    assert b["treatment_status"] == "SUPERSEDED_BY_STATUTE"
    assert "Specific Relief (Amendment) Act, 2018" in b["status_analysis"] and "1 October 2018" in b["status_analysis"]
    assert "Katta Sujatha Reddy" in b["status_analysis"]


def test_the_alert_is_only_in_the_statutory_call():
    assert "CRITICAL STATUTORY OVERRIDE ALERT" not in aa._PROMPT.format(cited="a", claim="b", citing="c", excerpt="d", statutory="")
    alert = aa.statutory_alert("NOTICE TEXT")
    assert "CRITICAL STATUTORY OVERRIDE ALERT: NOTICE TEXT" in aa._PROMPT.format(cited="a", claim="b", citing="c", excerpt="d", statutory=alert)


@pytest.mark.parametrize("ans,verdict,expected", [
    (SUP(), "trigger", "SUPERSEDED_BY_STATUTE"), (SUP(affects=False), "trigger", None), ({"treatment": "OVERRULED", "affects_user_proposition": True},
                                                                                       "trigger", None),
    (SUP(), "note", None), (SUP(), "bypass", None), ({}, "trigger", None)])
def test_decide_statutory(ans, verdict, expected):
    assert aa.decide_statutory(ans, {"verdict": verdict}) == expected


# ---------- PDF ----------

def test_pdf_prints_the_superseded_badge_the_act_and_the_post_amendment_law():
    from tests.regression.test_authority_auditor import _pdf_text, _run_with
    b, _, _ = run(SAW, BROAD_PUBLIC_POLICY, lambda *a: SUP())
    t = _pdf_text(_run_with({**card(SAW, BROAD_PUBLIC_POLICY), "serial_no": 1, "reason": "ok", "evidence": {}, "authority_audit": b}))
    assert "SUPERSEDED BY STATUTE" in t and "Arbitration and Conciliation (Amendment) Act, 2015" in t and "Current law" in t and "Amending Act" in t
    assert "Ssangyong Engineering" in t


def test_pdf_prints_the_statutory_note():
    from tests.regression.test_authority_auditor import _pdf_text, _run_with
    claim = "A domestic award may be set aside for patent illegality appearing on the face of the award."
    b, _, _ = run(SAW, claim, lambda *a: SUP())
    t = _pdf_text(_run_with({**card(SAW, claim), "serial_no": 1, "reason": "ok", "evidence": {}, "authority_audit": b}))
    assert "Statutory note:" in t and "34(2A)" in t and "No adverse treatment found" in t


# ---------- what the block tells the reader (QA 2026-10-21: coverage unstated; 'Do not cite for' repeated the whole brief paragraph) ----------

PLEADED = ("BECAUSE the award is contrary to the substantive provisions of law and the terms of the contract, and is therefore patently illegal and "
           "opposed to the public policy of India under Sec. 34. In Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd., (2003) 5 SCC 705, the "
           "Hon'ble Supreme Court held that \"the concept 'public policy' is considered to be vague, susceptible to a wider meaning\".")


def test_a_registry_hit_states_its_source_and_carries_the_structured_change():
    b, _, _ = run(SAW, PLEADED, lambda *a: SUP())
    assert b["coverage"].startswith("Source: Static Legislative Registry (curated; every entry confirmed on IndianKanoon)")
    o = b["statutory_override"]
    assert o["commencement_text"] == "23 October 2015" and o["what_changed"].startswith("Explanations 1 and 2") and "23 October 2015" in o["applies_to"]
    d = b["do_not_cite_for"]
    assert not d.startswith("BECAUSE") and "Saw Pipes" not in d and "SCC" not in d and '"' not in d and len(d) <= 240
    assert d.startswith("the award is contrary to the substantive provisions of law")


def test_every_other_block_states_what_was_checked():
    # 2026-10-24: the registry is named only when one of its Acts bears on the proposition; here the 2015 Act does not
    b, _, _ = run(SAW, LIQUIDATED, lambda *a: SUP())
    assert b["coverage"] == "Checked against 0 later citing judgments on IndianKanoon (2026-10-21)"
    assert "Legislative Registry" not in b["coverage"] and "Specific Relief" not in b["coverage"]
