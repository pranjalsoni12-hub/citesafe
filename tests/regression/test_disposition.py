"""Operative ratio vs ultimate disposition: a party may lose (appeal dismissed, petition rejected, no ground to interfere) while the court's reasoning
affirms exactly the rule that party asserted. The outcome is never evidence about the rule."""
import json

import pytest

from src import verifier
from src.retrieval import bm25_rank, build_context, corroborated, is_disposition, paragraphs, principle_signals, query_terms
from src.types import RawCitation
from src.verifier import _PROMPT, _PROMPT_ADJUDICATE, _PROMPT_QUOTE, _Judgement, rubric_verdict, verify_citation
from tests.regression.test_principle_signals import BENCH, FRAMING, SETTLED, STATUTE, SUBMISSION

DISPOSITIONS = [
    "The appeal is dismissed; we find no ground to interfere with the impugned order.",
    "Petition rejected.", "Decree upheld with costs.", "The Special Leave Petition is dismissed.", "Special Leave Petition is dismissed as withdrawn.",
    "The Criminal Appeal stands dismissed.", "Criminal Appeal stands allowed.", "The Civil Appeal is partly allowed.", "Rule is discharged.",
    "The Rule is made absolute.", "The Section 11 petition is disposed of accordingly.", "Arbitration Petition disposed of.",
    "Writ Petition is dismissed. No order as to costs.", "The impugned judgment is set aside.", "There is no merit in the appeal and it fails.",
    "Pending applications, if any, stand disposed of.", "Ordered accordingly.", "So ordered.",
]


@pytest.mark.parametrize("text", DISPOSITIONS)
def test_indian_appellate_dispositions_are_recognised(text):
    assert is_disposition(text), text


@pytest.mark.parametrize("text", BENCH + SETTLED + FRAMING + SUBMISSION + STATUTE)
def test_a_paragraph_with_ratio_signalling_wording_is_never_a_disposition(text):
    assert principle_signals(text) and not is_disposition(text)


@pytest.mark.parametrize("text", [
    "We are of the view that Section 70 applies and the State is liable for the benefit; the appeal is dismissed.",
    "We have no hesitation in holding that the clause is void. The appeal is dismissed.",
    "The settled position is that a limitation period runs from denial of the claim, and the appeal fails on that ground.",
    ("The High Court examined the agreement, the correspondence and the conduct of the parties over several years, and on that material concluded "
     "that the claim was within time. " * 4) + "The appeal is dismissed.",
])
def test_an_analytical_paragraph_that_ends_with_the_outcome_is_not_a_disposition(text):
    assert not is_disposition(text)


def test_the_invariant_holds_for_every_signalling_text_whatever_it_says():
    for text in BENCH + SETTLED + FRAMING + SUBMISSION + STATUTE:
        assert not (principle_signals(text) and is_disposition(text))
        assert not is_disposition(text + " The appeal is dismissed.") or not principle_signals(text + " The appeal is dismissed.")


# ---------- a disposition never ranks, never corroborates, never accuses ----------

CLAIM = "Interest on delayed payment is payable from the date the amount fell due under the contract."
RULE = "(60) We are of the view that interest on delayed payment is payable from the date the amount fell due under the contract."
FILL = "(%d) The registry listed matter number %d for hearing on a later date in the usual course."


def _judgment(rule=True, disposition="(120) The appeal is dismissed; we find no ground to interfere with the impugned order on delayed payment interest."):
    paras = [FILL % (i, i) for i in range(1, 121)]
    if rule:
        paras[59] = RULE
    paras[-1] = disposition
    return "\n".join(paras + [FILL % (i, i) for i in range(121, 400)])


def test_a_short_disposition_that_repeats_the_claim_words_neither_ranks_nor_corroborates():
    text = _judgment(rule=False)
    assert len(text) > 15_000
    ranked = bm25_rank(paragraphs(text), query_terms(CLAIM))
    assert all(not is_disposition(paragraphs(text)[i].text) for _, _, i in ranked)
    assert not corroborated(text, CLAIM, 15_000)


def test_the_rule_in_the_analysis_is_found_whatever_the_outcome():
    ctx = build_context(_judgment(rule=True), CLAIM, threshold=15_000)
    assert ctx.corroborated and RULE in ctx.text


class Model:
    def __init__(self, **reply):
        self.models = self
        self.reply = {"holding_supported": True, "confidence": 0.9, "notes": "n", "actual_holding": "The court adopts the rule.", "supporting_quote": "", **reply}
        self.prompts = []

    def generate_content(self, **kw):
        self.prompts.append(kw["contents"])
        return type("R", (), {"text": json.dumps(self.reply)})()


PARAPHRASE = "The Supreme Court held that interest is due on late payment from the day the sum became payable under the agreement."


def _cit():
    return RawCitation(id="c1", raw_text="(2012) 5 SCC 100", case_name="A Ltd. v. B Board", reporter="(2012) 5 SCC 100", year=2012,
                       court="Supreme Court of India", claimed_holding=PARAPHRASE, serial_no=1)


def _ret(text):
    return {"found": True, "canonical_url": "https://indiankanoon.org/doc/1/", "canonical_title": "A Ltd. vs B Board on 1 March, 2012", "snippet": text,
            "query_used": "q", "relaxed": False, "hit_count": 1, "docsource": "Supreme Court of India", "match_basis": "CITATION", "citation_confirmed": True}


def test_not_addressed_is_overruled_when_the_dismissed_appeal_analysis_adopts_the_rule():
    v = verify_citation(_cit(), _ret(_judgment(True)), Model(holding_supported=False, finding="not_addressed"))
    assert v["status"] == "VERIFIED_GOOD_LAW"
    assert "interest on delayed payment is payable" in (v["judgment_holding_snippet"] or "")        # the adopted rule is what the card shows


def test_an_inversion_resting_on_the_disposition_sentence_is_never_misquoted():
    j = Model(holding_supported=False, finding="inverted", contradicting_quote="The appeal is dismissed; we find no ground to interfere with the impugned order")
    v = verify_citation(_cit(), _ret(_judgment(True)), j)
    assert v["status"] == "VERIFIED_GOOD_LAW"


def test_the_rubric_ignores_a_disposition_quote_but_keeps_a_real_inversion():
    text = ("(5) The court held that interest on delayed payment is not payable before a demand is made, whatever the contract says. " * 20)
    real = _Judgement(holding_supported=False, confidence=0.9, finding="inverted",
                      contradicting_quote="interest on delayed payment is not payable before a demand is made, whatever the contract says")
    assert rubric_verdict(real, CLAIM, text)[0] is True
    outcome = _Judgement(holding_supported=False, confidence=0.9, finding="inverted", contradicting_quote="The appeal is dismissed. No ground to interfere.")
    assert rubric_verdict(outcome, CLAIM, text + " The appeal is dismissed. No ground to interfere.") == (False, "not_addressed")


def test_a_judgment_that_never_discusses_the_rule_is_still_ratio_unconfirmed():
    text = "\n".join([FILL % (i, i) for i in range(1, 400)] + ["(400) The appeal is dismissed; we find no ground to interfere."])
    v = verify_citation(_cit(), _ret(text), Model(holding_supported=False, finding="not_addressed"))
    assert v["status"] == "RATIO_UNCONFIRMED"


@pytest.mark.parametrize("prompt", [_PROMPT, _PROMPT_QUOTE, _PROMPT_ADJUDICATE])
def test_every_comparison_prompt_states_the_disposition_rule(prompt):
    low = prompt.lower()
    assert "disposition" in low and "never evidence" in low and "dismissed" in low
    assert prompt.startswith(verifier._AUDITOR[:60])
