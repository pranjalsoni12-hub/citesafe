"""Run the regression corpus end to end against a fake world, offline."""
import json
import random
import re

import pytest

from src import db
from src.documents import load_document
from src.compilation import parse_compilation
from src.extractor import extract_with_offsets, party_pair, sanitize_case_name
from src.graph import Deps, vet_citation
from src.types import RawCitation
from tests.regression.cases import E2E_CASES, PARSE_CASES


@pytest.mark.parametrize("cid,text,expected", PARSE_CASES, ids=[c[0] for c in PARSE_CASES])
def test_parsing_never_produces_a_sentence_for_a_name(cid, text, expected):
    parsed = parse_compilation(load_document("b.txt", text.encode()))
    got = [(sanitize_case_name(c["case_name"]), c["reporter"]) for c in parsed.citations]
    assert got == expected, cid
    for name, _ in got:
        assert len(name.split()) <= 14 and not re.search(r"[;!?]|\b[a-z]{3,}\.\s+[A-Z]", name), name


def test_the_user_brief_is_not_misread_as_a_table_of_authorities():
    text = PARSE_CASES[0][1]
    parsed = parse_compilation(load_document("b.txt", text.encode()))
    assert parsed.hierarchy == "flat" and parsed.authorities["total_primary_authorities"] == 3


class Llm:
    def __init__(self):
        self.models, self.calls = self, 0

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "ok"})})()


def run_case(tmp_path, fields, world):
    db.init_db(tmp_path / "r.db")
    queries = []

    def ik(q):
        queries.append(("ik", q))
        return [{"href": f"https://indiankanoon.org/doc/{i}/", "title": t, "body": "x", "docsource": ds} for ds, t, i in world["ik"]]

    def web(q):
        queries.append(("web", q))
        return [{"href": u, "title": t, "body": s} for u, t, s in world["web"]]

    rep = fields["rep"]
    c = RawCitation(id="c1", raw_text=f"{fields['name']}, {rep}" if rep else fields["name"], case_name=fields["name"],
                    reporter=rep or None, year=fields["year"], court=fields["court"], claimed_holding=fields["claim"], serial_no=1)
    d = Deps(search_fn=ik, client=Llm(), db_path=tmp_path / "r.db", web_search_fn=web,
             doc_fn=lambda url: "The Court held that patent illegality is a ground under Section 34. " * 80)
    return vet_citation(c, d), queries


@pytest.mark.parametrize("cid,fields,world,expected", E2E_CASES, ids=[c[0] for c in E2E_CASES])
def test_end_to_end_outcomes(tmp_path, cid, fields, world, expected):
    (kind, payload, _), queries = run_case(tmp_path, fields, world)
    if isinstance(expected, tuple):
        assert (kind, payload) == expected, cid
    else:
        assert kind == "verdict" and payload["status"] == expected, (cid, kind, payload)
    for _, q in queries:   # query hygiene: never a sentence, always short
        assert len(q.split()) <= 40 and not re.search(r"[a-z]\.\s+[A-Z][a-z]+ [a-z]+ [a-z]+ ", q), q
    web_q = [q for src, q in queries if src == "web" and "site:indiankanoon.org OR" in q]   # the lead search; vendor resolution and document lookup bind distinctive names themselves
    if fields["name"] and fields["rep"]:
        assert all(f'"{fields["name"]}"' in q for q in web_q), web_q   # name always bound to the citation


LEAD_INS = ["", "Furthermore, in", "As held in", "See also", "However,", "Moreover,", "Accordingly, as laid down in", "Finally, in",
            "The Supreme Court laid down the contours of public policy in", "It is submitted that in", "Reliance is placed on"]
NUMBERING = ["", "1. ", "12. ", "(3) ", "[4] ", "2) "]
PAIRS = [("Associate Builders", "Delhi Development Authority", "(2015) 3 SCC 49"), ("CIT", "Sunbeam Auto Ltd.", "(2011) 332 ITR 167 (Del)"),
         ("K.S. Puttaswamy", "Union of India", "(2017) 10 SCC 1"), ("State of Maharashtra", "Ram Kumar", "(2010) 5 SCC 100")]


def test_lead_ins_and_numbering_never_change_the_extracted_name():
    rng = random.Random(7)
    for _ in range(300):
        a, b, cite = rng.choice(PAIRS)
        lead, num = rng.choice(LEAD_INS), rng.choice(NUMBERING)
        text = f"{num}{lead} {a} v. {b}, {cite}, is binding on this Court."
        got = extract_with_offsets(text)
        assert got, text
        assert sanitize_case_name(got[0][0]["case_name"]) == f"{a} v. {b}", text


def test_party_pair_and_sanitizer_unit_cases():
    assert party_pair("Furthermore, in CIT v. Sunbeam Auto Ltd.") == "CIT v. Sunbeam Auto Ltd."
    assert sanitize_case_name("The supervisory jurisdiction under Section 34 is narrow. The Court in Associate Builders v. "
                              "Delhi Development Authority") == "Associate Builders v. Delhi Development Authority"
    assert sanitize_case_name("A long sentence with no parties at all, which goes on and on and on for far too many words here") == ""
    assert sanitize_case_name("Maneka Gandhi") == "Maneka Gandhi"
