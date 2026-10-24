"""The universal clarity upgrade (2026-10-24): a busy lawyer reads every output in seconds, and nothing creates friction when the reasoning is
right. Every rule here is structural; no case, party or brief is named in the code under test."""
import pytest

from src.diff_engine import operator_change, word_diff
from src.verifier import QUOTED_PARAPHRASE_NOTE, verify_citation
from src.vetstream import verdict_dict
from tests.regression.test_quotation_accuracy import JUDGMENT, REAL_CLAIM, Model, retrieved, ssangyong


# ---------- 4. a paraphrase in quotation marks is Paraphrased, with no redline; Altered only when a word that changes the rule differs ----------

def test_a_quoted_paraphrase_of_a_matching_principle_is_paraphrased_with_the_judgments_passage_and_no_redline():
    v = verify_citation(ssangyong(REAL_CLAIM), retrieved(), Model(holding_supported=False, quotation_accuracy="paraphrased"))
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "paraphrased"
    assert v["diff_ops"] is None and v["diff_html"] is None
    assert v["judgment_holding_snippet"] and "patent illegality is not available" in v["judgment_holding_snippet"] and v["source_anchor"]
    assert v["discrepancy_notes"].startswith(QUOTED_PARAPHRASE_NOTE)
    card = verdict_dict(ssangyong(REAL_CLAIM), v)
    assert card["evidence"]["quotation_accuracy"] == "paraphrased" and not card["diff_ops"]


@pytest.mark.parametrize("judgment,quote", [
    ("The authority may extend the period of limitation for sufficient cause shown by the applicant.",
     "The authority shall extend the period of limitation for sufficient cause shown by the applicant."),        # may -> shall
    ("The tribunal shall not entertain an application filed after the period of limitation has expired.",
     "The tribunal shall entertain an application filed after the period of limitation has expired."),           # 'not' dropped
    ("The appeal must be filed within 90 days from the date of receipt of the order of the authority.",
     "The appeal must be filed within 30 days from the date of receipt of the order of the authority."),         # a number changed
])
def test_a_quotation_that_changes_the_rule_is_altered_and_keeps_its_redline(judgment, quote):
    text = ("Facts of the case were recorded at length by the authority below in the order. " * 30) + judgment + " " + \
           ("Costs are left to the parties to bear in the circumstances of the case. " * 30)
    claim = f'The Court held that "{quote}"'
    v = verify_citation(ssangyong(claim), retrieved(text), Model(holding_supported=True, quotation_accuracy="paraphrased"))
    assert v["quotation_accuracy"] == "altered" and v["diff_ops"]


def test_rephrasing_that_keeps_the_negation_modals_and_numbers_is_not_an_operator_change():
    ops, _ = word_diff("available only for domestic arbitrations, and not for international commercial arbitrations",
                       "the ground of patent illegality is not available for international commercial arbitrations")
    assert not operator_change(ops)
    ops, _ = word_diff("the court may condone the delay", "the court shall condone the delay")
    assert operator_change(ops)


def test_the_judgments_context_around_a_quote_is_not_read_as_a_change():
    ops, _ = word_diff("the court may condone the delay", "It is not in dispute. the court may condone the delay. No costs.")
    assert not operator_change(ops)


# ---------- 5. Good Law Status: plain-English later treatment, a real proposition, no registry boilerplate ----------
from src import authority_auditor as aa  # noqa: E402
from tests.regression.test_authority_auditor import CITE, SC, citing, run as audit_run  # noqa: E402

DISTINGUISHING = (f"The facts here differ: the contractor accepted the final payment after a negotiated settlement and not under financial "
                  f"duress. The judgment in {CITE} is distinguished on facts.")


def _distinguished(held, effect="Your proposition remains good law, but opposing counsel may argue the settlement was negotiated.", good=""):
    h = citing(9001, "Union Of India vs Acme Builders on 3 March, 2021", "Delhi High Court", "2021-03-03", "A, B", DISTINGUISHING)
    ans = {"treatment": "DISTINGUISHED", "affects_user_proposition": False, "struck_down_point": "", "still_good_for": good, "reason": "r",
           "later_court_held": held, "effect_on_you": effect}
    return audit_run([h], judge=lambda *a: ans)


def test_a_later_judgment_is_explained_in_plain_english_when_the_excerpt_backs_it():
    b = _distinguished("The later court distinguished the case because the contractor accepted final payment after a negotiated settlement, "
                       "not under financial duress.")
    assert b["treatment_status"] == "CAUTION_DISTINGUISHED"
    assert "negotiated settlement" in b["later_treatment"]["held"] and "opposing counsel" in b["later_treatment"]["effect"]


def test_an_explanation_the_excerpt_does_not_back_is_dropped():
    b = _distinguished("The later court held the arbitration clause void for uncertainty and remanded the dispute to the trial judge.")
    assert b["treatment_status"] == "CAUTION_DISTINGUISHED" and b["later_treatment"] is None


def test_safe_to_cite_for_never_shows_a_docket_fragment():
    b = _distinguished("The later court distinguished the case on a negotiated settlement.", good="ITA 179/2011")
    assert b["safe_to_cite_for"] and "179/2011" not in b["safe_to_cite_for"] and "discharge voucher" in b["safe_to_cite_for"]
    assert aa.proposition_or("the coercion test", "x") == "the coercion test"


def test_the_coverage_line_names_no_registry_act_that_does_not_bear_on_the_case():
    b = _distinguished("The later court distinguished the case on a negotiated settlement.")
    assert b["coverage"] == "Checked against 1 later citing judgment on IndianKanoon (2026-10-21)"


# ---------- 2. the Fortifier: four parts, clean paragraphs, a forum never 'not stated', dates checked before a limitation ground ----------
from src import premium_fortifier as pf  # noqa: E402
from tests.regression.test_premium_fortifier import AUTH, GROUND, IBC, LIM_AUTH, LIMITATION, PETITION, run as fortify_run  # noqa: E402

THREE_YEARS = "The period of limitation for an application under Section 7 is three years from the date the right to apply accrues."


def test_every_ground_has_the_four_parts_a_lawyer_needs():
    b = fortify_run(ground={**GROUND, "gap": "The draft pleads coercion as a fact but never pleads economic duress as a ground in law.",
                            "strategic_impact": "If accepted, the Supplementary Agreement is voidable and the withheld dues become recoverable."})["block"]
    assert b["gap"].startswith("The draft pleads coercion") and b["strategic_impact"].startswith("If accepted")
    assert b["recommended_authority_url"] and b["authority_ratio"] and b["authority_ratio"] in AUTH["excerpt"]
    assert b["mogha_drafted_block"] and "\\n" not in b["mogha_drafted_block"]


def test_missing_gap_and_impact_get_a_plain_sentence_never_a_blank():
    b = fortify_run()["block"]
    assert GROUND["missing_ground"].lower() in b["gap"].lower() and b["strategic_impact"]


def test_a_model_block_with_literal_escapes_becomes_real_paragraphs():
    literal = lambda fmt, g, a: f'THAT it is respectfully submitted that duress applies.\\n\\nBECAUSE the Court held "{AUTH["excerpt"]}"'  # noqa: E731
    block = fortify_run(draft=literal)["block"]["mogha_drafted_block"]
    assert "\\n" not in block and block.split("\n\n")[0] == "THAT it is respectfully submitted that duress applies."


def test_the_forum_is_never_not_stated_and_the_cause_title_is_read_when_no_category_fits():
    assert pf.forum_of("IN THE HIGH COURT OF JUDICATURE AT BOMBAY\nORDINARY ORIGINAL CIVIL JURISDICTION\n") == "High Court of Judicature at Bombay"
    assert pf.forum_of("BEFORE THE INCOME TAX APPELLATE TRIBUNAL, DELHI BENCH 'A'\nITA No. 1/Del/2024\n").startswith("Income Tax Appellate Tribunal")
    assert pf.forum_of("A note on the law of easements.") == ""
    b = fortify_run(text="A note.\n\n" + PETITION.split("\n", 2)[2], ground=GROUND)
    assert b["status"] in ("found", "none") and (b.get("block") or {}).get("forum", "") != "not stated"


def test_the_insertion_reference_ends_on_a_whole_word():
    long_anchor = "THAT the Petitioner had no option but to sign."
    text = PETITION.replace("2. THAT the Petitioner had no option but to sign.", "2. " + long_anchor + " " + "It did so under protest and recorded the protest in writing at once. " * 6)
    b = fortify_run(text=text, ground={**GROUND, "insertion_after": long_anchor + " " + "It did so under protest and recorded the protest in writing at once. " * 6})["block"]
    ref = b["insertion_point_in_draft"]
    inner = ref[ref.index("“") + 1:ref.rindex("”")]
    assert inner.endswith("…") and inner[:-1].split()[-1] in text.split()


def _limitation(**over):
    g = {**LIMITATION, "ground_kind": "limitation", "limitation_claim": "within_time", "period_text": "three years",
         "start_date": "28 August 2023", "end_date": "12 February 2025", **over}
    return pf.fortify(IBC, [], ground_fn=lambda *a: dict(g), draft_fn=None, support_fn=lambda *a: [LIM_AUTH], doc_fn=lambda u: THREE_YEARS)


def test_a_limitation_ground_whose_dates_add_up_is_suggested():
    assert _limitation()["status"] == "found"


@pytest.mark.parametrize("over,phrase", [
    ({"limitation_claim": "barred"}, "dates in the draft do not support it"),        # 534 days is inside three years: not time-barred
    ({"start_date": "1 January 2019"}, "not stated in the draft"),                   # a date the draft never states
    ({"period_text": "ninety days"}, "period"),                                      # a period nobody states
    ({"legal_basis": "Section 19, Limitation Act, 1963"}, "section"),                # an unconfirmed section on a limitation ground
])
def test_a_limitation_ground_the_pipeline_cannot_check_is_never_suggested(over, phrase):
    r = _limitation(**over)
    assert r["status"] == "none" and phrase in r["note"].lower()


# ---------- 1 / 3. one name per section on both surfaces, one excerpt box, never the duplicate column ----------
import pathlib  # noqa: E402
import re as _re  # noqa: E402

from src import report_labels  # noqa: E402


def test_the_web_and_the_pdf_use_the_same_section_names():
    ts = (pathlib.Path(__file__).resolve().parents[2] / "citesafe-web/src/lib/labels.ts").read_text()
    web = dict(_re.findall(r'^\s*([A-Z_]+):\s*"([^"]+)"', ts, _re.M))
    assert web == report_labels.ALL


def test_every_section_the_pdf_prints_is_rendered_on_the_web():
    root = pathlib.Path(__file__).resolve().parents[2] / "citesafe-web/src/components"
    web = " ".join(p.read_text() for p in root.glob("*.tsx"))
    for key in ("EXCERPT", "CASE_ASSIST", "FORTIFIER", "HYGIENE"):
        assert f"LABELS.{key}" in web, key
    for component in ("<AuthorityAuditBlock", "<CaseAssistBlock", "<FortifierBlock", "<HygienePanel"):
        assert component in web, component


# ---------- 6. dockets and decision dates are metadata; a standalone judgment beats a later order that quotes it ----------
from src.extractor import extract_citations  # noqa: E402
from src.retriever import retrieve_canonical  # noqa: E402

TAX = ("In CIT v. Sunbeam Auto Ltd., (2011) 332 ITR 167 (Del); ITA No. 1234/2006 dated 11.09.2009, the High Court held that the replacement "
       "of worn-out dies and moulds is revenue expenditure allowable in the year of purchase.")


def test_a_docket_and_decision_date_next_to_a_reporter_citation_are_metadata_not_the_claim():
    (c,) = extract_citations(TAX)
    assert c["reporter"] == "(2011) 332 ITR 167 (Del)" and c["docket"] == "ITA No. 1234/2006" and c["decided_on"] == "2009-09-11"
    assert "1234/2006" not in c["claimed_holding"] and "11.09.2009" not in c["claimed_holding"]
    assert "revenue expenditure" in c["claimed_holding"]


def test_a_docket_cited_after_the_parties_is_a_citation_of_its_own():
    text = ("In Acme Ltd. v. Union of India, W.P.(C) No. 4567/2019 decided on 3 March 2021, the Court held that a show cause notice is "
            "mandatory before any recovery of the disputed dues.")
    (c,) = extract_citations(text)
    assert c["case_name"] == "Acme Ltd. v. Union of India" and c["reporter"] is None and c["docket"] == "W.P.(C) No. 4567/2019"
    assert c["decided_on"] == "2021-03-03" and c["year"] == 2021        # the decision year, never the filing year of the docket


def test_the_briefs_own_case_number_in_its_heading_is_never_a_citation():
    text = ("IN THE HIGH COURT OF DELHI AT NEW DELHI\nW.P.(C) NO. 1 OF 2026\nMOST RESPECTFULLY SHOWETH:\n\n"
            "1. THAT the Petitioner is aggrieved by the order dated 4 January 2026.\n")
    assert extract_citations(text) == []


SUNBEAM_JUDGMENT = {"href": "https://indiankanoon.org/doc/2009/", "title": "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 11 September, 2009",
                    "docsource": "Delhi High Court"}
LATER_ORDER = {"href": "https://indiankanoon.org/doc/2013/", "title": "Assistant Commissioner vs Bharat Gears Ltd on 5 May, 2013",
               "docsource": "Income Tax Appellate Tribunal - Delhi"}


def _resolve(answer, **kw):
    seen = []

    def search(q):
        seen.append(q)
        return answer(q)
    from src.verifier import title_matches, year_plausible
    accept = lambda h: title_matches("CIT v. Sunbeam Auto Ltd.", h["title"]) and year_plausible(h["title"], 2011)  # noqa: E731
    r = retrieve_canonical("CIT v. Sunbeam Auto Ltd.", kw.pop("reporter", "(2011) 332 ITR 167 (Del)"), search, accept=accept, year=2011,
                           court="Delhi High Court", **kw)
    return r, seen


def test_a_citing_order_from_the_reporter_search_falls_through_to_party_and_docket():
    r, seen = _resolve(lambda q: [SUNBEAM_JUDGMENT] if "1234/2006" in q else [LATER_ORDER], docket="ITA No. 1234/2006")
    assert r["found"] and r["canonical_url"] == SUNBEAM_JUDGMENT["href"] and r["match_basis"] == "DOCKET"
    assert any("1234/2006" in q for q in seen) and "ITR" not in seen[-1]


def test_party_and_decision_date_find_the_judgment_when_there_is_no_docket():
    r, seen = _resolve(lambda q: [SUNBEAM_JUDGMENT] if "11 September, 2009" in q else [LATER_ORDER], decided_on="2009-09-11")
    assert r["found"] and r["canonical_url"] == SUNBEAM_JUDGMENT["href"] and r["match_basis"] == "PARTY_DATE"


def test_party_and_legal_phrase_run_without_the_reporter_year_when_nothing_else_finds_it():
    r, seen = _resolve(lambda q: [SUNBEAM_JUDGMENT] if '"revenue expenditure"' in q else [], reporter=None, phrase="revenue expenditure")
    assert r["found"] and any('"revenue expenditure"' in q and "2011" not in q for q in seen)


def test_the_card_and_the_pdf_show_the_case_number_and_decision_date_as_metadata():
    from src.report_pdf import _case_meta
    (c,) = extract_citations(TAX)
    v = verdict_dict(c, {"status": "VERIFIED_GOOD_LAW", "canonical_title": SUNBEAM_JUDGMENT["title"], "canonical_url": SUNBEAM_JUDGMENT["href"],
                         "discrepancy_notes": "ok", "source": "LIVE_SCRAPE", "court": "Delhi High Court"})
    assert v["docket"] == "ITA No. 1234/2006" and v["decided_on"] == "2009-09-11" and "1234/2006" not in v["claim"]
    assert _case_meta(v) == " &bull; ITA No. 1234/2006 &bull; decided 11 September 2009"


# ---------- 7. recommended authorities whenever a card is vulnerable; commentary only when it is about the point ----------
from src import case_assist, vetstream  # noqa: E402

CLAIM7 = "A discharge voucher signed under economic duress is not a valid accord and satisfaction of the contract."


@pytest.mark.parametrize("card,expected", [
    ({"verdict": "UNVERIFIED_REFERENCE"}, True),                                                          # Semi-Verified: text never read
    ({"verdict": "UNVERIFIED_REFERENCE", "claim": "See also"}, False),                                    # a bare reference asserts nothing
    ({"verdict": "UNVERIFIED_REFERENCE", "discrepancy": {"kind": "external"}}, False),                    # counsel decides the typo first
    ({"verdict": "VERIFIED_GOOD_LAW", "audit": {"reason": "CORROBORATED"}}, True),                        # Pinpoint Not Confirmed
    ({"verdict": "VERIFIED_GOOD_LAW", "authority_audit": {"treatment_status": "CAUTION_DISTINGUISHED"}}, True),
    ({"verdict": "VERIFIED_GOOD_LAW", "authority_audit": {"treatment_status": "BENCH_CONFLICT"}}, True),
    ({"verdict": "VERIFIED_GOOD_LAW", "authority_audit": {"treatment_status": "OVERRULED"}}, False),       # nests the current law instead
    ({"verdict": "VERIFIED_GOOD_LAW", "audit": {"reason": "ADOPTED"}}, False),                            # clean green: no friction
    ({"verdict": "RATIO_UNCONFIRMED"}, True),
])
def test_case_assist_runs_whenever_a_card_is_vulnerable(card, expected):
    assert case_assist.triggered({"claim": CLAIM7, "case_name": "A v. B", **card}) is expected


def test_a_semi_verified_record_gets_a_replacement_search_never_a_pinpoint_inside_it(monkeypatch):
    seen = []
    monkeypatch.setattr(case_assist, "_scenario_b", lambda *a, **k: seen.append("B") or [{"id": "x"}])
    monkeypatch.setattr(case_assist, "_scenario_a", lambda *a, **k: seen.append("A") or {"id": "y"})
    v = {"verdict": "UNVERIFIED_REFERENCE", "claim": CLAIM7, "case_name": "A v. B", "url": "https://indiankanoon.org/doc/5/"}
    cards = case_assist.build_cards(v, doc_fn=lambda u: "the order text " * 500, search_fn=lambda q: [])
    assert cards == [{"id": "x"}] and seen == ["B"]


def test_a_weakening_later_treatment_chains_a_search_for_a_stronger_authority(monkeypatch):
    import asyncio as _asyncio
    import json as _json

    from src.graph import Deps
    from src.types import RawCitation
    good = {"citation_id": "c1", "status": "VERIFIED_GOOD_LAW", "confidence": 0.9, "canonical_title": "A vs B on 1 May, 2000", "source": "LIVE_SCRAPE",
            "canonical_url": "https://indiankanoon.org/doc/7/", "discrepancy_notes": "ok", "court": "Supreme Court of India"}
    monkeypatch.setattr(vetstream, "vet_entity", lambda c, cites, deps, fresh=False: ("verdict", good, {"snippet": "x"}))
    monkeypatch.setattr(vetstream, "audit_eligible", lambda v, deps: True)
    monkeypatch.setattr(vetstream, "authority_audit_for", lambda v, deps: {"treatment_status": "CAUTION_DISTINGUISHED", "treatment_label": "Distinguished"})
    assisted = []

    def assist(v, deps):
        assisted.append(v["authority_audit"]["treatment_status"])
        v.update(case_assist=[{"id": "k"}], case_assist_status="found")
    monkeypatch.setattr(vetstream, "case_assist_for", assist)
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: case_assist.triggered(v))
    wire = []

    async def emit(e):
        wire.append(_json.loads(_json.dumps(e)))
    c = RawCitation(id="c1", raw_text="(2000) 1 SCC 1", case_name="A v. B", reporter="(2000) 1 SCC 1", year=2000, court="Supreme Court of India",
                    claimed_holding=CLAIM7, serial_no=1)
    verdicts, _ = _asyncio.run(vetstream.vet_all([c], Deps(web_search_fn=None), emit))
    assert assisted == ["CAUTION_DISTINGUISHED"] and verdicts[0]["case_assist_status"] == "found"
    assert [e["type"] for e in wire].index("authority_audit") < [e["type"] for e in wire].index("case_assist")
