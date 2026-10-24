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
