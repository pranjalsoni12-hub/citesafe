"""Vendor-citation resolution, brief coordinates, Reference Only, and Groq JSON retries."""
import io
import json

import pytest
from pypdf import PdfReader

from src import db, resilience
from src.compilation import format_location, parse_compilation
from src.documents import load_document
from src.graph import Deps, vet_citation
from src.llm import OpenAICompatClient
from src.report_pdf import build_pdf
from src.retriever import is_authority, party_query_variants, private_party, strip_corporate
from src.types import RawCitation

NHAI = "National Highways Authority of India v. Pune Sholapur Road Development Co. Ltd."
VENDOR = "2019 SCC OnLine Del 7613"
DOC = "IN THE HIGH COURT OF DELHI\n\nThe Court held that interim relief under Section 9 is limited. " * 80


class Llm:
    def __init__(self):
        self.models, self.calls = self, 0

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "ok", "actual_holding": "x"})})()


def cit(name=NHAI, rep=VENDOR, claim="See the decision.", year=2019):
    return RawCitation(id="c1", raw_text=f"{name}, {rep}" if name else rep, case_name=name, reporter=rep, year=year,
                       court="Delhi High Court", claimed_holding=claim, serial_no=1)


def world(tmp_path, ik_needs, web=()):
    """IndianKanoon answers only for queries containing `ik_needs`; the web returns `web`."""
    db.init_db(tmp_path / "w.db")
    hit = {"href": "https://indiankanoon.org/doc/71733998/", "title": "National Highways Authority Of India vs Pune Sholapur Road "
           "Development Company ... on 14 March, 2019", "body": "x", "docsource": "Delhi High Court"}

    def ik(q):
        return [hit] if ik_needs in q else []

    llm = Llm()
    return Deps(search_fn=ik, client=llm, db_path=tmp_path / "w.db", web_search_fn=lambda q: list(web), doc_fn=lambda u: DOC), llm


# ---- recall bugs behind the false Fabricated ----

def test_corporate_suffixes_are_not_part_of_a_quoted_phrase():
    assert strip_corporate("Pune Sholapur Road Development Co. Ltd.") == "Pune Sholapur Road Development"
    assert strip_corporate("Foo Ltd") == "Foo Ltd"                       # never below two words
    assert party_query_variants(NHAI)[0] == 'site:indiankanoon.org "National Highways Authority of India" "Pune Sholapur Road Development"'


def test_an_authority_written_out_in_full_is_not_the_private_party():
    assert is_authority("National Highways Authority of India") and is_authority("Union of India") and is_authority("State of Kerala")
    assert not is_authority("Pune Sholapur Road Development Co. Ltd.")
    assert private_party(NHAI) == "Pune Sholapur Road Development Co. Ltd"
    assert private_party("Delhi Development Authority v. Associate Builders") == "Associate Builders"


def test_the_full_name_citation_is_found_not_called_fabricated(tmp_path):
    d, _ = world(tmp_path, ik_needs='"Pune Sholapur Road Development"')
    kind, v, _ = vet_citation(cit(), d)
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["canonical_url"].endswith("/71733998/")


# ---- two-tier vendor resolution ----

def test_a_naked_vendor_citation_is_resolved_through_the_web_then_looked_up_on_indiankanoon(tmp_path):
    web = [{"href": "https://www.scribd.com/document/1/x", "title": "Notes",
            "body": f"... see {NHAI}, {VENDOR}. 33 pages."}]
    d, _ = world(tmp_path, ik_needs='"Pune Sholapur Road Development"', web=web)
    kind, v, _ = vet_citation(cit(name=""), d)
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["canonical_url"].endswith("/71733998/")
    assert v["match_basis"] == "PARTY_YEAR_FORUM"


def test_names_cut_off_by_the_snippet_are_not_used(tmp_path):
    web = [{"href": "https://x/1", "title": "Notes", "body": f"…LTD., {VENDOR}. 33 pages. Arbitration Petition: Apex vs. Ircon."}]
    d, _ = world(tmp_path, ik_needs='"Pune Sholapur Road Development"', web=web)
    kind, v, _ = vet_citation(cit(name=""), d)
    # no clean "X v. Y" next to the citation, so nothing is resolved or verified; the page that merely mentions it is a lead
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE" and v["canonical_url"] != "https://indiankanoon.org/doc/71733998/"


def test_a_citation_that_the_web_attributes_to_another_case_is_not_silently_verified(tmp_path):
    web = [{"href": "https://x/1", "title": "Notes", "body": f"see {NHAI}, {VENDOR}."}]
    d, _ = world(tmp_path, ik_needs='"Pune Sholapur Road Development"', web=web)
    kind, v, _ = vet_citation(cit(name="Foo Traders v. Union of India"), d)
    assert v["status"] == "UNVERIFIED_REFERENCE" and "Pune Sholapur" in v["discrepancy_notes"] and "not Foo Traders" in v["discrepancy_notes"]


def test_a_genuinely_nonexistent_vendor_citation_is_still_fabricated(tmp_path):
    d, _ = world(tmp_path, ik_needs="never matches")
    kind, v, _ = vet_citation(cit(name="National Freight Corridors Ltd. v. Union of India", rep="2024 SCC OnLine Del 9911", year=2024), d)
    assert v["status"] == "FABRICATED_PRECEDENT"


# ---- coordinates ----

BRIEF_PAGES = ("WRITTEN SUBMISSIONS\n\n1. First point of law.\n\n2. Second point.\f"
               "3. Third point.\n\n4. Maneka Gandhi v. Union of India, (1978) 1 SCC 248 settled it.\n\n5. Fifth.\f"
               "6. Sixth point.\n\n7. Final: Shayara Bano v. Union of India, (2017) 9 SCC 1.\n")


def test_coordinates_use_page_blank_line_paragraph_and_line():
    parsed = parse_compilation(load_document("b.txt", BRIEF_PAGES.encode()))
    locs = [format_location(parsed.meta[c["id"]]["location"]) for c in parsed.citations]
    assert locs == ["Mentioned in brief: Page 2, Para 2, Line 1", "Mentioned in brief: Page 3, Para 2, Line 1"]


def test_unnumbered_single_page_text_uses_a_line_number_and_no_page():
    text = "Submissions follow.\nThe Court relied on Maneka Gandhi v. Union of India, (1978) 1 SCC 248 at length.\n"
    parsed = parse_compilation(load_document("b.txt", text.encode()))
    assert format_location(parsed.meta[parsed.citations[0]["id"]]["location"]) == "Mentioned in brief: Line 2"
    assert format_location({"page": None, "line": None, "para": None}) is None


def _verdict(kind="VERIFIED_GOOD_LAW", accuracy=None, location=None):
    return {"id": "c1", "verdict": kind, "citation": "(1978) 1 SCC 248", "case_name": "Maneka Gandhi v. Union of India", "title": "Maneka Gandhi",
            "claim": "The Court held x.", "reason": "Finding.", "url": "https://indiankanoon.org/doc/1/", "court": "Supreme Court of India",
            "serial_no": 1, "actual_holding": "The Court held the opposite.", "brief_location": location,
            "evidence": {"quotation_accuracy": accuracy}}


def _pdf(verdicts):
    run = {"run_id": "r", "created_at": "2026-10-05 10:00:00", "title": "t", "citations_total": len(verdicts), "status": "completed",
           "verdicts": verdicts, "unresolved": [], "summary": {"score": 80, "good": 1, "misquoted": 0, "fabricated": 0}, "mode": "full"}
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages)


def test_the_pdf_shows_the_coordinate_above_the_claim_and_the_reference_only_pill():
    text = _pdf([_verdict("MISQUOTED_JUDGMENT", "distorted", "Mentioned in brief: Page 4, Para 1, Line 18"),
                 _verdict("VERIFIED_GOOD_LAW", "reference_only", "Mentioned in brief: Page 2, Para 5, Line 1")])
    assert text.index("Mentioned in brief: Page 4, Para 1, Line 18") < text.index("CLAIMED IN BRIEF")
    assert "Mentioned in brief: Page 2, Para 5, Line 1" in text and "[Brief" not in text and "Quotation Accuracy: Reference Only" in text


# ---- Groq JSON failures ----

class BadJson(Exception):
    status_code = 400

    def __init__(self):
        super().__init__("Error code: 400 - json_validate_failed")
        self.body = {"error": {"message": "Failed to generate JSON", "code": "json_validate_failed"}}


def test_json_validate_failed_is_retried_but_other_400s_are_not(monkeypatch):
    monkeypatch.setattr(resilience, "_sleep", lambda s: None)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise BadJson()
        return "ok"

    assert resilience.retry_call(flaky, "Groq") == "ok" and len(calls) == 3        # two retries, then success
    plain = []

    def hard():
        plain.append(1)
        raise type("E", (Exception,), {"status_code": 400})("bad request")

    with pytest.raises(resilience.APIUnavailable):
        resilience.retry_call(hard, "Groq")
    assert len(plain) == 1


class FakeOpenAI:
    def __init__(self, fail_first=0):
        self.kwargs, self.fail, self.chat = [], fail_first, self
        self.completions = self

    def create(self, **kw):
        self.kwargs.append(kw)
        if len(self.kwargs) <= self.fail:
            raise BadJson()
        msg = type("M", (), {"content": '{"ok": true}'})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()], "usage": None})()


def test_the_groq_adapter_escapes_quotes_has_token_headroom_and_varies_a_failed_retry():
    oa = FakeOpenAI(fail_first=1)
    client = OpenAICompatClient("k", openai_client=oa)
    with pytest.raises(BadJson):
        client.complete("m", "prompt", {"schema": {}})
    client.complete("m", "prompt", {"schema": {}})                                 # the retry
    first, second = oa.kwargs
    assert "Never output unescaped double quotes inside string fields" in first["messages"][0]["content"]
    assert first["max_tokens"] >= 800 and second["max_tokens"] >= 800
    assert first.get("seed") == 0 and "seed" not in second and second["temperature"] > 0       # varied, not identical
