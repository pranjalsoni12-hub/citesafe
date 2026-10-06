"""The hard gate in front of the proposition checker: tribunal / later / mention-only documents never reach the model."""
import json

import pytest

from src import db
from src.evidence import forum_from_text, forum_from_title
from src.graph import Deps, check_existence, vet_citation
from src.types import RawCitation
from tests.regression.cases import E2E_CASES

REP = "(2011) 332 ITR 167 (Del)"
CLAIM = "The Delhi High Court recognized that an inadequate enquiry does not justify setting aside an order under Section 263."
ITAT_TEXT = ("Sunbeam Auto Ltd. vs Cit\n\nIN THE INCOME TAX APPELLATE TRIBUNAL DELHI BENCH\n\n"
             "The excerpt mentions the Delhi High Court setting aside orders. " * 80)
HC_TEXT = "Cit vs Sunbeam\n\nIN THE HIGH COURT OF DELHI AT NEW DELHI\n\nThe Court held an inadequate enquiry is no ground. " * 80
BOMBAY_TEXT = "Cit vs Sunbeam\n\nIN THE HIGH COURT OF BOMBAY\n\nThe Court held an inadequate enquiry is no ground. " * 80


class Llm:
    def __init__(self):
        self.models, self.calls = self, 0

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps({"holding_supported": False, "confidence": 0.9, "notes": "would say Misquoted", "actual_holding": "The Court held an inadequate enquiry is no ground.",
                                                  "finding": "inverted", "contradicting_quote": "The Court held an inadequate enquiry is no ground"})})()


def sunbeam(claim=CLAIM, year=2011):
    return RawCitation(id="c1", raw_text=f"CIT v. Sunbeam Auto Ltd., {REP}", case_name="CIT v. Sunbeam Auto Ltd.", reporter=REP,
                       year=year, court="Delhi High Court", claimed_holding=claim, serial_no=1)


def world(tmp_path, ik=(), web=(), doc="", llm=None):
    path = tmp_path / "g.db"
    db.init_db(path)
    hits = [{"href": f"https://indiankanoon.org/doc/{i}/", "title": t, "body": "x", **({"docsource": ds} if ds else {})} for t, i, ds in ik]
    webr = [{"href": u, "title": t, "body": b} for u, t, b in web]
    llm = llm or Llm()
    return Deps(search_fn=lambda q: hits, client=llm, db_path=path, web_search_fn=lambda q: webr, doc_fn=lambda u: doc), llm


def test_title_and_header_forum_detection():
    assert forum_from_title("Sunbeam Auto Ltd. - Income Tax Appellate Tribunal") == "Income Tax Appellate Tribunal"
    assert forum_from_title("Commissioner Of Income Tax vs Foo") is None
    assert forum_from_title("Foo - Board of Trustees vs Bar") is None            # a party pair, not a forum
    assert forum_from_title("Foo vs Bar - Delhi High Court") == "Delhi High Court"
    assert "TRIBUNAL" in forum_from_text(ITAT_TEXT) and "HIGH COURT OF DELHI" in forum_from_text(HC_TEXT)
    assert forum_from_text("The Tribunal held that the High Court erred. " * 40) is None


def test_the_reported_case_a_tribunal_titled_hit_is_unverified_and_the_model_is_never_called(tmp_path):
    d, llm = world(tmp_path, web=[("https://indiankanoon.org/doc/165037200/", "Sunbeam Auto Ltd. - Income Tax Appellate Tribunal",
                                   "CIT v. Sunbeam Auto Ltd (2011) 332 ITR 167 (Delhi)")], doc=ITAT_TEXT)
    kind, v, _ = vet_citation(sunbeam(), d)
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE" and llm.calls == 0
    assert v["canonical_title"] == "CIT v. Sunbeam Auto Ltd."                        # the brief's name, not the tribunal's
    assert "Referred to in" in v["discrepancy_notes"]


def test_an_indiankanoon_hit_with_no_forum_but_a_tribunal_header_is_stopped_at_the_gate(tmp_path):
    d, llm = world(tmp_path, ik=[("Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009", 9, None)], doc=ITAT_TEXT)
    kind, v, _ = vet_citation(sunbeam(), d)
    assert v["status"] == "UNVERIFIED_REFERENCE" and llm.calls == 0
    assert "Forum mismatch" in v["discrepancy_notes"]


def test_a_cached_tribunal_retrieval_is_gated_and_the_cache_is_cleaned(tmp_path):
    d, llm = world(tmp_path, ik=[], doc=ITAT_TEXT)
    db.insert_precedent("CIT v. Sunbeam Auto Ltd.", REP, canonical_title="Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009",
                        canonical_url="https://indiankanoon.org/doc/9/", holding_summary=ITAT_TEXT, db_path=d.db_path)
    kind, v, _ = vet_citation(sunbeam(), d)
    assert v["status"] == "UNVERIFIED_REFERENCE" and llm.calls == 0
    assert db.get_precedent(db.make_cache_key("CIT v. Sunbeam Auto Ltd.", REP), d.db_path) is None


def test_another_high_courts_judgment_is_stopped_at_the_gate(tmp_path):
    d, llm = world(tmp_path, ik=[("Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009", 9, None)], doc=BOMBAY_TEXT)
    assert vet_citation(sunbeam(), d)[1]["status"] == "UNVERIFIED_REFERENCE" and llm.calls == 0


def test_a_genuine_high_court_judgment_still_reaches_the_model(tmp_path):
    d, llm = world(tmp_path, ik=[("Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009", 9, "Delhi High Court")], doc=HC_TEXT)
    kind, v, _ = vet_citation(sunbeam(), d)
    assert llm.calls == 1 and v["status"] == "MISQUOTED_JUDGMENT"      # the fake model's answer, proving it was consulted


def test_party_names_with_commission_or_board_are_not_mistaken_for_a_tribunal(tmp_path):
    c = RawCitation(id="c1", raw_text="x", case_name="Delhi Electricity Board v. Oil and Natural Gas Commission", reporter="(2011) 5 SCC 5",
                    year=2011, court="Supreme Court", claimed_holding="The Court held that the tariff was valid.", serial_no=1)
    d, llm = world(tmp_path, ik=[("Delhi Electricity Board vs Oil And Natural Gas Commission on 3 March, 2010", 4, "Supreme Court of India")],
                   doc="IN THE SUPREME COURT OF INDIA\n\nThe Court held that the tariff was valid. " * 80)
    kind, v, _ = vet_citation(c, d)
    assert llm.calls == 1


def test_existence_only_never_reports_a_tribunal_order_as_the_judgment(tmp_path):
    d, llm = world(tmp_path, ik=[("Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009", 9, None)], doc=ITAT_TEXT)
    kind, payload = check_existence(sunbeam(), d)
    assert kind == "exists" and payload["status"] == "UNVERIFIED_REFERENCE" and llm.calls == 0


@pytest.mark.parametrize("cid,fields,wd,expected", E2E_CASES, ids=[c[0] for c in E2E_CASES])
def test_the_model_is_only_ever_called_for_a_real_judgment(tmp_path, cid, fields, wd, expected):
    ik = [(t, i, ds) for ds, t, i in wd["ik"]]
    d, llm = world(tmp_path, ik=ik, web=wd["web"], doc="IN THE SUPREME COURT OF INDIA\n\nThe Court held patent illegality is a ground. " * 80)
    c = RawCitation(id="c1", raw_text=fields["name"], case_name=fields["name"], reporter=fields["rep"] or None, year=fields["year"],
                    court=fields["court"], claimed_holding=fields["claim"], serial_no=1)
    kind, payload, _ = vet_citation(c, d)
    status = payload["status"] if kind == "verdict" else None
    if status not in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT"):
        assert llm.calls == 0, (cid, status)
