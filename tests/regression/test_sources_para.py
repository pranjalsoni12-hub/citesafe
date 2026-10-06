"""Also-found-in sources, the caution footer, plain wording and the printed paragraph number."""
import io
import pathlib
import re

from pypdf import PdfReader

from src.compilation import _location
from src.fallback import PUBLISHERS, external_sources, publisher_of
from src.report_pdf import SEMI_CAUTION, build_pdf
from src.retriever import _RAW_HTML, paragraph_anchor

CITE = "(2011) 332 ITR 167 (Del)"


def web(*items):
    return lambda q: [{"href": u, "title": t, "body": b} for u, t, b in items]


def test_only_recognised_publishers_that_name_the_case_are_listed_up_to_three():
    res = web(("https://www.taxmann.com/research/a", "CIT v. Sunbeam Auto Ltd. - Taxmann", ""),
              ("https://random-blog.example/x", "CIT v. Sunbeam Auto Ltd.", f"{CITE}"),
              ("https://www.casemine.com/j/1", "Commissioner of Income Tax vs Sunbeam Auto Ltd", ""),
              ("https://www.scribd.com/doc/2", "Sunbeam notes", CITE),
              ("https://www.livelaw.in/a", "Some other case entirely", "unrelated"),
              ("https://www.scconline.com/b", "Order", f"see {CITE}"),
              ("https://courtkutchehry.com/c", "CIT v. Sunbeam Auto Ltd.", ""))
    out = external_sources("CIT v. Sunbeam Auto Ltd.", CITE, res)
    assert [x["publisher"] for x in out] == ["Taxmann", "CaseMine", "CourtKutchehry"]   # a page that only cites it is not a source
    assert all(set(x) == {"publisher", "domain", "title", "url"} for x in out)


def test_no_duplicates_and_no_web_means_no_list():
    r = web(("https://www.taxmann.com/a", "CIT v. Sunbeam Auto Ltd.", ""), ("https://www.taxmann.com/a", "CIT v. Sunbeam Auto Ltd.", ""))
    assert len(external_sources("CIT v. Sunbeam Auto Ltd.", CITE, r)) == 1
    assert external_sources("CIT v. Sunbeam Auto Ltd.", CITE, lambda q: []) == []
    assert publisher_of("https://indiankanoon.org/doc/1/") is None and publisher_of("https://news.taxmann.com/x") == "Taxmann"
    assert "indiankanoon.org" not in PUBLISHERS


IK_TEXT = ("14. We have heard counsel.\n\nThe revenue contends something at length.\n"
           "15. In the case of Commissioner of Income Tax vs. Sunbeam Auto\nLtd. (2011) 332 ITR 167 (Del), the Delhi High Court held.\n16. Next.\n")


def test_the_printed_paragraph_number_is_used_for_court_orders_not_the_nth_block():
    off = IK_TEXT.index("(2011) 332")
    loc = _location(IK_TEXT, [(1, 0, len(IK_TEXT))], off, numbered=True)
    assert loc["para"] == 15 and loc["line"] == 2
    assert _location(IK_TEXT, [(1, 0, len(IK_TEXT))], off)["para"] == 2           # the user's own brief: blank-line blocks


def test_an_anchor_only_exists_for_documents_split_into_paragraph_elements():
    pat = re.compile(r"332 ITR 167")
    url = "https://indiankanoon.org/doc/9/"
    _RAW_HTML["https://api.indiankanoon.org/doc/9/"] = '<p id="p_1">a</p><p id="p_2">b</p><p id="p_15">In 332 ITR 167 held</p><p id="p_16">c</p>'
    assert paragraph_anchor(url, pat) == "#p_15"
    _RAW_HTML["https://api.indiankanoon.org/doc/9/"] = '<p id="p_1">whole judgment 332 ITR 167 in one block</p>'
    assert paragraph_anchor(url, pat) is None


def _pdf(v):
    run = {"run_id": "r", "created_at": "2026-10-06 10:00:00", "title": "t", "citations_total": 1, "status": "completed",
           "verdicts": [v], "unresolved": [], "summary": {"score": 50}, "mode": "full"}
    return " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())


def test_the_pdf_card_lists_sources_ends_with_the_caution_and_says_mentioned_in():
    v = {"id": "c1", "verdict": "UNVERIFIED_REFERENCE", "citation": CITE, "case_name": "CIT v. Sunbeam", "title": "CIT v. Sunbeam", "claim": "x.",
         "reason": "Cited by Delhi High Court.", "url": "https://indiankanoon.org/doc/1/", "court": "Delhi High Court", "serial_no": 1,
         "sources": [{"publisher": "Taxmann", "domain": "taxmann.com", "title": "CIT v. Sunbeam Auto", "url": "https://www.taxmann.com/a"}],
         "evidence": {"corroboration": {"court": "Delhi High Court", "order_title": "ITO vs DG Housing", "decision_date": "1 March 2012", "url": "https://indiankanoon.org/doc/1/",
                                        "para": 15, "line": 2, "quote": "CIT vs. Sunbeam Auto Ltd. (2011) 332 ITR 167 (Del)"}}}
    text = _pdf(v)
    assert "Cited in order: ITO vs DG Housing (Delhi High Court, 1 March 2012)" in text and "Location: Para 15" in text and "Context: " in text
    assert "Read Judgment Excerpt on IndianKanoon (Para 15)" in text and "Also found in other legal sources (1)" in text and "Taxmann" in text
    assert SEMI_CAUTION in text


def test_no_user_facing_corroborat_wording_is_left():
    root = pathlib.Path(__file__).resolve().parents[2]
    for f in [root / "src" / "report_pdf.py", root / "src" / "evidence.py", root / "src" / "fallback.py", root / "citesafe-web" / "src" / "components" / "VerdictCard.tsx"]:
        assert not re.search(r"Corroborated in|is corroborated|corroborating|corroborates", f.read_text()), f.name


def test_a_page_about_a_similarly_named_case_is_not_a_source():
    r = web(("https://www.casemine.com/j/9", "Cit v. Hero Auto Ltd. | Delhi High Court | Judgment | Law", f"cites {CITE}"),
            ("https://www.taxmann.com/post/x", "2026 (7) TMI 353", f"mentions {CITE}"))
    assert external_sources("CIT v. Sunbeam Auto Ltd.", CITE, r) == []


from src.pivot import _context, find_citing_orders, split_title   # noqa: E402


def test_title_and_decision_date_are_split():
    assert split_title("Income Tax Officer vs Dg Housing Projects Ltd on 1 March, 2012") == ("Income Tax Officer vs Dg Housing Projects Ltd", "1 March 2012")
    assert split_title("No date here") == ("No date here", None)


def test_context_runs_from_the_paragraph_start_to_just_after_the_citation():
    start = IK_TEXT.index("(2011) 332")
    ctx = _context(IK_TEXT, start, start + len(CITE))
    assert ctx.startswith("In the case of Commissioner") and "332 ITR 167 (Del)" in ctx and "16. Next" not in ctx


def test_the_link_uses_a_real_paragraph_anchor_else_a_text_fragment_never_a_made_up_one():
    order = {"href": "https://indiankanoon.org/doc/9/", "title": "ITO vs DG Housing on 1 March, 2012", "body": "", "docsource": "Delhi High Court"}
    _RAW_HTML.pop("https://api.indiankanoon.org/doc/9/", None)
    got = find_citing_orders(CITE, lambda q: [order], lambda u: IK_TEXT)[0]
    assert got["url"] == "https://indiankanoon.org/doc/9/" and got["link"].endswith("#:~:text=332%20ITR%20167") and "#p_15" not in got["link"]
    assert got["para"] == 15 and got["decision_date"] == "1 March 2012" and got["title"] == "ITO vs DG Housing"
