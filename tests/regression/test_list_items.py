"""List-formatted briefs: a numbered item's proposition is the whole item; a title is never a proposition."""
import json

from src import db
from src.compilation import parse_compilation
from src.documents import load_document
from src.extractor import content_words, extract_with_offsets
from src.graph import Deps, vet_citation
from src.verifier import tests_proposition as _tests_proposition
from src.types import RawCitation

BRIEF = (
    "E.  Waiver Does Not Survive\n"
    "19.\tThis position is supported by the following authorities (see the consolidated table at Part V below for the full case-law "
    "analysis): National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 267; Chairman & MD, NTPC Ltd. v. Reshmi "
    "Constructions, Builders & Contractors, (2004) 2 SCC 663; Ambica Construction v. Union of India, (2006) 13 SCC 475; and, most "
    "significantly, Larsen & Toubro Ltd. v. Puri Construction (P) Ltd., 2025 INSC 523, in which the Court affirmed duress.\n"
    "20.\tIt is well settled that a discharge extracted under economic duress does not bar a party from agitating its claims:\n"
    "21.\tNational Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 267 — a discharge voucher obtained under duress, "
    "coercion, fraud or undue influence does not constitute a valid discharge; the dispute remains open for adjudication.\n"
    "22.\tChairman & MD, NTPC Ltd. v. Reshmi Constructions, Builders & Contractors, (2004) 2 SCC 663 — recognising, by reference "
    "to the maxim necessitas non habet legem, that a contractor dependent on release of admitted dues may be left with no option but "
    "to sign a final bill, and that such a certificate, if shown to be a product of necessity, does not foreclose further claims.\n"
    "23.\tAmbica Construction v. Union of India, (2006) 13 SCC 475 — applying the same principle to hold that a “no-claim "
    "certificate” clause does not operate as an absolute bar where it is shown to have been obtained under coercion.\n"
    "24.\tThe undertaking dated 12.07.2022 is precisely such an instrument.\n"
    "| Authority | Proposition |\n"
    "| Major (Retd.) Inder Singh Rekhi v. DDA, (1988) 2 SCC 338 | Cause of action in a running-account contract accrues on denial of the final claim. |\n")


def claims():
    parsed = parse_compilation(load_document("b.txt", BRIEF.encode()))
    return {c["reporter"]: c["claimed_holding"] for c in parsed.citations}


def test_a_numbered_item_is_taken_whole_and_is_not_cut_at_the_dash():
    c = claims()
    ntpc = c["(2004) 2 SCC 663"]
    assert ntpc.startswith("recognising, by reference to the maxim necessitas non habet legem")
    assert ntpc.endswith("does not foreclose further claims.") and "—" not in ntpc[:3]
    assert "Chairman" not in ntpc


def test_each_item_keeps_its_own_proposition_and_never_borrows_a_neighbours_citation():
    c = claims()
    assert c["(2006) 13 SCC 475"].startswith("applying the same principle to hold that a “no-claim certificate” clause")
    assert "SCC 663" not in c["(2006) 13 SCC 475"] and "NTPC" not in c["(2006) 13 SCC 475"]
    assert c["(2009) 1 SCC 267"].startswith("a discharge voucher obtained under duress")
    assert "Cause of action in a running-account" in c["(1988) 2 SCC 338"] and "|" not in c["(1988) 2 SCC 338"]


def test_a_semicolon_run_in_one_sentence_gives_each_member_a_title_only_claim_not_its_neighbours_assertion():
    items = [(c["reporter"], c["claimed_holding"]) for c, _, _ in extract_with_offsets(BRIEF.split("20.")[0])]
    for rep, claim in items[:3]:
        assert len(content_words(claim)) < 4 or "affirmed" not in claim, (rep, claim)


def test_a_title_spelled_differently_from_the_case_name_is_still_only_a_title():
    c = RawCitation(id="c1", raw_text="x", case_name="NTPC Ltd v. Reshmi Constructions", reporter="(2004) 2 SCC 663", year=2004,
                    court="Supreme Court of India", claimed_holding="Chairman & MD, NTPC Ltd. v. Reshmi Constructions, Builders & Contractors.", serial_no=2)
    assert _tests_proposition(c) is False
    assert _tests_proposition({**c, "claimed_holding": "Held that the award was valid."}) is True
    assert _tests_proposition({**c, "claimed_holding": "The Court held that a contractor under necessity may sign a final bill without waiving claims."}) is True


class Llm:
    def __init__(self):
        self.models, self.calls = self, 0

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps({"holding_supported": False, "confidence": 0.9, "notes": "no", "actual_holding": "x"})})()


def test_a_title_only_claim_ends_as_a_reference_not_as_misquoted(tmp_path):
    db.init_db(tmp_path / "w.db")
    hit = {"href": "https://indiankanoon.org/doc/1/", "title": "Chairman And Md, Ntpc Ltd vs Reshmi Constructions, Builders on 9 Jan, 2004",
           "body": "x", "docsource": "Supreme Court of India"}
    d = Deps(search_fn=lambda q: [hit], client=Llm(), db_path=tmp_path / "w.db", web_search_fn=lambda q: [],
             doc_fn=lambda u: "The court held that there is no infirmity and dismissed the appeal. " * 80)
    c = RawCitation(id="c1", raw_text="x", case_name="NTPC Ltd v. Reshmi Constructions", reporter="(2004) 2 SCC 663", year=2004,
                    court="Supreme Court of India", claimed_holding="Chairman & MD, NTPC Ltd. v. Reshmi Constructions, Builders & Contractors.", serial_no=2)
    kind, v, _ = vet_citation(c, d)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "reference_only" and d.client.calls == 0
