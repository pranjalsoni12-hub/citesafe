"""Misquoted means the legal substance is distorted, never merely that a quote was condensed or reworded."""
import json

import pytest

from src.types import RawCitation
from src.verifier import PARAPHRASE_NOTE, QUOTE_DIFFERS_NOTE, QUOTED_PARAPHRASE_NOTE, _PROMPT_QUOTE, quote_in_text, verify_citation
from src.vetstream import verdict_dict

JUDGMENT = ("In the case of international commercial arbitrations the ground of patent illegality is not available for "
            "setting aside an award. The courts below erred. " * 40)


class Model:
    def __init__(self, **reply):
        self.reply = {"holding_supported": True, "confidence": 0.9, "notes": "The judgment holds that patent illegality is "
                      "unavailable for international commercial arbitrations.", "actual_holding": "x", **reply}
        self.calls, self.prompts, self.models = 0, [], self

    def generate_content(self, **kw):
        self.calls += 1
        self.prompts.append(kw["contents"])
        return type("R", (), {"text": json.dumps(self.reply)})()


def retrieved(text=JUDGMENT):
    return {"found": True, "canonical_url": "https://indiankanoon.org/doc/95111828/", "canonical_title":
            "Ssangyong Engineering And Construction Co. Ltd. vs National Highways Authority Of India on 8 May, 2019",
            "snippet": text, "query_used": "q", "relaxed": False, "hit_count": 1, "docsource": "Supreme Court of India",
            "match_basis": "CITATION", "citation_confirmed": True}


def ssangyong(claim):
    return RawCitation(id="c1", raw_text="(2019) 15 SCC 131", case_name="Ssangyong Engineering & Construction Co. Ltd. v. NHAI",
                       reporter="(2019) 15 SCC 131", year=2019, court="Supreme Court of India", claimed_holding=claim, serial_no=1)


INVERTED = {"finding": "inverted", "contradicting_quote": "the ground of patent illegality is not available for setting aside an award"}
REAL_CLAIM = ('In Ssangyong, the Hon\'ble Supreme Court authoritatively held that: "the ground of patent illegality is available '
              'only for domestic arbitrations, and not for international commercial arbitrations."')


def test_the_reported_failure_a_condensed_quote_the_model_found_substantively_right_is_verified():
    # exactly what the live model did: it found the principle but said the wording was absent (holding_supported False)
    m = Model(holding_supported=False, quotation_accuracy="paraphrased")
    v = verify_citation(ssangyong(REAL_CLAIM), retrieved(), m)
    # the words differ but no word that changes the rule does: Paraphrased, the court's own passage, no redline (2026-10-24)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "paraphrased"
    assert v["diff_html"] is None and v["discrepancy_notes"].startswith(QUOTED_PARAPHRASE_NOTE) and m.calls == 1


def test_a_distorted_quote_is_misquoted():
    claim = 'The Court held that "patent illegality is a ground available in every international commercial arbitration without limit".'
    v = verify_citation(ssangyong(claim), retrieved(), Model(holding_supported=False, quotation_accuracy="distorted", **INVERTED))
    assert v["status"] == "MISQUOTED_JUDGMENT" and v["quotation_accuracy"] == "distorted"


def test_a_distorted_verdict_the_pipeline_cannot_back_with_evidence_is_not_misquoted():
    claim = 'The Court held "patent illegality is a ground available in every international commercial arbitration without limit".'
    no_such_passage = {"finding": "inverted", "contradicting_quote": "the court expressly forbade every ground of review whatsoever"}
    v = verify_citation(ssangyong(claim), retrieved(), Model(holding_supported=False, quotation_accuracy="distorted", **no_such_passage))
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "altered"


def test_words_found_in_the_judgment_are_verbatim_after_one_stance_check():
    claim = 'The Court observed "the ground of patent illegality is not available for setting aside an award" clearly.'
    m = Model(holding_supported=False)
    v = verify_citation(ssangyong(claim), retrieved(), m)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "verbatim" and m.calls == 1   # the stance check only


def test_an_unquoted_proposition_supported_by_the_judgment_is_paraphrased():
    v = verify_citation(ssangyong("The Court held that patent illegality is unavailable for international commercial arbitrations."),
                        retrieved(), Model())
    assert v["quotation_accuracy"] == "paraphrased" and v["status"] == "VERIFIED_GOOD_LAW"


def test_a_proposition_about_something_alien_to_the_case_is_misquoted():
    claim = "The Supreme Court held that tribunals possess unfettered discretionary power to rewrite contract terms."
    v = verify_citation(ssangyong(claim), retrieved(), Model(holding_supported=False, finding="alien_subject"))
    assert v["status"] == "MISQUOTED_JUDGMENT" and v["quotation_accuracy"] == "distorted"


@pytest.mark.parametrize("reply,expected", [
    ({"holding_supported": True}, ("VERIFIED_GOOD_LAW", "altered")),     # an older reply with no accuracy field
    ({"holding_supported": False}, ("VERIFIED_GOOD_LAW", "altered")),           # no finding, no evidence: never an accusation
    ({"holding_supported": False, **INVERTED}, ("MISQUOTED_JUDGMENT", "distorted")),
    ({"holding_supported": True, "quotation_accuracy": "nonsense"}, ("VERIFIED_GOOD_LAW", "altered")),
    ({"holding_supported": False, "quotation_accuracy": "Paraphrased "}, ("VERIFIED_GOOD_LAW", "altered")),
])
def test_odd_model_replies_degrade_safely(reply, expected):
    claim = 'The Court held "patent illegality may be raised against awards in other proceedings entirely" in this matter.'
    v = verify_citation(ssangyong(claim), retrieved(), Model(**reply))
    assert (v["status"], v["quotation_accuracy"]) == expected


def test_the_prompt_says_condensing_is_not_misquoting_and_defines_all_three_values():
    for needle in ('"verbatim"', '"paraphrased"', '"distorted"', "is NOT a misquotation", "LEGAL SUBSTANCE", "impartial judicial auditor",
                   "DIRECT INVERSION", "FALSE ATTRIBUTION", "NEVER"):
        assert needle in _PROMPT_QUOTE, needle


def test_accuracy_appears_in_the_evidence_block_for_quoted_and_narrative_claims():
    claim = ssangyong(REAL_CLAIM)
    quoted = verdict_dict(claim, verify_citation(claim, retrieved(), Model(quotation_accuracy="paraphrased")))
    assert quoted["evidence"]["quotation_accuracy"] == "paraphrased" and quoted["verdict"] == "VERIFIED_GOOD_LAW" and not quoted["diff_html"]
    plain = ssangyong("The Court held that patent illegality is unavailable for international commercial arbitrations.")
    assert verdict_dict(plain, verify_citation(plain, retrieved(), Model()))["evidence"]["quotation_accuracy"] == "paraphrased"


def test_the_overlap_threshold_is_ninety_percent():
    base = "the court must act fairly and reasonably in all such cases before it"
    text = (base + ". ") * 20
    assert quote_in_text(base, text)
    assert not quote_in_text("the court need never act fairly or reasonably in any case before it", text)


def test_the_hard_gates_still_short_circuit_with_zero_model_calls():
    m = Model()
    tribunal = {**retrieved(), "docsource": "Income Tax Appellate Tribunal - Delhi"}
    v = verify_citation(ssangyong(REAL_CLAIM), tribunal, m)
    assert v["status"] == "UNVERIFIED_REFERENCE" and m.calls == 0
    later = {**retrieved(), "canonical_title": "Ssangyong Engineering vs NHAI on 3 May, 2024"}
    assert verify_citation(ssangyong(REAL_CLAIM), later, m)["status"] == "UNVERIFIED_REFERENCE" and m.calls == 0


def test_a_quote_is_judged_against_the_passages_that_discuss_it_not_a_generic_excerpt():
    from src.excerpts import focused_excerpt
    filler = "The appellant filed the matter on a date and the respondent replied through counsel in due course. " * 400
    key = ("An arbitral award arising out of arbitrations other than international commercial arbitrations may also be set "
           "aside if it is vitiated by patent illegality appearing on the face of the award. ")
    text = filler + key + filler
    ex = focused_excerpt(text, "the ground of patent illegality is available only for domestic arbitrations, and not for international "
                               "commercial arbitrations")
    assert "other than international commercial arbitrations" in ex and len(ex) < 6000
    assert focused_excerpt(filler, "patent illegality international commercial arbitrations") == ""


def test_the_model_receives_the_focused_passages_in_quote_mode():
    key = ("An arbitral award arising out of arbitrations other than international commercial arbitrations may also be set aside "
           "if it is vitiated by patent illegality appearing on the face of the award. ")
    text = ("The appellant filed the matter on a date and the respondent replied through counsel in due course. " * 500) + key
    m = Model(holding_supported=False, quotation_accuracy="paraphrased")
    verify_citation(ssangyong(REAL_CLAIM), retrieved(text), m)
    assert "other than international commercial arbitrations" in m.prompts[0]
