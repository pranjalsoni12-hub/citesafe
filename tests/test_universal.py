import pytest

from src import doctype
from src.acronyms import expand_name, resolved_acronyms
from src.context import context_name
from src.documents import pages_from_text
from src.extractor import (extract_citations, extract_sections, extract_with_offsets, is_vendor_citation,
                           structural_problem)
from src.graph import Deps, _retrieve_one
from src.retriever import (SearchUnavailable, exact_citation, party_query_variants, plan_queries, private_party,
                           retrieve_canonical)
from src.verifier import title_matches


# ---------- acronyms ----------

@pytest.mark.parametrize("raw,expected", [
    ("CIT", "commissioner of income tax"), ("Pr. CIT", "principal commissioner of income tax"),
    ("Addl. CIT", "additional commissioner of income tax"), ("UOI", "union of india"),
    ("State of M.P.", "state of madhya pradesh"), ("Govt. of U.P.", "government of uttar pradesh"),
    ("NHAI", "national highways authority of india"), ("DDA", "delhi development authority"),
    ("SBI", "state bank of india"), ("ROC", "registrar of companies"), ("NCLAT", "national company law appellate tribunal")])
def test_acronyms_are_spelled_out(raw, expected):
    assert expand_name(raw)[1] == expected


def test_ongc_has_both_real_forms_and_expansion_is_capped():
    forms = expand_name("ONGC")
    assert "oil and natural gas corporation" in forms and "oil and natural gas commission" in forms
    assert len(expand_name("Pr. CIT v. ONGC")) <= 4


def test_plain_names_and_lowercase_look_alikes_are_left_alone():
    assert expand_name("Gabriel India Ltd.") == ["Gabriel India Ltd."]
    assert expand_name("The up and down Traders") == ["The up and down Traders"]       # 'up' is not 'Uttar Pradesh'
    assert resolved_acronyms("State of UP") == [{"raw": "UP", "expanded": "Uttar Pradesh"}]


def test_the_title_gate_understands_acronyms_both_ways():
    assert title_matches("Gabriel India Ltd. v. CIT", "Gabriel India Ltd vs Commissioner Of Income Tax on 5 May, 2010")
    assert title_matches("Sunbeam Auto Ltd. v. PCIT", "Sunbeam Auto Ltd vs Principal Commissioner Of Income Tax")
    assert title_matches("Maneka Gandhi v. UOI", "Maneka Gandhi vs Union Of India")
    assert title_matches("Gabriel India v. Commissioner of Income Tax", "Gabriel India Ltd vs CIT")
    assert not title_matches("Gabriel India Ltd. v. CIT", "Gabriel India Ltd vs Bharat Steel Works")


# ---------- vendor citations, sections, structure ----------

def test_tax_and_vendor_reporters_are_recognised():
    t = ("Sunbeam Auto Ltd. v. PCIT, (2011) 332 ITR 167 (Del); [2011] 12 taxmann.com 33 (Del); 2012 (3) DLT 45; "
         "(2013) 258 CTR 12 (Del); (2005) 123 Comp Cas 1 (Del).")
    got = [c["raw_text"] for c in extract_citations(t)]
    assert got == ["(2011) 332 ITR 167 (Del)", "[2011] 12 taxmann.com 33 (Del)", "2012 (3) DLT 45",
                   "(2013) 258 CTR 12 (Del)", "(2005) 123 Comp Cas 1 (Del)"]
    assert all(is_vendor_citation(c) for c in got) and not is_vendor_citation("(2017) 10 SCC 1")
    assert exact_citation("(2011) 332 ITR 167 (Del)") is None and exact_citation("(2011) 4 SCC 5") == "(2011) 4 SCC 5"


def test_sections_are_pulled_from_the_proposition():
    assert extract_sections("The revision under Section 263 and Section 37(1) of the Act, see S. 148A.") == [
        "Section 263", "Section 37(1)", "Section 148A"]


@pytest.mark.parametrize("citation,problem", [
    ("(2099) 1 SCC 5", "future"), ("(1960) 1 SCC 5", "1969"), ("(2020) 0 SCC 4", "0"), ("2019 INSC 5", "2023")])
def test_structurally_impossible_citations(citation, problem):
    assert problem in structural_problem(citation)


def test_a_plausible_but_unfound_citation_is_not_structurally_wrong():
    assert structural_problem("(2021) 14 SCC 982") is None and structural_problem("2023 SCC OnLine Del 5658") is None


# ---------- the waterfall ----------

class Recorder:
    def __init__(self, *answers, default=None):
        self.queries, self.answers, self.default = [], list(answers), default or []

    def __call__(self, q):
        self.queries.append(q)
        a = self.answers.pop(0) if self.answers else self.default
        if isinstance(a, Exception):
            raise a
        return a


def hit(title="Gabriel India Ltd vs Commissioner Of Income Tax on 5 May, 2010"):
    return {"href": "https://indiankanoon.org/doc/5/", "title": title, "body": "tax"}


def test_tier_one_is_skipped_for_itr_and_tier_two_tries_raw_then_expanded():
    rec = Recorder([], [hit()])
    r = retrieve_canonical("Gabriel India Ltd. v. CIT", "(1993) 203 ITR 108 (Bom)", rec)
    assert r["found"] and r["match_basis"] == "PARTY_NAMES"
    assert rec.queries == ['site:indiankanoon.org "Gabriel India Ltd" "CIT"',
                           'site:indiankanoon.org "Gabriel India Ltd" "commissioner of income tax"']


def test_an_open_reporter_still_gets_tier_one_first():
    rec = Recorder([hit()])
    r = retrieve_canonical("Gabriel India Ltd. v. CIT", "(1993) 4 SCC 5", rec, accept=lambda h: True)
    assert r["match_basis"] == "CITATION" and rec.queries == ['site:indiankanoon.org "(1993) 4 SCC 5"']


def test_tier_three_uses_the_private_party_section_forum_and_year():
    rec = Recorder([], [], [hit("Sunbeam Auto Ltd vs Principal Commissioner Of Income Tax on 3 May, 2011")])
    r = retrieve_canonical("Sunbeam Auto Ltd. v. PCIT", "(2011) 332 ITR 167 (Del)", rec, year=2011,
                           court="Delhi High Court", sections=["Section 263"])
    assert r["match_basis"] == "PARTY_YEAR_FORUM"
    assert rec.queries[-1] == 'site:indiankanoon.org "Sunbeam Auto Ltd" "Section 263" Delhi High Court'
    assert private_party("Gabriel India Ltd. v. CIT") == "Gabriel India Ltd"


def test_plan_queries_shape():
    q = plan_queries("Sunbeam Auto v. PCIT", "(2011) 332 ITR 167 (Del)", 2011, "Delhi High Court", ["Section 263"])
    assert q["tier_1_citation"] is None
    assert q["tier_2_expanded_party"] == '"Sunbeam Auto" AND ("PCIT" OR "principal commissioner of income tax")'
    assert q["tier_3_contextual"] == '"Sunbeam Auto" "Section 263" "Delhi High Court" "2011"'
    assert plan_queries("A v. B", "(2001) 4 SCC 9")["tier_1_citation"] == "(2001) 4 SCC 9"


def c_of(name, reporter, year=None):
    return {"id": "c1", "raw_text": reporter, "case_name": name, "reporter": reporter, "year": year, "court": None,
            "claimed_holding": "x", "serial_no": 1}


def test_zero_hits_on_a_vendor_citation_is_fabricated_once_the_web_check_ran_too():
    # an injected search world is closed: IndianKanoon and the web check both returned nothing
    for name, rep, yr in (("Foo Ltd. v. CIT", "(2011) 332 ITR 167 (Del)", 2011), ("Foo v. Bar", "MANU/SC/0540/2010", 2010)):
        kind, payload, _ = _retrieve_one(c_of(name, rep, yr), Deps(search_fn=lambda q: []))
        assert kind == "verdict" and payload["status"] == "FABRICATED_PRECEDENT"


def test_a_vendor_citation_is_only_could_not_confirm_when_the_web_check_could_not_run(monkeypatch):
    from src import retriever
    monkeypatch.setattr(retriever, "default_search", lambda q: [])
    monkeypatch.setattr(retriever, "web_search_configured", lambda: False)
    kind, payload, _ = _retrieve_one(c_of("Foo Ltd. v. CIT", "(2011) 332 ITR 167 (Del)", 2011), Deps())
    assert (kind, payload) == ("unresolved", "not_confirmed")


def test_zero_hits_on_an_open_citation_after_every_tier_is_fabricated():
    rec = Recorder()
    kind, payload, _ = _retrieve_one(c_of("Foo Ltd. v. CIT", "(2021) 14 SCC 982", 2021), Deps(search_fn=rec))
    assert kind == "verdict" and payload["status"] == "FABRICATED_PRECEDENT"
    assert len(rec.queries) >= 4          # citation, raw names, expanded names, then party + year + forum


def test_an_impossible_vendor_citation_is_fabricated_not_merely_unconfirmed():
    kind, payload, _ = _retrieve_one(c_of("Foo v. Bar", "(2099) 5 ITR 1 (Del)", 2099), Deps(search_fn=lambda q: []))
    assert kind == "verdict" and "future" in payload["discrepancy_notes"]


def test_a_search_outage_is_never_turned_into_a_verdict():
    kind, payload, _ = _retrieve_one(c_of("Foo v. Bar", "(2021) 14 SCC 982", 2021),
                                     Deps(search_fn=Recorder(SearchUnavailable("429"), default=[])))
    assert (kind, payload) == ("unresolved", "lookup")


# ---------- document category ----------

def test_a_pleading_is_category_a_and_a_bare_compilation_is_category_b():
    from tests.compilation_fixture import build_compilation_pdf
    from src.compilation import parse_compilation
    from src.documents import load_document
    comp = load_document("c.pdf", build_compilation_pdf())
    parsed = parse_compilation(comp)
    assert doctype.classify(comp, parsed.hierarchy, 12)["document_type"] == doctype.CATEGORY_B
    pleading = pages_from_text("IN THE HIGH COURT OF DELHI\nW.P.(C) 12/2024\nGROUNDS:\nThe order under Section 263 is bad.\n"
                               "PRAYER\nIt is therefore prayed that the order be quashed. K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1.")
    assert doctype.classify(pleading, "flat", 1)["document_type"] == doctype.CATEGORY_A
    assert doctype.classify(pages_from_text("Plain pasted text. Foo v. Bar, (2001) 4 SCC 9."), "flat", 1)[
        "document_type"] == doctype.CATEGORY_A


def test_a_pleading_that_carries_its_own_table_is_still_a_pleading():
    text = ("PRAYER\nIt is prayed that the petition be allowed.\f" + "Sr. No.  Case Title  Citation  Decided On\n"
            "1   A Ltd. v. B   (2001) 4 SCC 9   01.01.2001\n2   C v. D   (2002) 4 SCC 9   01.01.2002\n")
    doc = pages_from_text(text)
    assert doctype.classify(doc, "toa", 2)["document_type"] == doctype.CATEGORY_A


@pytest.mark.parametrize("text,area", [
    ("Revision under Section 263 of the Income Tax Act, assessment year 2012-13.", "Income Tax"),
    ("The arbitral tribunal under Section 37 of the Arbitration Act.", "Commercial Arbitration"),
    ("Bail under the CrPC for a cognizable offence.", "Criminal"),
    ("Writ under Article 226 for violation of Article 21.", "Constitutional"),
    ("Nothing in particular.", "General")])
def test_subject_area(text, area):
    assert doctype.subject_area(text) == area


# ---------- naked citations ----------

def name_for(text):
    (c, s, e), = extract_with_offsets(text)[-1:]
    return context_name(text, s, e)


def test_name_comes_from_the_surrounding_sentences():
    assert name_for("The Delhi High Court in Sunbeam Auto Ltd. held that the revision was invalid. The assessee relied on it. "
                    "Counsel agrees. (2011) 332 ITR 167 (Del).") == "Sunbeam Auto Ltd"
    assert name_for("It was held in Gabriel India Ltd. v. CIT that the order was bad.\n\nThe rule: (1993) 203 ITR 108 (Bom).") \
        == "Gabriel India Ltd v. CIT"


def test_name_comes_from_the_footnote_marker_sentence():
    text = "As laid down by the Supreme Court in Kharak Singh the right is wide [12]. Other text follows here.\n\n12. AIR 1963 SC 1295\n"
    assert name_for(text) == "Kharak Singh"


def test_no_name_is_invented_when_the_context_has_none():
    assert name_for("See Section 263 of the Act. The Court decided. (2011) 332 ITR 167 (Del).") is None


def test_flat_parsing_uses_context_names_and_says_so():
    from src.compilation import parse_compilation
    p = parse_compilation(pages_from_text("The Delhi High Court in Sunbeam Auto Ltd. held the order bad. Counsel submits so. "
                                          "The citation is (2011) 332 ITR 167 (Del)."))
    assert p.citations[0]["case_name"] == "Sunbeam Auto Ltd" and p.meta["c1"]["name_source"] == "context"


def test_a_judgment_cannot_be_reported_in_a_volume_year_before_it_was_decided():
    from src.verifier import year_plausible
    assert not year_plausible("Sunbeam Auto vs CIT on 14 March, 2012", 2011)   # a later order in the same litigation
    assert not year_plausible("Sunbeam Auto vs CIT on 14 March, 2022", 2011)
    assert year_plausible("Sunbeam Auto vs CIT on 9 September, 2009", 2011)    # decided before the volume year
    assert year_plausible("Sunbeam Auto vs CIT on 3 January, 2011", 2011)
