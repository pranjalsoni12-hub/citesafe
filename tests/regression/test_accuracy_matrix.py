"""Every Verified and Misquoted verdict carries a quotation accuracy that agrees with its status; nothing else does."""
import itertools

import pytest

from src.graph import Deps, vet_citation
from src.types import RawCitation
from src.verifier import proposition_target, verify_citation
from src.vetstream import verdict_dict
from tests.regression.test_quotation_accuracy import JUDGMENT, Model, retrieved, ssangyong

QUOTED = 'The Court held that "the ground of patent illegality is available only for domestic arbitrations and nowhere else at all".'
NARRATIVE = "The Court held that patent illegality is unavailable for international commercial arbitrations."


@pytest.mark.parametrize("claim,supported", list(itertools.product((QUOTED, NARRATIVE), (True, False))))
def test_status_and_accuracy_always_agree(claim, supported):
    reply = {"holding_supported": supported, "actual_holding": "The judgment holds x."}
    if not supported:   # Misquoted needs a direct inversion whose passage is in the judgment
        reply.update(finding="inverted", contradicting_quote="the ground of patent illegality is not available for setting aside an award")
    if claim == QUOTED:
        reply["quotation_accuracy"] = "paraphrased" if supported else "distorted"
    v = verify_citation(ssangyong(claim), retrieved(), Model(**reply))
    if supported:
        assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] in ("verbatim", "paraphrased", "altered")
    else:
        assert v["status"] == "MISQUOTED_JUDGMENT" and v["quotation_accuracy"] == "distorted"


def test_a_narrative_sentence_copied_from_the_judgment_is_verbatim_after_one_stance_check():
    sentence = "the ground of patent illegality is not available for setting aside an award"
    m = Model(holding_supported=False)
    v = verify_citation(ssangyong(f"In Ssangyong, the Supreme Court held that {sentence}."), retrieved(), m)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "verbatim" and m.calls == 1   # the stance check only, no judge


def test_the_proposition_target_drops_the_case_name_citation_and_lead_in():
    c = ssangyong("In Ssangyong Engineering & Construction Co. Ltd. v. NHAI, (2019) 15 SCC 131, the Hon'ble Supreme Court held that "
                  "patent illegality is unavailable for international arbitrations.")
    assert proposition_target(c) == "patent illegality is unavailable for international arbitrations"


def test_a_bare_reference_is_badged_reference_only():
    v = verify_citation(ssangyong("See Ssangyong Engineering & Construction Co. Ltd. v. NHAI, (2019) 15 SCC 131."), retrieved(),
                        Model(), test_proposition=False)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "reference_only"


def test_fabricated_unverified_and_gate_blocked_results_carry_no_quote_accuracy(tmp_path):
    from src import db
    db.init_db(tmp_path / "m.db")
    c = ssangyong(NARRATIVE)
    fab = vet_citation(c, Deps(search_fn=lambda q: [], client=Model(), db_path=tmp_path / "m.db", web_search_fn=lambda q: []))[1]
    assert fab["status"] == "FABRICATED_PRECEDENT" and verdict_dict(c, fab)["evidence"]["quotation_accuracy"] == "fabricated"
    m = Model()
    tribunal = {**retrieved(), "docsource": "Income Tax Appellate Tribunal - Delhi"}
    gated = verify_citation(c, tribunal, m)
    assert gated["status"] == "UNVERIFIED_REFERENCE" and m.calls == 0
    assert verdict_dict(c, gated)["evidence"]["quotation_accuracy"] is None
