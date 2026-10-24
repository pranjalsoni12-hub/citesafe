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
