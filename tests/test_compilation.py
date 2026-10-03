import io

import pytest

from src.compilation import parse_compilation, parse_text
from src.documents import Document, Page, load_document, pages_from_text
from tests.compilation_fixture import ROWS, build_compilation_pdf


@pytest.fixture(scope="module")
def parsed():
    return parse_compilation(load_document("compilation.pdf", build_compilation_pdf()))


def auth(parsed, serial):
    return next(a for a in parsed.authorities["authorities"] if a["serial_no"] == serial)


def test_the_table_of_authorities_gives_exactly_the_primary_rows(parsed):
    assert parsed.hierarchy == "toa" and parsed.authorities["total_primary_authorities"] == len(ROWS) == 12
    assert [c["case_name"] for c in parsed.citations][:2] == ["National Highways Authority of India v. Ashoka Buildcon Ltd.",
                                                               "K.S. Puttaswamy v. Union of India"]
    assert [a["serial_no"] for a in parsed.authorities["authorities"]] == list(range(1, 13))
    assert all(a["entry_type"] == "PRIMARY" for a in parsed.authorities["authorities"])


def test_cells_stay_bound_to_their_row_even_when_a_cell_wraps(parsed):
    one = auth(parsed, 1)         # title wraps onto two lines AND the citation wraps ("... Del" / "5658")
    assert one["case_name"] == "National Highways Authority of India v. Ashoka Buildcon Ltd."
    assert one["citation"] == "2023 SCC OnLine Del 5658" and one["decision_date"] == "13.09.2023"
    assert one["claimed_proposition_summary"].startswith("Quantification of compensation for non-commencement")
    assert one["court_forum"] == "Delhi High Court"
    ten = auth(parsed, 10)
    assert ten["case_name"].endswith("Oil & Natural Gas Commission of India") and ten["citation"] == "(2010) 11 SCC 296"
    assert ten["claimed_proposition_summary"] == "Limited scope of interference with arbitral awards."


def test_embedded_citations_belong_to_their_parent_with_page_context_and_role(parsed):
    twelve = auth(parsed, 12)
    assert twelve["case_name"] == "National Highways Authority of India v. PNC-BEL (JV)"
    sec = {s["cited_as"][:10]: s for s in twelve["secondary_citations_embedded"]}
    sumitomo, builders = sec["Sumitomo H"], sec["Associate "]
    assert sumitomo["entry_type"] == "SECONDARY" and sumitomo["status_flag"] == "INTERNAL_REFERENCE_OK"
    assert sumitomo["citation"] == "(2010) 11 SCC 296 / MANU/SC/0540/2010"                  # parallel ids merged
    assert sumitomo["found_in_primary_case"] == "National Highways Authority of India v. PNC-BEL (JV) [Sr. No. 12]"
    assert sumitomo["page_number"] in twelve["page_found"] and "legitimate process" in sumitomo["quoted_context"]
    assert sumitomo["role"] == "Cited with approval" and builders["role"] == "Distinguished"   # role is per sentence
    assert parsed.authorities["total_secondary_citations"] == 2


def test_secondary_citations_never_become_primary_rows_or_get_verified(parsed):
    ids = {c["reporter"] for c in parsed.citations}
    assert "(2010) 11 SCC 296 / MANU/SC/0540/2010" not in ids and len(parsed.citations) == 12   # only grid rows are vetted
    assert all(not a["secondary_citations_embedded"] for a in parsed.authorities["authorities"] if a["serial_no"] != 12)


def test_primary_records_feed_the_verifier(parsed):
    c = parsed.citations[11]
    assert c["case_name"] == "National Highways Authority of India v. PNC-BEL (JV)" and c["serial_no"] == 12
    assert c["reporter"] == "2019 SCC OnLine Del 9461" and c["year"] == 2019 and c["court"] == "Delhi High Court"
    assert c["claimed_holding"] == "Scope of judicial review under Section 37 of the A&C Act."


def test_a_row_may_break_across_a_page_without_losing_its_cells():
    parsed = parse_compilation(load_document("c.pdf", build_compilation_pdf(filler_rows=45)))
    assert parsed.hierarchy == "toa" and parsed.authorities["total_primary_authorities"] == 57
    serials = [a["serial_no"] for a in parsed.authorities["authorities"]]
    assert serials == list(range(1, 58))
    for a in parsed.authorities["authorities"]:
        assert a["case_name"] and a["citation"], a["serial_no"]      # nothing lost at the page seam
    assert auth(parsed, 12)["citation"] == "2019 SCC OnLine Del 9461"


def test_without_a_table_every_citation_is_primary_and_nothing_is_announced():
    parsed = parse_compilation(load_document("c.pdf", build_compilation_pdf(with_toa=False)))
    assert parsed.hierarchy == "flat" and parsed.authorities["total_secondary_citations"] == 0
    assert parsed.notes == []   # a missing Table of Authorities is normal practice, not a diagnostic to show
    assert parsed.authorities["total_primary_authorities"] >= 12
    assert all(a["page_found"] for a in parsed.authorities["authorities"])


def test_pasted_narrative_text_is_flat_and_keeps_the_claim_sentence():
    parsed = parse_compilation(pages_from_text(
        "Privacy is a fundamental right. K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1. "
        "Liberty includes travel. Maneka Gandhi v. Union of India, (1978) 1 SCC 248."))
    assert parsed.hierarchy == "flat" and [c["case_name"] for c in parsed.citations] == [
        "K.S. Puttaswamy v. Union of India", "Maneka Gandhi v. Union of India"]
    assert parsed.citations[0]["serial_no"] == 1 and parsed.authorities["total_primary_authorities"] == 2


def test_text_files_without_a_header_row_still_parse_single_line_rows():
    text = ("TABLE OF AUTHORITIES\n"
            "1   K.S. Puttaswamy v. Union of India   (2017) 10 SCC 1   24.08.2017\n"
            "2   Maneka Gandhi v. Union of India   (1978) 1 SCC 248   25.01.1978\n"
            "\f"
            "Sr. No. 1 - K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1\n"
            "The Court relied on Maneka Gandhi v. Union of India, (1978) 1 SCC 248 with approval in Kharak Singh v. State of "
            "U.P., AIR 1963 SC 1295.\n"
            "Sr. No. 2 - Maneka Gandhi v. Union of India, (1978) 1 SCC 248\nProcedure must be fair.\n")
    parsed = parse_compilation(pages_from_text(text))
    assert parsed.hierarchy == "toa" and [a["serial_no"] for a in parsed.authorities["authorities"]] == [1, 2]
    one = auth(parsed, 1)
    assert one["page_found"] == [2]
    assert [s["citation"] for s in one["secondary_citations_embedded"]] == ["(1978) 1 SCC 248", "AIR 1963 SC 1295"]


def test_manu_and_scc_online_are_recognised_as_vendor_citations():
    from src.extractor import extract_citations, is_vendor_citation
    assert is_vendor_citation("2023 SCC OnLine Del 5658") and is_vendor_citation("MANU/SC/0540/2010")
    assert not is_vendor_citation("(2010) 11 SCC 296") and not is_vendor_citation(None)
    got = extract_citations("The Bench relied on Sumitomo Heavy Industries v. ONGC, MANU/SC/0540/2010.")
    assert got and got[0]["reporter"] == "MANU/SC/0540/2010" and got[0]["court"] == "Supreme Court of India"


def test_documents_keep_page_numbers():
    doc = load_document("c.pdf", build_compilation_pdf())
    assert [p.number for p in doc.pages] == list(range(1, len(doc.pages) + 1)) and len(doc.pages) >= 4
    assert "Sr. No. 12" in doc.text and doc.pages[0].layout
    txt = load_document("a.txt", "page one\fpage two".encode())
    assert [(p.number, p.text) for p in txt.pages] == [(1, "page one"), (2, "page two")]
