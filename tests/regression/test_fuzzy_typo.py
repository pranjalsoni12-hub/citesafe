"""Typo recovery: 'Clasic Moters Ltd. v. Maruti Udyog Ltd., 56 (1997) DLT 166' (misspelt name AND wrong volume) used to go straight to
Fabricated because no search could match the title. A fuzzy party-name match plus a header-confirmed near-miss citation now returns a
Semi-Verified 'Typo Detected' card with a suggested citation; anything weaker stays Fabricated."""
import json

import pytest

from src import db
from src.fuzzy import name_similarity, parties_match
from src.graph import Deps, vet_entity
from src.types import RawCitation

TEXT = ("Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996\n\nEquivalent citations: 1997IAD(DELHI)190, 65(1997)DLT166\n\n"
        "JUDGMENT\n" + "The suit is for a declaration. " * 120)
HIT = {"href": "https://indiankanoon.org/doc/1073965/", "title": "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996",
       "body": "", "docsource": "Delhi High Court"}


class _Llm:
    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "ok", "finding": "supports",
                                                  "supporting_quote": "", "actual_holding": "x"})})()


def _cit(name="Clasic Moters Ltd. v. Maruti Udyog Ltd.", reporter="56 (1997) DLT 166"):
    return RawCitation(id="c1", raw_text=reporter, case_name=name, reporter=reporter, year=1997, court="Delhi High Court",
                       claimed_holding="The four-factor test applies.", serial_no=1)


def _search(q):
    # the index finds the real judgment only by its reporter page and year; neither the misspelt names nor the wrong volume match
    return [HIT] if ("DLT 166" in q and "56 (1997)" not in q and "Clasic" not in q and "Moters" not in q) else []


def _deps(tmp_path, search=_search, doc=lambda u: TEXT):
    db.init_db(tmp_path / "f.db")
    return Deps(search_fn=search, client=_Llm(), db_path=tmp_path / "f.db", doc_fn=doc, web_search_fn=lambda q: [])


def test_a_misspelt_name_and_wrong_volume_is_a_suggestion_not_a_fabrication(tmp_path):
    c = _cit()
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path))
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE"
    d = v["discrepancy"]
    assert d["kind"] == "external" and d["court_records"] == "65 (1997) DLT 166"
    assert d["suggested_citation"] == "Classic Motors Ltd. v. Maruti Udyog Ltd., 65 (1997) DLT 166"
    assert d["suggested_case_name"] == "Classic Motors Ltd. v. Maruti Udyog Ltd."


def test_the_correct_name_with_a_wrong_volume_also_suggests(tmp_path):
    c = _cit(name="Classic Motors Ltd. v. Maruti Udyog Ltd.")
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path, search=lambda q: [HIT] if "56 (1997)" not in q else []))
    assert v["status"] == "UNVERIFIED_REFERENCE" and v["discrepancy"]["suggested_citation"].endswith("65 (1997) DLT 166")


def test_a_similar_page_number_of_an_unrelated_case_stays_fabricated(tmp_path):
    other = {**HIT, "title": "Ram Lal vs State Of Delhi on 2 May, 1997"}
    c = _cit()
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path, search=lambda q: [other] if "DLT 166" in q and "56 (1997)" not in q else []))
    assert v["status"] == "FABRICATED_PRECEDENT"


def test_a_fuzzy_name_match_without_a_near_miss_citation_in_the_header_stays_fabricated(tmp_path):
    other_cite = TEXT.replace("65(1997)DLT166", "12(1997)DLT900")
    c = _cit()
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path, doc=lambda u: other_cite))
    assert v["status"] == "FABRICATED_PRECEDENT"


def test_a_real_looking_fake_is_never_rescued(tmp_path):
    c = _cit(name="Quasar Traders v. Union of India", reporter="(2021) 14 SCC 982")
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path, search=lambda q: []))
    assert v["status"] == "FABRICATED_PRECEDENT"


def test_the_suggestion_is_deterministic(tmp_path):
    c = _cit()
    a = vet_entity(c, [c["reporter"]], _deps(tmp_path))[1]["discrepancy"]
    b = vet_entity(c, [c["reporter"]], _deps(tmp_path))[1]["discrepancy"]
    assert a == b


@pytest.mark.parametrize("a,b,ok", [
    ("Clasic Moters Ltd. v. Maruti Udyog Ltd.", "Classic Motors Ltd. vs Maruti Udyog Ltd. on 13 December, 1996", True),
    ("Classic Motors Ltd. v. Maruti Udyog Ltd.", "Classic Motors Ltd. vs Maruti Udyog Ltd.", True),
    ("Quasar Traders v. Union of India", "Classic Motors Ltd. vs Maruti Udyog Ltd.", False),
    ("Classic Motors Ltd. v. Tata Motors Ltd.", "Classic Motors Ltd. vs Maruti Udyog Ltd.", False),
])
def test_party_names_match_fuzzily_on_both_sides(a, b, ok):
    assert parties_match(a, b) is ok


def test_token_similarity_bounds():
    assert name_similarity("classic", "classic") == 1.0
    assert name_similarity("clasic", "classic") >= 0.8 and name_similarity("moters", "motors") >= 0.8
    assert name_similarity("quasar", "classic") < 0.5


# ---------- other citation shapes (name typo with a right citation; volume off by one) and fakes that must never be rescued ----------

from src.fuzzy import has_name_typo  # noqa: E402
from src import runs  # noqa: E402

BOGHARA = ("National Insurance Co. Ltd. vs Boghara Polyfab Pvt. Ltd. on 8 January, 2009\n\nEquivalent citations: (2009) 1 SCC 267\n\nJUDGMENT\n"
           + "The discharge voucher was obtained under duress. " * 120)
BOGHARA_HIT = {"href": "https://indiankanoon.org/doc/1/", "title": "National Insurance Co. Ltd. vs Boghara Polyfab Pvt. Ltd. on 8 January, 2009",
               "body": "", "docsource": "Supreme Court of India"}
AMBICA = ("Ambica Construction vs Union Of India on 13 May, 2006\n\nEquivalent citations: (2006) 13 SCC 475\n\nJUDGMENT\n" + "The claim is barred. " * 150)
AMBICA_HIT = {"href": "https://indiankanoon.org/doc/2/", "title": "Ambica Construction vs Union Of India on 13 May, 2006", "body": "",
              "docsource": "Supreme Court of India"}


def _by_side(hit):
    """An index that only matches what it is asked about: the correct party side, or the citation string as the header prints it."""
    def search(q):
        return [hit] if ("Boghara" in q or "Polyfab" in q or "Ambica" in q or "SCC 267" in q.replace("(2009) 1 ", "SCC ") and "Bogara" not in q) else []
    return search


def test_a_misspelt_party_name_with_the_right_citation_is_audited_and_carries_a_non_gating_banner(tmp_path):
    c = _cit(name="National Insurance Co. Ltd. v. Bogara Polifab Pvt. Ltd.", reporter="(2009) 1 SCC 267")
    c = {**c, "year": 2009, "court": "Supreme Court of India"}
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path, search=lambda q: [BOGHARA_HIT] if "Bogara" not in q and "Polifab" not in q else [], doc=lambda u: BOGHARA))
    assert kind == "verdict" and v["status"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT")
    d = v["discrepancy"]
    assert d["kind"] == "name" and d["suggested_citation"] == "National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 267"
    assert runs.summarize([{"id": "c1", "verdict": v["status"], "discrepancy": d, "evidence": {}}])["pending"] == 0   # nothing is held back


def test_a_volume_off_by_one_with_the_right_name_suggests_the_registry_volume(tmp_path):
    c = _cit(name="Ambica Construction v. Union of India", reporter="(2006) 14 SCC 475")
    c = {**c, "year": 2006, "court": "Supreme Court of India"}
    kind, v, _ = vet_entity(c, [c["reporter"]], _deps(tmp_path, search=lambda q: [AMBICA_HIT] if "14 SCC" not in q else [], doc=lambda u: AMBICA))
    assert v["status"] == "UNVERIFIED_REFERENCE" and v["discrepancy"]["kind"] == "external"
    assert v["discrepancy"]["suggested_citation"] == "Ambica Construction v. Union of India, (2006) 13 SCC 475"


@pytest.mark.parametrize("cited,title,expected", [
    ("Bogara Polifab Pvt. Ltd. v. State", "Boghara Polyfab Pvt. Ltd. vs State", True),
    ("Associate Builders v. Delhi Development Authority", "Associate Builder vs Delhi Development Authority", False),   # plural, not a typo
    ("CIT v. Gabriel India Ltd.", "Commissioner Of Income Tax vs Gabriel India Ltd.", False),                        # abbreviation, not a typo
    ("Maneka Gandhi v. Union of India", "Maneka Gandhi vs Union Of India", False),                                  # identical
])
def test_name_typo_detection_ignores_plurals_and_abbreviations(cited, title, expected):
    assert has_name_typo(cited, title) is expected


@pytest.mark.parametrize("name,reporter", [
    ("Maneka Gandhi v. Union of India", "(1985) 9 SCC 999"),
    ("Associate Builders v. Delhi Development Authority", "(2009) 3 SCC 49"),
    ("Quasar Traders v. Union of India", "(2021) 14 SCC 982"),
])
def test_fakes_with_coincidental_numbers_are_never_rescued(tmp_path, name, reporter):
    """The index holds the REAL same-name judgment; its header is three numbers or a different volume away from the invented citation."""
    real = {"href": "https://indiankanoon.org/doc/7/", "title": f"{name.replace(' v. ', ' vs ')} on 25 January, 1978", "body": "", "docsource": "Supreme Court of India"}
    text = f"{real['title']}\n\nEquivalent citations: (1978) 1 SCC 248\n\nJUDGMENT\n" + "x. " * 1500
    c = {**_cit(name=name, reporter=reporter), "year": int(reporter[1:5]), "court": "Supreme Court of India"}
    kind, v, _ = vet_entity(c, [reporter], _deps(tmp_path, search=lambda q: [real], doc=lambda u: text))
    assert v["status"] == "FABRICATED_PRECEDENT" or (v["status"] == "UNVERIFIED_REFERENCE" and not (v.get("discrepancy") or {}).get("suggested_citation"))
