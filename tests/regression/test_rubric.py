"""The audit rubric: Misquoted only for a proven direct inversion or false attribution; synthesis and doctrine are Paraphrased.
Report ee000938 flagged NTPC v. Reshmi and Inder Singh Rekhi as Misquoted for semantic pedantry; this guards that."""
import json

import pytest

from src import verifier
from src.runs import summarize
from src.types import RawCitation
from src.verifier import (ALIEN_OVERLAP, _PROMPT, _PROMPT_QUOTE, _confirm_inversion_impl, rubric_verdict, verify_citation, _Judgement)

NTPC_CLAIM = ("recognising, by reference to the maxim necessitas non habet legem, that a contractor dependent on release of admitted dues "
              "to discharge bank/financial liabilities may be left with no option but to sign a final bill or no-demand certificate under "
              "the employer's dictate, and that such a certificate, if shown to be a product of necessity or coercion, does not foreclose "
              "further claims.")
REKHI_CLAIM = "Cause of action in a running-account contract accrues on completion and denial of the final claim, not piecemeal."
NTPC_TEXT = ("The contractor, dependent on release of admitted dues to discharge its bank liabilities, signed the no demand certificate "
             "under the employer's dictate. Necessitas non habet legem was noticed. The High Court held the claims arbitrable and the "
             "appeal against that view is dismissed. " * 12)
REKHI_TEXT = ("In a running account contract the cause of action accrues when the claimant makes a claim that is denied, even if the final "
              "bill is not prepared, rather than on completion of the work. Limitation runs from the denial of the claim. " * 12)


class Model:
    def __init__(self, **reply):
        self.reply = {"holding_supported": True, "confidence": 0.9, "notes": "n", "actual_holding": "The judgment holds x.", **reply}
        self.calls, self.prompts, self.models = 0, [], self

    def generate_content(self, **kw):
        self.calls += 1
        self.prompts.append(kw["contents"])
        return type("R", (), {"text": json.dumps(self.reply)})()


def cit(name, rep, claim):
    return RawCitation(id="c1", raw_text=rep, case_name=name, reporter=rep, year=int(rep[1:5]) if rep.startswith("(") else 2004,
                       court="Supreme Court of India", claimed_holding=claim, serial_no=1)


def ret(title, text):
    return {"found": True, "canonical_url": "https://indiankanoon.org/doc/1/", "canonical_title": title, "snippet": text, "query_used": "q",
            "relaxed": False, "hit_count": 1, "docsource": "Supreme Court of India", "match_basis": "CITATION", "citation_confirmed": True}


NTPC = (cit("NTPC Ltd v. Reshmi Constructions", "(2004) 2 SCC 663", NTPC_CLAIM),
        ret("Chairman & M.D., N.T.P.C. Ltd vs M/S. Reshmi Constructions, Builders & ... on 5 January, 2004", NTPC_TEXT))
REKHI = (cit("Inder Singh Rekhi v. DDA", "(1988) 2 SCC 338", REKHI_CLAIM), ret("Major (Retd.) Inder Singh Rekhi vs Delhi Development Authority on 1 Jan, 1988", REKHI_TEXT))

# the replies the live model gave (and the ones a stricter model might give) when it is being pedantic
PEDANTIC = [
    {"holding_supported": False, "finding": "not_addressed", "notes": "The court does not address the proposition; it only notes the maxim."},
    {"holding_supported": False},                                                   # an old-style reply with no finding at all
    {"holding_supported": False, "finding": "inverted", "contradicting_quote": "an unrelated sentence the court never wrote"},
    {"holding_supported": False, "finding": "alien_subject"},                      # but the judgment is plainly about the same subject
]


@pytest.mark.parametrize("reply", PEDANTIC)
@pytest.mark.parametrize("case", [NTPC, REKHI], ids=["NTPC-2004-2-SCC-663", "Rekhi-1988-2-SCC-338"])
def test_the_two_reported_citations_are_verified_paraphrased_whatever_the_model_is_pedantic_about(case, reply):
    v = verify_citation(case[0], case[1], Model(**reply))
    # the judgment itself carries the claim's terms together, so even the model's own 'not addressed' cannot demote it (src/retrieval.corroborated)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "paraphrased"


def test_the_brief_scores_100_when_all_six_authorities_are_verified():
    verdicts = [{"verdict": "VERIFIED_GOOD_LAW"} for _ in range(6)]
    assert summarize(verdicts)["score"] == 100


def test_not_addressed_is_ratio_unconfirmed_amber_with_the_required_notice_not_green_and_not_red():
    elsewhere = ret(NTPC[1]["canonical_title"], "The court examined the limitation period for the suit and the maintainability of the writ only. " * 40)
    v = verify_citation(NTPC[0], elsewhere, Model(finding="not_addressed"))
    assert v["status"] == "RATIO_UNCONFIRMED" and v["quotation_accuracy"] == "unconfirmed"
    assert v["discrepancy_notes"] == ("Citation confirmed in official records, but the asserted legal proposition could not be verified in the "
                                      "court's holding. Pinpoint verification required.")
    assert v["source_anchor"] is None and v["judgment_holding_snippet"] is None       # nothing was located, so nothing is shown as located


def test_a_snippet_only_read_that_says_not_addressed_is_also_ratio_unconfirmed():
    v = verify_citation(NTPC[0], ret("Chairman & M.D., N.T.P.C. Ltd vs M/S. Reshmi Constructions, Builders & ... on 5 January, 2004", "Short snippet about limitation only."),
                        Model(finding="not_addressed"))
    assert v["status"] == "RATIO_UNCONFIRMED"


def test_ratio_unconfirmed_earns_half_credit_everywhere():
    from src.graph import SCORE_WEIGHTS, compute_audit_score
    assert SCORE_WEIGHTS["RATIO_UNCONFIRMED"] == 0.5 and SCORE_WEIGHTS["UNVERIFIED_REFERENCE"] == 0.5
    two = [{"verdict": "VERIFIED_GOOD_LAW"}, {"verdict": "RATIO_UNCONFIRMED"}]
    s = summarize(two)
    assert s["score"] == 75 and s["ratio_unconfirmed"] == 1 and s["good"] == 1
    assert compute_audit_score([{"status": "RATIO_UNCONFIRMED"}]) == 50.0


# ---- the evidence gates ----

def test_a_direct_inversion_with_a_real_passage_tied_to_the_claim_is_misquoted():
    text = "The court held that a penalty must be levied on every defaulting contractor without exception. " * 30
    c = cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", "The Court held that no penalty can be levied on a defaulting contractor.")
    j = Model(holding_supported=False, finding="inverted", contradicting_quote="a penalty must be levied on every defaulting contractor without exception")
    v = verify_citation(c, ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", text), j)
    assert v["status"] == "MISQUOTED_JUDGMENT" and v["quotation_accuracy"] == "distorted"


def test_an_inversion_whose_passage_is_not_in_the_judgment_is_not_an_accusation():
    c = cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", "The Court held that no penalty can be levied on a defaulting contractor.")
    j = Model(holding_supported=False, finding="inverted", contradicting_quote="penalty shall be levied on every defaulting contractor always")
    assert verify_citation(c, ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", "The court examined limitation only. " * 80), j)["status"] == "VERIFIED_GOOD_LAW"


def test_a_false_attribution_needs_the_claims_subject_to_be_missing_from_every_passage_of_the_judgment():
    land = "The Collector acquired the land and the compensation under the Land Acquisition Act was enhanced by the court. " * 40
    claim = "The Court held that depreciation on plant and machinery is allowable under the Income Tax Act."
    alien = verify_citation(cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", claim), ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", land), Model(holding_supported=False, finding="alien_subject"))
    assert alien["status"] == "MISQUOTED_JUDGMENT"
    same_subject = land + "Depreciation on plant and machinery was allowed under the Income Tax Act as claimed. " * 20
    assert verify_citation(cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", claim), ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", same_subject),
                           Model(holding_supported=False, finding="alien_subject"))["status"] == "VERIFIED_GOOD_LAW"
    # each word may occur somewhere in a long judgment; only a passage that discusses the subject together saves the citation
    scattered = (("The depreciation of the vehicle was noted. " + "Filler text about procedure and notices. " * 60) * 3 + "Plant was visited. " + "Filler text about procedure. " * 80)
    assert verify_citation(cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", claim), ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", scattered),
                           Model(holding_supported=False, finding="alien_subject"))["status"] == "MISQUOTED_JUDGMENT"
    assert ALIEN_OVERLAP == 0.4


def test_a_snippet_can_never_prove_absence():
    claim = "The Court held that depreciation on plant and machinery is allowable under the Income Tax Act."
    v = verify_citation(cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", claim), ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", "Land was acquired."), Model(holding_supported=False, finding="alien_subject"))
    assert v["status"] == "VERIFIED_GOOD_LAW"


def test_rubric_verdict_never_accuses_without_a_finding():
    j = _Judgement(holding_supported=False, confidence=0.9)
    assert rubric_verdict(j, NTPC_CLAIM, NTPC_TEXT) == (False, "not_addressed")


def test_the_second_reviewer_must_agree_before_an_inversion_is_called():
    c = cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", "The Court held that no penalty can be levied on a defaulting contractor.")
    text = "The court held that a penalty must be levied on every defaulting contractor without exception. " * 30
    inv = Model(holding_supported=False, finding="inverted", contradicting_quote="a penalty must be levied on every defaulting contractor without exception")
    assert verify_citation(c, ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", text), inv)["status"] == "MISQUOTED_JUDGMENT"
    real = Model(opposite=False, reason="the claim is a fair paraphrase")
    assert _confirm_inversion_impl(c["claimed_holding"], "a penalty must be levied", real) is False
    assert _confirm_inversion_impl(c["claimed_holding"], "a penalty must be levied", Model(opposite=True)) is True
    assert _confirm_inversion_impl("x", "y", Model()) is False            # a reply without the field is no confirmation


def test_the_second_reviewer_is_consulted_and_can_veto(monkeypatch):
    monkeypatch.setattr(verifier, "confirm_inversion", lambda claim, passage, client=None: False)
    c = cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", "The Court held that no penalty can be levied on a defaulting contractor.")
    text = "The court held that a penalty must be levied on every defaulting contractor without exception. " * 30
    inv = Model(holding_supported=False, finding="inverted", contradicting_quote="a penalty must be levied on every defaulting contractor without exception")
    v = verify_citation(c, ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", text), inv)
    assert v["status"] == "VERIFIED_GOOD_LAW" and "pinpoint" in v["discrepancy_notes"]


# ---- the mandatory prompt directive ----

DIRECTIVE = ("You are an impartial judicial auditor verifying whether a legal citation is tenable in law, NOT an adversarial opposing counsel "
             "trying to disqualify an argument. Legal advocates routinely synthesize case law and apply judicial maxims to their facts.")


@pytest.mark.parametrize("prompt", [_PROMPT, _PROMPT_QUOTE, verifier._PROMPT_ADJUDICATE])
def test_every_comparison_prompt_opens_with_the_auditor_directive(prompt):
    flat = " ".join(prompt.split())
    assert flat.startswith(DIRECTIVE)
    for needle in ("Do not penalize counsel for standard legal paraphrase, condensation, or doctrinal emphasis.",
                   "treat it as 'Verified Good Law' (Paraphrased)",
                   "Only return 'Misquoted Judgment' if counsel materially misrepresents the judicial holding or attributes a non-existent ratio to the court."):
        assert needle in flat


def test_the_rubric_names_both_misquote_criteria_and_the_doctrinal_shorthands():
    flat = " ".join(_PROMPT.split())
    for needle in ("DIRECT INVERSION", "FALSE ATTRIBUTION", "necessitas non habet legem", "completion and denial of the final claim", "NEVER"):
        assert needle in flat


def test_an_inversion_may_be_evidenced_by_the_passage_that_drove_the_answer():
    c = cit("Aman Traders v. Bharat Builders", "(2004) 2 SCC 663", "The Court held that no penalty can be levied on a defaulting contractor.")
    text = "The court held that a penalty must be levied on every defaulting contractor without exception. " * 30
    j = Model(holding_supported=False, finding="inverted", contradicting_quote="no penalty can be levied on a defaulting contractor",   # the claim echoed back
              supporting_quote="a penalty must be levied on every defaulting contractor without exception")
    assert verify_citation(c, ret("Aman Traders vs Bharat Builders on 1 Jan, 2004", text), j)["status"] == "MISQUOTED_JUDGMENT"
