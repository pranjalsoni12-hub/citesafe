"""The routing door for every authority the product suggests (src/suggestions.py): one shape for all producers, a deterministic precheck
(IndianKanoon document, excerpt in the judgment, name / forum / citation fit), and what any suggestion must be. Pure / fakes only."""
import pytest

from src import suggestions as sg

EX = "The procedure must be right and just and fair and not arbitrary, fanciful or oppressive."
JUDGMENT = ("Maneka Gandhi vs Union Of India on 25 January, 1978\nEquivalent citations: 1978 AIR 597, 1978 SCC (1) 248\n"
            "IN THE SUPREME COURT OF INDIA\n"
            + "Article 21 protects personal liberty. " * 60 + (EX + " ") * 3)
TARGET = {"case_name": "Maneka Gandhi v. Union of India", "reporter": "1978 SCC (1) 248", "court": "Supreme Court of India",
          "url": "https://indiankanoon.org/doc/1766147/"}
CLAIM = "Procedure under Article 21 must be fair, just and reasonable."


def card(**kw):
    return {"id": "c1", "claim": CLAIM, "case_assist": [
        {"type": "SCENARIO_B_REPLACEMENT", "issue_or_ground_anchor": CLAIM, "target_citation": dict(TARGET), "operative_ratio_excerpt": EX,
         "advocate_style_formulation": "It is submitted that procedure must be fair.", "ready_to_insert_draft_text": f'See Maneka: "{EX}"',
         "alternates": [{"target_citation": {**TARGET, "case_name": "Gamma v. Delta", "url": "https://indiankanoon.org/doc/9/"},
                         "operative_ratio_excerpt": "x y z w", "ready_to_insert_draft_text": "alt"}]}], **kw}


def one(**over):
    return {**sg.collect([card()])[0], **over}


def test_collect_puts_every_producer_in_one_shape():
    dead = {"treatment_status": "OVERRULED", "asserted_proposition": CLAIM, "later_treatment": {"held": "The later court held the rule changed.", "effect": "e"},
            "better_alternative": {"case_name": "Navtej Singh Johar v. Union of India", "citation": "(2018) 10 SCC 1",
                                   "url": "https://indiankanoon.org/doc/168671544/", "bench_metric": "Supreme Court of India, Constitution Bench",
                                   "reason_to_substitute": "States the current law on this point."}}
    fort = {"status": "found", "block": {"recommended_authority_name": "Alpha v. Beta", "recommended_authority_citation": "(2019) 7 SCC 55",
                                         "recommended_authority_url": "https://indiankanoon.org/doc/77/", "bench_metric": "Supreme Court of India, Three-Judge Bench",
                                         "authority_excerpt": "A person may have to succumb.", "proposition": "Duress vitiates consent.",
                                         "gap": "g", "strategic_impact": "i", "authority_ratio": "r", "mogha_drafted_block": "THAT x"}}
    out = sg.collect([card(authority_audit=dead)], fort)
    assert [s["source"] for s in out] == ["case_assist", "assist_alternate", "alternative", "fortifier"]
    cs, _, alt, f = out
    assert cs["case_name"] == TARGET["case_name"] and cs["excerpt"] == EX and cs["proposition"] == CLAIM and cs["card_id"] == "c1"
    assert alt["kind"] == "dead_on_point" and alt["court"] == "Supreme Court of India"
    assert alt["proposition"] == "The later court held the rule changed."   # the overruling judgment is checked for the CHANGED rule
    assert f["court"] == "Supreme Court of India" and f["proposition"] == "Duress vitiates consent." and "THAT x" in f["generated"]
    assert sg.collect([card()], {"status": "none", "note": "n"})[-1]["source"] == "assist_alternate"


def test_a_decision_date_is_never_taken_for_a_citation():
    s = sg.collect([{"id": "c", "claim": CLAIM, "case_assist": [{"type": "SCENARIO_B_REPLACEMENT", "target_citation": {**TARGET, "reporter": "decided 12 March, 2021"},
                                                                 "operative_ratio_excerpt": EX}]}])[0]
    assert s["citation"] == ""


@pytest.mark.parametrize("over,doc,status", [
    ({}, JUDGMENT, sg.ROUTED),
    ({"url": "https://example.com/judgment"}, JUDGMENT, sg.UNGROUNDED),                       # no IndianKanoon document behind it
    ({}, "", sg.UNGROUNDED),
    ({"excerpt": "Every agreement is void ab initio whatever the circumstances of the parties."}, JUDGMENT, sg.MISQUOTED),
    ({"case_name": "Lalita Kumari v. Govt. of U.P."}, JUDGMENT, sg.MISMATCH),
    ({"court": "Delhi High Court"}, JUDGMENT, sg.MISMATCH),                                    # a Supreme Court judgment shown as a High Court's
    ({"citation": "1978 SCC (1) 284"}, JUDGMENT, sg.TYPO),                                    # one number off the judgment's own citation
])
def test_the_precheck(over, doc, status):
    s = one(**over)
    assert sg.route(s, lambda url: doc)["status"] == status


def test_a_judgment_that_cannot_be_read_is_unreachable_never_ungrounded():
    def boom(url):
        raise TimeoutError()
    r = sg.route(one(), boom)
    assert r["status"] == sg.UNREACHABLE and sg.precheck_axes(one(), r["status"])["citation"] == "UNRESOLVED"


@pytest.mark.parametrize("cite,result", [("1978 SCC (1) 248", "confirmed"), ("1978 SCC (1) 249", "typo"), ("(2019) 7 SCC 55", "unconfirmed"),
                                         ("", "none"), ("Supreme Court", "none")])
def test_citation_check(cite, result):
    assert sg.citation_check(cite, JUDGMENT) == result


def test_precheck_axes_speak_the_brief_citation_vocabulary():
    s = one()
    assert sg.precheck_axes(s, sg.UNGROUNDED) == {"citation": "FABRICATED_PRECEDENT", "precedent": "NOT_AUDITED", "quotation": "DISTORTED"}
    assert sg.precheck_axes(s, sg.MISQUOTED)["citation"] == "MISQUOTED_JUDGMENT"
    assert sg.precheck_axes(s, sg.MISMATCH) == {"citation": "UNVERIFIED_REFERENCE", "precedent": "NOT_AUDITED", "quotation": "VERBATIM"}


def test_what_every_suggestion_must_be():
    e = sg.expected(one(), "CS-B09")
    assert (e["expected_citation_status"], e["expected_precedent_status"], e["expected_quotation_accuracy"]) == \
        ("VERIFIED_GOOD_LAW", "NO_ADVERSE_TREATMENT_FOUND", "VERBATIM")
    assert "OVERRULED" in e["must_not"]["expected_precedent_status"] and e["critical"] is True
    bare = sg.expected(one(excerpt="", proposition=""))
    assert bare["expected_citation_status"] == "EXISTENCE_CONFIRMED" and bare["expected_quotation_accuracy"] == "NOT_APPLICABLE"


def test_the_suggestion_becomes_a_brief_citation_with_its_excerpt_quoted():
    c = sg.citation_of(one())
    assert c["case_name"] == "Maneka Gandhi v. Union of India" and c["reporter"] == "1978 SCC (1) 248" and c["year"] == 1978
    assert c["claimed_holding"] == f'{CLAIM} The Court held: "{EX}"' and c["court"] == "Supreme Court of India"
