"""A verbatim quotation is the court's holding only when the court ADOPTS the words (live golden run 2026-10-24, CS-B06): every verbatim match
gets one stance check (who is speaking, adopted or rejected), with a deterministic fallback when no answer can be had. Quoting a view the
court overrules is a direct inversion (Misquoted, with the second reviewer's agreement); counsel's words or a reviewer who disagrees send
the citation to the ordinary judge, never to a green shortcut."""
import json

import pytest

from src import verifier
from src.verifier import verify_citation
from tests.regression.cases import QUOTE_CONTEXT_CASES
from tests.test_verifier import cit, ret

TITLE = "Justice K.S.Puttaswamy(Retd) vs Union Of India on 24 August, 2017"
NAME = "K.S. Puttaswamy v. Union of India"


class Router:
    """The stance prompt gets `stance`; every other prompt (the judge) gets `judgement`."""

    def __init__(self, stance=None, judgement=None, stance_text=None):
        self.stance, self.stance_text = stance, stance_text
        self.judgement = judgement or {"holding_supported": True, "confidence": 0.9, "notes": "n", "supporting_quote": "", "actual_holding": "",
                                       "finding": "supports"}
        self.prompts, self.models = [], self

    def generate_content(self, **kw):
        self.prompts.append(kw["contents"])
        if verifier.STANCE_MARKER in kw["contents"]:
            text = self.stance_text if self.stance_text is not None else json.dumps({"stance": self.stance, "reason": "r"})
        else:
            text = json.dumps(self.judgement)
        return type("R", (), {"text": text})()

    def stance_calls(self):
        return [p for p in self.prompts if verifier.STANCE_MARKER in p]


def run(paras, claim, client):
    return verify_citation({**cit(name=NAME, reporter="(2017) 10 SCC 1", hold=claim), "year": 2017},
                           ret(title=TITLE, snippet=f"{TITLE}\n\n" + "\n\n".join(paras)), client)


def raw_status(r):
    return [c["status"] for c in r.get("quote_checks") or []]


CASES = {c[0]: c for c in QUOTE_CONTEXT_CASES}
REJECTED = CASES["quote-of-the-overruled-view"]
ADOPTED = CASES["quote-of-the-adopted-holding"]


@pytest.mark.parametrize("case", QUOTE_CONTEXT_CASES, ids=[c[0] for c in QUOTE_CONTEXT_CASES])
def test_regression_rows_with_a_model_that_reads_the_context(case):
    _id, paras, claim, expected, quote_status = case
    stance = "rejected" if expected == "MISQUOTED_JUDGMENT" else "adopted"
    r = run(paras, claim, Router(stance=stance))
    assert r["status"] == expected
    assert raw_status(r) == [quote_status]                     # the words ARE in the judgment either way


@pytest.mark.parametrize("case", QUOTE_CONTEXT_CASES, ids=[c[0] for c in QUOTE_CONTEXT_CASES])
def test_regression_rows_without_a_model_use_the_deterministic_fallback(case):
    _id, paras, claim, expected, quote_status = case
    r = run(paras, claim, Router(stance_text="not json"))       # an unreadable reply
    assert r["status"] == expected and raw_status(r) == [quote_status]


def test_every_verbatim_match_gets_exactly_one_stance_check():
    client = Router(stance="adopted")
    r = run(ADOPTED[1], ADOPTED[2], client)
    assert r["status"] == "VERIFIED_GOOD_LAW" and r["quotation_accuracy"] == "verbatim"
    assert len(client.stance_calls()) == 1 and len(client.prompts) == 1   # no judge call when the court adopts the words


def test_the_stance_prompt_carries_the_passage_and_never_the_whole_judgment():
    client = Router(stance="rejected")
    run(REJECTED[1], REJECTED[2], client)
    p = client.stance_calls()[0]
    assert "stands over-ruled" in p and "the right to privacy is not protected by the Constitution" in p
    assert "comparative law" not in p                                     # only the paragraph the words sit in


def test_misquoted_needs_the_second_reviewer(monkeypatch):
    monkeypatch.setattr(verifier, "confirm_inversion", lambda claim, passage, client=None: False)
    r = run(REJECTED[1], REJECTED[2], Router(stance="rejected"))
    assert r["status"] != "MISQUOTED_JUDGMENT" or (r.get("discrepancy_notes") or "") != verifier.REPUDIATED_QUOTE_NOTE
    assert r["status"] != "VERIFIED_GOOD_LAW" or r["quotation_accuracy"] != "verbatim"   # never the green shortcut


def test_a_rejected_quote_is_misquoted_with_the_courts_own_words():
    r = run(REJECTED[1], REJECTED[2], Router(stance="rejected"))
    assert r["status"] == "MISQUOTED_JUDGMENT" and r["quotation_accuracy"] == "distorted"
    assert r["discrepancy_notes"] == verifier.REPUDIATED_QUOTE_NOTE
    assert "stands over-ruled" in (r["actual_holding"] or "")
    assert r["source_anchor"] and r["is_direct_quote"]


def test_counsels_words_go_to_the_judge_not_the_shortcut():
    client = Router(stance="counsel")
    r = run(ADOPTED[1], ADOPTED[2], client)
    assert len(client.prompts) == 2                                       # stance, then the ordinary judge
    assert not (r["status"] == "VERIFIED_GOOD_LAW" and r["discrepancy_notes"] == "The quoted words appear in the judgment.")


def test_the_model_overrides_the_fallback_when_it_answers():
    """The fallback is only a fallback: a model that reads the passage as adopted keeps the card green even with overruling words nearby."""
    r = run(ADOPTED[1], ADOPTED[2], Router(stance="adopted"))
    assert r["status"] == "VERIFIED_GOOD_LAW"


def test_no_client_at_all_uses_the_fallback(monkeypatch):
    monkeypatch.setattr(verifier, "get_client", lambda: None)
    assert verifier.quote_stance("x y z w", "x y z w stands over-ruled", None) is None
    assert verifier._repudiated("the right to privacy is not protected by the Constitution", " ".join(REJECTED[1]))
    assert not verifier._repudiated("The right to privacy is protected as an intrinsic part of the right to life", " ".join(ADOPTED[1]))


def test_a_failing_stance_call_never_turns_a_repudiated_quote_green():
    class Down(Router):
        def generate_content(self, **kw):
            if verifier.STANCE_MARKER in kw["contents"]:
                raise RuntimeError("provider down")
            return super().generate_content(**kw)
    r = run(REJECTED[1], REJECTED[2], Down())
    assert r["status"] == "MISQUOTED_JUDGMENT"


@pytest.mark.parametrize("sentence,repudiated", [
    ("The view taken in Golaknath is not correct and is overruled.", True),
    ("With utmost respect, we are unable to agree with the conclusions recorded in Bhatia International.", True),
    ("The said decision is per incuriam.", True),
    ("The contention that the levy is ultra vires cannot be accepted.", True),
    ("The procedure must be right and just and fair and not arbitrary, fanciful or oppressive.", False),
    ("Registration of FIR is mandatory under Section 154 of the Code.", False),
])
def test_repudiation_wording_in_the_sentence(sentence, repudiated):
    span = " ".join(sentence.split()[1:6])
    assert verifier._repudiated(span, "Some earlier text. " + sentence + " Later text follows.") is repudiated


def test_an_unquoted_verbatim_claim_with_a_rejected_stance_skips_the_shortcut():
    client = Router(stance="rejected")
    r = run(REJECTED[1], "The Court held that the right to privacy is not protected by the Constitution.", client)
    assert not (r["status"] == "VERIFIED_GOOD_LAW" and r["discrepancy_notes"] == "The asserted text appears in the judgment.")
