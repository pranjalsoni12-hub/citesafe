"""Citing-document pivot, abbreviations in IndianKanoon titles, multi-occurrence coordinates, Judicial Mention label."""
import io
import json

from pypdf import PdfReader

from src import db
from src.compilation import format_location, format_locations, parse_compilation
from src.documents import load_document
from src.graph import Deps, vet_citation
from src.report_pdf import build_pdf
from src.types import RawCitation
from src.verifier import title_matches

CITE = "(2016) 384 ITR 200 (SC)"
TITLE = "Commr.Of I.T-I.Mumbai vs Amitabh Bachchan on 11 May, 2016"
JUDGMENT = "IN THE SUPREME COURT OF INDIA\n\nThe Court held that section 80RRA relief is limited to the earnings. " * 60
ITAT = ("1. The assessee relies on the decision in CIT v. Amitabh Bachchan, (2016) 384 ITR 200 (SC) which is distinguishable.\n\n"
        "2. We have heard both sides.")


class Llm:
    def __init__(self):
        self.models, self.calls = self, 0

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "ok", "actual_holding": "x"})})()


def cit(name="CIT v. Amitabh Bachchan", rep=CITE, year=2016):
    return RawCitation(id="c1", raw_text=f"{name}, {rep}", case_name=name, reporter=rep, year=year, court="Supreme Court of India",
                       claimed_holding="See the decision.", serial_no=1)


def world(tmp_path, with_judgment=True, itat=ITAT):
    db.init_db(tmp_path / "w.db")
    order = {"href": "https://indiankanoon.org/doc/12345/", "title": "Puspa Devi vs Ito, Ward 28 on 20 September, 2019",
             "body": "", "docsource": "Income Tax Appellate Tribunal - Kolkata"}
    judgment = {"href": "https://indiankanoon.org/doc/68205499/", "title": TITLE, "body": "x", "docsource": "Supreme Court of India"}
    queries = []

    def ik(q):
        queries.append(q)
        if "384 ITR 200" in q and "title:" not in q:
            return [order]
        if with_judgment and "Amitabh Bachchan" in q:
            return [judgment]
        return []

    def doc(u):
        return itat if "12345" in u else JUDGMENT

    return Deps(search_fn=ik, client=Llm(), db_path=tmp_path / "w.db", web_search_fn=lambda q: [], doc_fn=doc), queries


def test_ik_abbreviations_in_titles_match_the_full_names():
    assert title_matches("CIT v. Amitabh Bachchan", TITLE)
    assert title_matches("Commissioner of Income Tax v. Amitabh Bachchan", TITLE)
    assert title_matches("Pr. CIT v. Foo Traders", "Pr. Commissioner Of Income Tax vs Foo Traders on 3 March, 2021")
    assert title_matches("Dy. CIT v. Foo", "Deputy Commissioner Of I.T. vs Foo on 3 March, 2021")
    assert not title_matches("CIT v. Someone Else", TITLE)
    assert not title_matches("State of UP v. Amitabh Bachchan", TITLE)


def test_the_pivot_finds_the_judgment_through_the_order_that_cites_it(tmp_path):
    d, queries = world(tmp_path)
    kind, v, _ = vet_citation(cit(name="Commissioner of Income Tax v. Amitabh Bachchan"), d)
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["canonical_url"].endswith("/68205499/")


def test_a_wrongly_named_brief_is_not_silently_verified_by_the_pivot(tmp_path):
    d, _ = world(tmp_path)
    kind, v, _ = vet_citation(cit(name="Foo Traders v. Union of India"), d)
    assert v["status"] == "UNVERIFIED_REFERENCE" and "not Foo Traders" in v["discrepancy_notes"]


def test_when_the_judgment_is_not_indexed_the_citing_order_is_a_judicial_mention(tmp_path):
    d, _ = world(tmp_path, with_judgment=False)
    kind, v, _ = vet_citation(cit(), d)
    assert v["status"] == "UNVERIFIED_REFERENCE" and d.client.calls == 0
    cor = v["corroboration"]
    assert cor["url"].endswith("/12345/") and cor["para"] == 1 and "Income Tax Appellate Tribunal" in cor["court"]
    assert "Amitabh Bachchan" in cor["quote"] and "384 ITR 200" in cor["quote"]


def test_an_order_that_does_not_print_the_citation_is_ignored(tmp_path):
    d, _ = world(tmp_path, with_judgment=False, itat="1. We have heard both sides.")
    kind, v, _ = vet_citation(cit(), d)
    assert v["status"] == "FABRICATED_PRECEDENT"


def test_truncated_names_in_the_citing_order_are_not_used(tmp_path):
    d, _ = world(tmp_path, with_judgment=False, itat="1. ... Bachchan, (2016) 384 ITR 200 (SC) was applied.")
    kind, v, _ = vet_citation(cit(), d)
    assert v["status"] == "UNVERIFIED_REFERENCE" and v["corroboration"]["url"].endswith("/12345/")


# ---- coordinates ----

TEXT = ("PRELIMINARY\n\nSubmissions begin here.\f"
        "First para on page two.\n\nSecond para cites Maneka Gandhi v. Union of India, (1978) 1 SCC 248.\nA second line.\f"
        "Third page.\n\nAgain: Maneka Gandhi v. Union of India, (1978) 1 SCC 248 applies.\n")


def test_a_repeated_citation_is_one_card_with_every_place_listed():
    parsed = parse_compilation(load_document("b.txt", TEXT.encode()))
    assert len(parsed.citations) == 1
    meta = parsed.meta[parsed.citations[0]["id"]]
    assert format_locations(meta["locations"]) == ["Mentioned in brief: Page 2, Para 2, Line 1", "Mentioned in brief: Page 3, Para 2, Line 1"]


def test_format_drops_unknown_parts_and_has_no_brief_word():
    assert format_location({"page": 1, "para": 2, "line": 4}) == "Mentioned in brief: Page 1, Para 2, Line 4"
    assert format_location({"page": None, "para": None, "line": 9}) == "Mentioned in brief: Line 9"
    assert format_location({"page": None, "para": None, "line": None}) is None


def _verdict(**extra):
    v = {"id": "c1", "verdict": "UNVERIFIED_REFERENCE", "citation": CITE, "case_name": "CIT v. Amitabh Bachchan", "title": "CIT v. Amitabh Bachchan",
         "claim": "x.", "reason": "note", "url": "https://indiankanoon.org/doc/12345/", "court": "ITAT", "serial_no": 1,
         "brief_location": "Mentioned in brief: Page 1, Para 2, Line 4",
         "brief_locations": ["Mentioned in brief: Page 1, Para 2, Line 4", "Mentioned in brief: Page 3, Para 7, Line 2"],
         "evidence": {"corroboration": {"court": "Income Tax Appellate Tribunal - Kolkata", "order_title": "Puspa Devi", "url": "https://indiankanoon.org/doc/12345/",
                                        "para": 1, "line": 1, "quote": "CIT v. Amitabh Bachchan, (2016) 384 ITR 200 (SC)"}}}
    v.update(extra)
    return v


def test_the_pdf_lists_every_location_inline_and_labels_the_judicial_mention():
    run = {"run_id": "r", "created_at": "2026-10-06 10:00:00", "title": "t", "citations_total": 1, "status": "completed",
           "verdicts": [_verdict()], "unresolved": [], "summary": {"score": 50, "good": 0, "misquoted": 0, "fabricated": 0, "unverified": 1}, "mode": "full"}
    text = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())
    assert "Mentioned in brief: Page 1, Para 2, Line 4 | Page 3, Para 7, Line 2" in text
    assert "Semi-Verified Record" in text and "Cited in order: Puspa Devi (Income Tax Appellate Tribunal - Kolkata)" in text and "Location: Para 1" in text
    assert "[Brief" not in text


def test_older_runs_with_bracketed_locations_still_render_cleanly():
    from src.report_pdf import location_text
    assert location_text({"brief_location": "[Brief: Page 4, Line 18]"}) == "Mentioned in brief: Page 4, Line 18"


def test_every_amber_reference_is_a_semi_verified_record():
    from src.report_pdf import _label
    assert _label(_verdict(evidence={})) == "Semi-Verified Record" and _label(_verdict()) == "Semi-Verified Record"


def test_the_legal_test_calibration_is_in_both_prompts():
    from src import verifier
    for prompt in (verifier._PROMPT, verifier._PROMPT_QUOTE):
        flat = " ".join(prompt.lower().split())
        assert "which party won on the facts" in flat
    assert "expressly rejects" in " ".join(verifier._PROMPT.lower().split())
