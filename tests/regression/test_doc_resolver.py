"""Web-named IndianKanoon documents are fetched directly and must vouch for themselves; legend colours; location text; card order."""
import io
import json

from pypdf import PdfReader

from src import db
from src.fallback import kanoon_doc_ids, kanoon_doc_queries, resolve_kanoon_doc
from src.graph import Deps, vet_citation
from src.report_pdf import LEGEND_PILLS, build_pdf, location_text
from src.types import RawCitation

CITE = "(2011) 332 ITR 167 (Del)"
GOOD = ("Cit vs Sunbeam Auto Ltd. on 12 August, 2010\nAuthor: A Judge\nIN THE HIGH COURT OF DELHI AT NEW DELHI\n"
        "Equivalent citations: (2011) 332 ITR 167 (Del)\n" + "The Court held that the assessee may claim relief under the Act. " * 80)
WAKF = "Karnataka Board Of Wakf vs Government Of India & Ors on 16 April, 2004\nBench: S. Rajendra Babu\n" + "The Court held something else. " * 80
LATER = "Cit vs Sunbeam Auto Ltd. on 30 May, 2012\nIN THE HIGH COURT OF DELHI AT NEW DELHI\n" + "Appeal dismissed. " * 80
TRIB = "Cit vs Sunbeam Auto Ltd. on 12 August, 2010\nIN THE INCOME TAX APPELLATE TRIBUNAL DELHI BENCH\n" + "Appeal dismissed. " * 80


class Llm:
    def __init__(self):
        self.models, self.calls = self, 0

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "ok", "actual_holding": "x"})})()


def cit():
    return RawCitation(id="c1", raw_text=f"CIT v. Sunbeam Auto Ltd., {CITE}", case_name="CIT v. Sunbeam Auto Ltd.", reporter=CITE, year=2011,
                       court="Delhi High Court", claimed_holding="See the decision.", serial_no=1)


def hit(url):
    return {"href": url, "title": "Sunbeam ...", "body": ""}


def world(tmp_path, docs, web_urls):
    db.init_db(tmp_path / "w.db")
    calls = {"web": [], "fetch": []}

    def web(q):
        calls["web"].append(q)
        return [hit(u) for u in web_urls]

    def doc(u):
        calls["fetch"].append(u)
        return docs.get(u.rstrip("/").rsplit("/", 1)[-1], "")

    return Deps(search_fn=lambda q: [], client=Llm(), db_path=tmp_path / "w.db", web_search_fn=web, doc_fn=doc), calls


def test_doc_ids_come_from_doc_and_docfragment_pages_only():
    res = [hit("https://indiankanoon.org/docfragment/11/?formInput=x"), hit("https://indiankanoon.org/search/?formInput=cites:5"),
           hit("https://indiankanoon.org/doc/22/"), hit("https://indiankanoon.org/doc/11/"), hit("https://example.com/doc/33/")]
    assert kanoon_doc_ids(res) == ["11", "22"] and kanoon_doc_ids(res, skip=["11"]) == ["22"]


def test_the_queries_bind_the_distinctive_name_to_the_citation_and_then_to_both_parties():
    q = kanoon_doc_queries("CIT v. Sunbeam Auto Ltd.", CITE)
    assert q[0] == f'site:indiankanoon.org "Sunbeam Auto" "{CITE}"'
    assert q[1].startswith('site:indiankanoon.org "') and ' vs "Sunbeam Auto"' in q[1]


def test_a_document_that_vouches_for_itself_is_fetched_verified_and_remembered(tmp_path):
    d, calls = world(tmp_path, {"777": GOOD}, ["https://indiankanoon.org/doc/777/"])
    kind, v, _ = vet_citation(cit(), d)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["canonical_url"].endswith("/777/") and v["match_basis"] == "PARTY_YEAR_FORUM"
    assert db.get_alias(CITE, tmp_path / "w.db")["kanoon_doc_id"] == "777"
    d2 = Deps(search_fn=lambda q: [], client=Llm(), db_path=tmp_path / "w.db", web_search_fn=lambda q: 1 / 0, doc_fn=lambda u: GOOD)
    assert vet_citation(cit(), d2)[1]["status"] == "VERIFIED_GOOD_LAW"          # second time: straight from the alias, no web call


def test_a_document_about_another_case_a_later_order_or_a_tribunal_is_never_accepted(tmp_path):
    for body in (WAKF, LATER, TRIB):
        d, _ = world(tmp_path / str(len(body)) if False else tmp_path, {"1418721": body}, ["https://indiankanoon.org/doc/1418721/"])
        kind, v, _ = vet_citation(cit(), d)
        assert v["status"] != "VERIFIED_GOOD_LAW" and d.client.calls == 0, body[:30]


def test_a_header_listing_the_reporter_with_another_number_is_rejected():
    other = GOOD.replace("332 ITR 167", "332 ITR 901")
    assert resolve_kanoon_doc("CIT v. Sunbeam Auto Ltd.", CITE, 2011, "Delhi High Court",
                              lambda q: [hit("https://indiankanoon.org/doc/5/")], lambda u: other) is None


def test_no_web_results_leaves_the_semi_verified_fallback_alone(tmp_path):
    d, calls = world(tmp_path, {}, [])
    kind, v, _ = vet_citation(cit(), d)
    assert v["status"] in ("FABRICATED_PRECEDENT", "UNVERIFIED_REFERENCE") and calls["fetch"] == []


# ---- PDF ----

def _v(i, kind, **extra):
    v = {"id": f"c{i}", "verdict": kind, "citation": f"(2017) {i} SCC 1", "case_name": f"A{i} v. B", "title": f"A{i} v. B", "claim": "x.", "reason": "n",
         "url": "https://indiankanoon.org/doc/1/", "court": "Supreme Court of India", "serial_no": i, "evidence": {}}
    v.update(extra)
    return v


def test_legend_pills_use_the_specified_colours():
    assert [c.hexval() for c in LEGEND_PILLS["Verified Good Law"]] == ["0x10b981", "0xecfdf5", "0x065f46"]
    assert [c.hexval() for c in LEGEND_PILLS["Fabricated Precedent"]] == ["0xf43f5e", "0xfff1f2", "0x9f1239"]
    assert [c.hexval() for c in LEGEND_PILLS["Semi-Verified Record"]] == ["0x0284c7", "0xf0f9ff", "0x0369a1"]
    assert [c.hexval() for c in LEGEND_PILLS["Misquoted Judgment"]] == ["0xf43f5e", "0xfff1f2", "0x9f1239"]   # a contrary ruling is rose now
    assert set(LEGEND_PILLS) >= {"Verbatim", "Paraphrased", "Distorted", "Reference Only"}


def test_location_text_normalises_every_variant_with_pipes():
    for raw in (["Mentioned int: Para 1, Line 23"], ["Mentioned in Para 1, Line 23"], ["[Brief: Para 1, Line 23]"], ["Mentioned in:Para 1, Line 23"]):
        assert location_text({"brief_locations": raw}) == "Mentioned in brief: Para 1, Line 23"
    assert location_text({"brief_locations": ["Mentioned in brief: Para 1, Line 23", "Mentioned int Para 5, Line 6"]}) == \
        "Mentioned in brief: Para 1, Line 23 | Para 5, Line 6"


def test_cards_follow_the_sequential_order_not_the_severity():
    kinds = ["VERIFIED_GOOD_LAW", "FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "VERIFIED_GOOD_LAW", "UNVERIFIED_REFERENCE"]
    vs = [_v(i + 1, k, actual_holding="y") for i, k in enumerate(kinds)]
    run = {"run_id": "r", "created_at": "2026-10-06 10:00:00", "title": "t", "citations_total": 5, "status": "completed", "verdicts": vs[::-1],
           "unresolved": [], "summary": {"score": 50}, "mode": "full"}
    text = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())
    details = text[text.index("Verification Details"):]
    pos = [details.index(f"Sr. No. {i} ") for i in range(1, 6)]
    assert pos == sorted(pos)
