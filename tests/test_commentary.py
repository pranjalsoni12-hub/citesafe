"""Commentary links: ONE search per case through the trusted legal sites, at most 4 of the results the search returned, only those that name the
case or its primary party; relevance decided from the result itself; no page fetch, no model. Fewer than 4 is reported as it is."""
import pytest

from src.commentary import QUERY_SITES, build_query, find_commentary
from tests.test_api import ALICE, BOB, env, login  # noqa: F401  (env is a fixture)

CASE = "National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd."


def r(title, url, body=""):
    return {"title": title, "href": url, "body": body}


RESULTS = [
    r("Boghara Polyfab and the National Insurance Co.: accord and satisfaction explained", "https://www.livelaw.in/a1"),
    r("Economic duress in arbitration: the Boghara Polyfab test", "https://www.scconline.com/blog/a2", "The Supreme Court in National Insurance Co. v. Boghara Polyfab ..."),
    r("Quarterly dispute update", "https://www.mondaq.com/a3", "Among other cases the Supreme Court in National Insurance v Boghara Polyfab held ..."),
    r("Unrelated article on GST", "https://www.taxmann.com/a4", "nothing about this matter"),
    r("Boghara Polyfab revisited", "https://www.barandbench.com/a5", "National Insurance Co. and Boghara Polyfab, a decade on."),
    r("Another Boghara Polyfab note", "https://www.livelaw.in/a6", "National Insurance v. Boghara Polyfab"),
]


def test_exactly_one_search_with_the_loosened_query_and_sites():
    seen = []
    find_commentary(CASE, lambda q: seen.append(q) or RESULTS)
    assert seen == ['"Boghara Polyfab" (site:livelaw.in OR site:scconline.com OR site:barandbench.com OR site:mondaq.com OR site:taxmann.com)']
    assert build_query(CASE) == seen[0] and "site:mondaq.com" in QUERY_SITES


@pytest.mark.parametrize("case,expected", [
    ("Alpha Traders Pvt. Ltd. v. Beta Corp. & Ors.", '"Alpha Traders"'),
    ("Gamma Co. v. Delta Inc.", '"Gamma"'),
    ("Sunbeam Auto Private Limited v. Union of India", '"Sunbeam Auto"'),
    ("Maneka Gandhi v. Union of India", '"Maneka Gandhi"'),
    ("Vodafone International Holdings v. Union of India", '"Vodafone International Holdings"'),
])
def test_corporate_suffixes_are_stripped_and_only_the_distinctive_party_is_quoted(case, expected):
    q = build_query(case)
    assert q.startswith(expected + " (site:livelaw.in") and " v. " not in q and not q.startswith('""')
    assert q.count('"') == 2                                    # no outer quotes around the whole title


def test_two_institutional_parties_fall_back_to_the_unquoted_title_with_the_citation_or_year():
    case = "State of Rajasthan v. Union of India"
    assert build_query(case, "(1977) 3 SCC 592") == f"State of Rajasthan v. Union of India 3 SCC 592 ({QUERY_SITES})"
    assert build_query(case, "AIR 1977 SC 1361") == f"State of Rajasthan v. Union of India 1977 SC 1361 ({QUERY_SITES})"
    assert build_query(case, "Writ Petition No. 12 of 1977") == f"State of Rajasthan v. Union of India 1977 ({QUERY_SITES})"      # no report citation: the year
    assert build_query(case, None) == f"State of Rajasthan v. Union of India ({QUERY_SITES})"
    assert '"' not in build_query(case, "(1977) 3 SCC 592")


def test_at_most_four_in_the_order_returned_and_only_those_naming_the_case():
    out = find_commentary(CASE, lambda q: RESULTS)
    assert [x["url"] for x in out] == ["https://www.livelaw.in/a1", "https://www.scconline.com/blog/a2", "https://www.mondaq.com/a3", "https://www.barandbench.com/a5"]
    assert [x["rank"] for x in out] == [1, 2, 3, 4]
    assert all(x["title"] and x["url"] and x["source_name"] for x in out)


def test_platform_names_and_relevance_are_decided_from_the_result_itself():
    out = find_commentary(CASE, lambda q: RESULTS)
    assert [x["source_name"] for x in out] == ["LiveLaw", "SCC Online", "Mondaq", "Bar & Bench"]
    assert out[0]["relevance_type"] == "DEDICATED_CASE_ANALYSIS" and out[0]["badge_label"] == "Case Analysis"       # both parties in the title
    assert out[1]["relevance_type"] == "DOCTRINAL_COMMENTARY" and out[1]["badge_label"] == "Doctrinal Analysis"     # one party in the title
    assert out[2]["relevance_type"] == "GENERAL_SURVEY" and out[2]["badge_label"] == "Practice Note"                # only the snippet names it


def test_fewer_than_four_are_returned_as_they_are_never_padded():
    out = find_commentary(CASE, lambda q: [RESULTS[0], RESULTS[3]])
    assert len(out) == 1
    assert find_commentary(CASE, lambda q: []) == []


def test_a_page_on_another_site_or_without_a_url_is_dropped():
    junk = [r("Boghara Polyfab note", "https://random-blog.example/x"), {"title": "Boghara Polyfab", "body": ""}]
    assert find_commentary(CASE, lambda q: junk) == []


# ---------- generic institutional parties are ignored ----------

@pytest.mark.parametrize("case,title,expected", [
    ("Union of India v. Sunbeam Auto Ltd.", "Sunbeam Auto and the Union of India: depreciation", "DEDICATED_CASE_ANALYSIS"),
    ("Union of India v. Sunbeam Auto Ltd.", "Depreciation on plant: the Sunbeam Auto ruling | Union of India v. Sunbeam Auto", "DOCTRINAL_COMMENTARY"),
    ("Union of India v. Sunbeam Auto Ltd.", "Depreciation on plant: the Sunbeam Auto ruling", None),                  # names the party but shows neither the other side nor a citation
    ("Maneka Gandhi v. Union of India", "Supreme Court flays Maneka Gandhi for remarks on shelters", None),            # the politician, not the case
    ("Classic Motors Ltd. v. Maruti Udyog Ltd.", "Tata Motors held liable; dealer Classic Motors failed to repair", None),   # a dealer in another dispute
    ("Union of India v. Sunbeam Auto Ltd.", "Union of India and the Constitution: a primer", None),            # the institution alone names no case
    ("State of U.P. v. Ram Lal", "State of Uttar Pradesh budget analysis 2025", None),
    ("CIT v. Gabriel India Ltd.", "Income tax updates: CIT circular on TDS", None),
    ("CIT v. Gabriel India Ltd.", "Gabriel India: deduction of expenditure explained", "DOCTRINAL_COMMENTARY"),
    ("Union of India v. State of Maharashtra", "Union of India and State of Maharashtra water dispute", None),   # both sides institutions and no citation to confirm it
])
def test_common_institutions_never_make_a_page_about_the_case(case, title, expected):
    out = find_commentary(case, lambda q: [r(title.split(" | ")[0], "https://www.livelaw.in/x", title.split(" | ")[1] if " | " in title else "")])
    assert (out[0]["relevance_type"] if out else None) == expected


# ---------- eager: in the verification pipeline, embedded in the card ----------

import asyncio  # noqa: E402

from src import commentary  # noqa: E402
from src.commentary import add_commentary  # noqa: E402
from src.taxonomy import attach  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_cache():
    commentary._CACHE.clear()


def _card(kind="VERIFIED_GOOD_LAW", **extra):
    return attach({"verdict": kind, "citation": "(2009) 1 SCC 267", "case_name": CASE, "reporter": "(2009) 1 SCC 267", "claim": "A discharge voucher signed under economic duress is not a valid accord and satisfaction.",
                   "reason": "r", "url": "https://indiankanoon.org/doc/1/", **extra})


def test_the_links_are_embedded_in_the_card_payload_with_no_click():
    v = add_commentary(_card(), lambda q: RESULTS)
    ext = v["analysis"]["external_resources"]
    # 2026-10-24: only the pages about the brief's point (accord and satisfaction, economic duress) stay; 'a decade on' and a quarterly
    # round-up that merely name the case are hidden
    assert [x["url"] for x in ext["commentary_and_analysis"]] == ["https://www.livelaw.in/a1", "https://www.scconline.com/blog/a2"]
    assert ext["commentary_status"] == "ok" and ext["commentary_and_analysis"][0]["badge_label"] == "Case Analysis"
    assert [x["rank"] for x in ext["commentary_and_analysis"]] == [1, 2] and all("snippet" not in x for x in ext["commentary_and_analysis"])


def test_a_card_whose_point_no_page_discusses_shows_no_commentary():
    v = add_commentary(_card(claim="The limitation period for a money suit runs from the date of the last acknowledgement in writing."),
                       lambda q: RESULTS)
    ext = v["analysis"]["external_resources"]
    assert ext["commentary_and_analysis"] == [] and ext["commentary_status"] == "none_found"


def test_a_search_for_the_same_case_is_made_once():
    calls = []
    add_commentary(_card(), lambda q: calls.append(q) or RESULTS)
    add_commentary(_card(), lambda q: calls.append(q) or RESULTS)
    assert len(calls) == 1


def test_a_fabricated_card_gets_no_search_and_an_outage_leaves_the_verdict_alone():
    calls = []
    f = add_commentary(_card("FABRICATED_PRECEDENT"), lambda q: calls.append(q) or RESULTS)
    assert calls == [] and f["analysis"]["external_resources"]["commentary_and_analysis"] == []

    def down(q):
        raise RuntimeError("serper down")
    v = add_commentary(_card(), down)
    assert v["verdict"] == "VERIFIED_GOOD_LAW" and v["analysis"]["external_resources"]["commentary_status"] == "unavailable"
    assert commentary._CACHE == {}                                   # an outage is not cached as an empty answer


def test_none_found_is_reported_as_such():
    v = add_commentary(_card(), lambda q: [])
    assert v["analysis"]["external_resources"]["commentary_status"] == "none_found"


def test_re_deriving_the_badges_keeps_the_fetched_links():
    v = add_commentary(_card(), lambda q: RESULTS)
    attach(v)
    assert len(v["analysis"]["external_resources"]["commentary_and_analysis"]) == 2


def test_vet_all_embeds_links_in_every_resolved_card_except_a_fabricated_one(tmp_path):
    from src import db
    from src.graph import Deps
    from src.types import RawCitation
    from src.vetstream import vet_all
    from tests.test_api import Client, search

    db.init_db(tmp_path / "c.db")
    searches = []

    def web(q):
        searches.append(q)
        return [r("Maneka Gandhi v. Union of India: personal liberty and travel", "https://www.livelaw.in/m1"),
                r("Maneka Gandhi revisited", "https://www.scconline.com/blog/m2",
                  "Maneka Gandhi v. Union of India, (1978) 1 SCC 248: the right to travel abroad as part of personal liberty")]

    deps = Deps(search_fn=search, client=Client(), db_path=tmp_path / "c.db", web_search_fn=web)
    good = RawCitation(id="c1", raw_text="(1978) 1 SCC 248", case_name="Maneka Gandhi v. Union of India", reporter="(1978) 1 SCC 248", year=1978,
                       court="Supreme Court of India", claimed_holding="Liberty includes travel abroad.", serial_no=1)
    fake = RawCitation(id="c2", raw_text="(2021) 14 SCC 982", case_name="Quasar Traders v. Union of India", reporter="(2021) 14 SCC 982", year=2021,
                       court="Supreme Court of India", claimed_holding="Delay is condonable.", serial_no=2)
    events = []

    async def emit(e):
        events.append(e)

    verdicts, _ = asyncio.run(vet_all([good, fake], deps, emit))
    by = {v["id"]: v for v in verdicts}
    assert by["c1"]["verdict"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED")
    ext = by["c1"]["analysis"]["external_resources"]
    assert ext["commentary_status"] == "ok" and [x["source_name"] for x in ext["commentary_and_analysis"]] == ["LiveLaw", "SCC Online"]
    assert by["c2"]["verdict"] == "FABRICATED_PRECEDENT" and by["c2"]["analysis"]["external_resources"]["commentary_and_analysis"] == []
    mine = [q for q in searches if "site:mondaq.com" in q]               # the existence check's own web searches are not commentary searches
    assert len(mine) == 1 and "Maneka" in mine[0]                         # one search, for the one real case; none for the fabricated one
    emitted = {e["data"]["id"]: e["data"] for e in events if e["type"] == "citation_resolved"}
    assert emitted["c1"]["analysis"]["external_resources"]["commentary_and_analysis"]      # already in the streamed card


# ---------- two institutional parties: kept only when the citation confirms the case ----------

INST = "State of Rajasthan v. Union of India"
INST_CITE = "(1977) 3 SCC 592"


def test_an_institutional_pair_keeps_only_results_carrying_the_citation_and_both_names():
    good = r("State of Rajasthan v. Union of India (1977) 3 SCC 592: dissolution of assemblies", "https://www.scconline.com/blog/a")
    note = r("Federalism in India", "https://www.livelaw.in/b", "In State of Rajasthan v. Union of India, (1977) 3 SCC 592, the Court held ...")
    no_cite = r("State of Rajasthan v. Union of India: a short note", "https://www.mondaq.com/c")
    other = r("State of Bihar v. Union of India (1977) 3 SCC 592 commentary", "https://www.taxmann.com/d")
    out = find_commentary(INST, lambda q: [good, note, no_cite, other], INST_CITE)
    assert [x["url"] for x in out] == ["https://www.scconline.com/blog/a", "https://www.livelaw.in/b"]
    assert [x["relevance_type"] for x in out] == ["DEDICATED_CASE_ANALYSIS", "GENERAL_SURVEY"]


def test_an_institutional_pair_without_a_citation_keeps_nothing():
    res = [r("State of Rajasthan v. Union of India: a note", "https://www.livelaw.in/a")]
    assert find_commentary(INST, lambda q: res) == []


def test_add_commentary_forwards_the_cards_reporter_to_the_search():
    seen = []
    v = _card(case_name=INST, reporter=INST_CITE, citation=INST_CITE)
    add_commentary(v, lambda q: seen.append(q) or [])
    assert seen == [f"State of Rajasthan v. Union of India 3 SCC 592 ({QUERY_SITES})"]


# ---------- generality: party-name formats from any bench ----------

from src.commentary import clean_party  # noqa: E402


@pytest.mark.parametrize("raw,clean", [
    ("M/s. Anand Traders (P) Ltd.", "Anand Traders"),
    ("Smt. Kamla Devi", "Kamla Devi"),
    ("Dr. R.K. Sharma & Others", "R.K. Sharma"),
    ("Hindustan Zinc Limited (In Liquidation)", "Hindustan Zinc"),
    ("XYZ & Co.", "XYZ"),
    ("Pandey Brothers and Sons", "Pandey Brothers and Sons"),                 # a name's own 'and' stays
    ("K. Krishna Reddy (Retd.) through LRs", "K. Krishna Reddy"),
    ("Messrs. Ramesh Chand and Anr.", "Ramesh Chand"),
    ("The Karnataka Bank Ltd.", "Karnataka Bank"),
    ("Boghara Polyfab Pvt. Ltd.", "Boghara Polyfab"),
])
def test_clean_party_strips_honorifics_suffixes_and_procedural_brackets_only(raw, clean):
    assert clean_party(raw) == clean


@pytest.mark.parametrize("case,quoted", [
    ("M/s. Anand Traders (P) Ltd. v. The State of Punjab", '"Anand Traders"'),
    ("Smt. Kamla Devi v. Commissioner of Income-tax, Delhi", '"Kamla Devi"'),
    ("Dr. R.K. Sharma & Others v. Union of India through Secretary", '"R.K. Sharma"'),
    ("Hindustan Zinc Limited (In Liquidation) v. State (NCT of Delhi)", '"Hindustan Zinc"'),
    ("XYZ & Co. v. Registrar of Companies", '"XYZ"'),                         # a short private name is still a name, not an institution
    ("TVS Motor Co. Ltd. v. Competition Commission of India", '"TVS Motor"'),
    ("K. Krishna Reddy v. M/s Ramanamma and Anr.", '"K. Krishna Reddy"'),
])
def test_the_distinctive_party_is_quoted_whatever_the_format(case, quoted):
    assert build_query(case, "(2015) 3 SCC 49").startswith(quoted + " (site:")


@pytest.mark.parametrize("case", [
    "State of Karnataka v. State of Tamil Nadu",
    "A.B. Constructions v. Municipal Corporation of Greater Mumbai",          # initials and a business noun alone name nothing
    "Re: Suo Motu Writ Petition (C) No. 3 of 2020",
    "Commissioner of Income-tax v. Union of India",
])
def test_cases_with_no_distinctive_party_use_the_unquoted_title_and_the_citation(case):
    q = build_query(case, "(2015) 3 SCC 49")
    assert '"' not in q and "3 SCC 49" in q
