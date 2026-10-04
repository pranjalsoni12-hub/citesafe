import io
import urllib.error

import pytest

from src import resilience, retriever
from src.retriever import SearchUnavailable, retrieve_canonical
from tests.test_ik_api import DOC, FakeNet, Resp, TOKEN, http_error  # noqa: F401


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(retriever, "get_ik_token", lambda: TOKEN)


def install(monkeypatch, *items):
    net = FakeNet(*items)
    monkeypatch.setattr(retriever.urllib.request, "urlopen", net)
    return net


# ---------- headers ----------

def test_api_requests_send_accept_headers_and_an_identifying_agent(monkeypatch, token):
    net = install(monkeypatch, {"docs": [DOC]})
    retriever._ik_api_search("Maneka Gandhi", TOKEN)
    h = {k.lower(): v for k, v in net.requests[0].header_items()}
    assert h["authorization"] == f"Token {TOKEN}" and h["accept"] == "application/json"
    assert h["accept-language"].startswith("en") and h["user-agent"] == retriever.IK_USER_AGENT


def test_user_agent_can_be_overridden_by_env(monkeypatch, token):
    monkeypatch.setenv("CITESAFE_USER_AGENT", "Mozilla/5.0 custom")
    net = install(monkeypatch, {"docs": [DOC]})
    retriever._ik_api_search("Maneka Gandhi", TOKEN)
    assert {k.lower(): v for k, v in net.requests[0].header_items()}["user-agent"] == "Mozilla/5.0 custom"


# ---------- pacing ----------

def test_consecutive_requests_are_paced_between_1_2_and_2_5_seconds(monkeypatch, no_real_backoff_sleeps):
    monkeypatch.delenv("CITESAFE_PACING_S")
    monkeypatch.setattr(retriever.random, "uniform", lambda a, b: (a, b) and 2.0)
    clock = {"t": 100.0}
    monkeypatch.setattr(retriever.time, "monotonic", lambda: clock["t"])
    retriever.reset_ik_state()
    retriever._pace()                       # first request after idle: no delay
    assert no_real_backoff_sleeps == []
    retriever._pace()                       # immediately after: waits the full gap
    assert no_real_backoff_sleeps == [2.0]
    clock["t"] += 5                         # a long pause already exceeded the gap
    retriever._pace()
    assert no_real_backoff_sleeps == [2.0]


def test_pacing_gap_is_drawn_from_the_configured_range(monkeypatch):
    seen = []
    monkeypatch.delenv("CITESAFE_PACING_S")
    monkeypatch.setattr(retriever.random, "uniform", lambda a, b: seen.append((a, b)) or a)
    retriever._pace()
    assert seen == [(1.2, 2.5)]
    monkeypatch.setenv("CITESAFE_PACING_S", "3,4")
    retriever._pace()
    assert seen[-1] == (3.0, 4.0)


def test_pacing_can_be_disabled(monkeypatch, no_real_backoff_sleeps):
    monkeypatch.setenv("CITESAFE_PACING_S", "0")
    for _ in range(3):
        retriever._pace()
    assert no_real_backoff_sleeps == []


# ---------- 429 / Retry-After ----------

def test_retry_after_is_honoured_and_capped(monkeypatch, token, no_real_backoff_sleeps):
    err = urllib.error.HTTPError("u", 429, "x", {"Retry-After": "7"}, io.BytesIO(b""))
    install(monkeypatch, err, {"docs": [DOC]})
    assert retriever.default_search("Maneka Gandhi")[0]["docsource"] == DOC["docsource"]
    assert no_real_backoff_sleeps == [7.0]
    big = urllib.error.HTTPError("u", 429, "x", {"Retry-After": "600"}, io.BytesIO(b""))
    no_real_backoff_sleeps.clear()
    install(monkeypatch, big, {"docs": [DOC]})
    retriever.default_search("Maneka Gandhi")
    assert no_real_backoff_sleeps == [resilience.MAX_RETRY_AFTER_S]


def test_429_without_header_uses_normal_backoff(monkeypatch, token, no_real_backoff_sleeps):
    install(monkeypatch, http_error(429), {"docs": [DOC]})
    retriever.default_search("Maneka Gandhi")
    assert no_real_backoff_sleeps == [2]


def test_403_still_gives_up_immediately(monkeypatch, token, no_real_backoff_sleeps):
    monkeypatch.setattr(retriever, "_ddg_search", lambda q: [])
    install(monkeypatch, http_error(403))
    with pytest.raises(retriever.SearchUnavailable):   # an IndianKanoon outage + an empty stand-in is not "no such case"
        retriever.default_search("Maneka Gandhi")
    assert no_real_backoff_sleeps == [] and retriever.ik_status() == "error"


def test_when_indiankanoon_fails_but_the_stand_in_finds_hits_they_are_returned(monkeypatch, token, no_real_backoff_sleeps):
    hit = {"href": "https://indiankanoon.org/doc/1/", "title": "Maneka Gandhi vs Union Of India", "body": "x"}
    monkeypatch.setattr(retriever, "_ddg_search", lambda q: [hit])
    install(monkeypatch, http_error(403))
    assert retriever.default_search("Maneka Gandhi") == [hit]


# ---------- strict -> relaxed fallback ----------

HIT = {"href": "https://indiankanoon.org/doc/1/", "title": "K.S. Puttaswamy vs Union Of India", "body": "privacy"}


def test_a_failing_strict_lookup_still_tries_the_party_name_query():
    queries = []

    def search(q):
        queries.append(q)
        if len(queries) == 1:
            raise SearchUnavailable("429")
        return [HIT]
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", search)
    assert r["found"] and r["relaxed"] and len(queries) == 2
    assert '"K.S. Puttaswamy" "Union of India"' in queries[1]


def test_both_lookups_failing_raises_so_the_citation_is_unresolved():
    def search(q):
        raise SearchUnavailable("429")
    with pytest.raises(SearchUnavailable):
        retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", search)


def test_a_failing_strict_lookup_without_a_case_name_raises():
    def search(q):
        raise SearchUnavailable("429")
    with pytest.raises(SearchUnavailable):
        retrieve_canonical("", "(2017) 10 SCC 1", search)


# ---------- SearXNG ----------

def searx_payload():
    return {"results": [{"url": "https://indiankanoon.org/doc/5/", "title": "A vs B", "content": "text"}]}


def test_searxng_is_the_last_resort_only_when_configured(monkeypatch):
    def down(q):
        raise SearchUnavailable("ddg down")
    monkeypatch.setattr(retriever, "_ddg_search", down)
    with pytest.raises(SearchUnavailable):
        retriever.default_search("A v. B")           # SEARXNG_URL unset -> not tried
    monkeypatch.setenv("SEARXNG_URL", "https://searx.example/")
    net = install(monkeypatch, searx_payload())
    out = retriever.default_search("A v. B")
    assert out == [{"href": "https://indiankanoon.org/doc/5/", "title": "A vs B", "body": "text"}]
    assert net.requests[0].full_url.startswith("https://searx.example/search?")
    assert "format=json" in net.requests[0].full_url


def test_searxng_failure_is_reported_as_search_unavailable(monkeypatch):
    def down(q):
        raise SearchUnavailable("ddg down")
    monkeypatch.setattr(retriever, "_ddg_search", down)
    monkeypatch.setenv("SEARXNG_URL", "https://searx.example")
    install(monkeypatch, *[OSError("boom")] * 3)
    with pytest.raises(SearchUnavailable):
        retriever.default_search("A v. B")


# ---------- the three search attempts ----------

def test_with_the_api_the_exact_citation_is_attempt_one_and_wins_when_it_hits(monkeypatch, token):
    doc = {"tid": 1, "title": "K.S. Puttaswamy vs Union Of India", "headline": "privacy", "docsource": "SC"}
    net = install(monkeypatch, {"docs": [doc]})
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1")
    assert r["found"] and r["match_basis"] == "CITATION" and not r["relaxed"] and len(net.requests) == 1
    assert "2017" in net.requests[0].full_url and "Puttaswamy" not in net.requests[0].full_url


def test_party_names_are_attempt_two_with_the_year_range(monkeypatch, token):
    doc = {"tid": 2, "title": "K.S. Puttaswamy vs Union Of India", "headline": "x", "docsource": "SC"}
    net = install(monkeypatch, {"docs": []}, {"docs": [doc]})
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", year=2017)
    assert r["found"] and r["match_basis"] == "PARTY_NAMES" and r["relaxed"] and len(net.requests) == 2
    second = net.requests[1].full_url
    assert "Puttaswamy" in second and "fromdate%3A1-1-2012" in second and "todate%3A31-12-2020" in second


def test_attempt_three_adds_year_and_forum_and_only_then_is_a_case_not_found(monkeypatch, token):
    net = install(monkeypatch, {"docs": []}, {"docs": []}, {"docs": []}, {"docs": []})
    r = retrieve_canonical("Foo Ltd. v. Bar", "(2001) 4 SCC 9", year=2001, court="Supreme Court of India")
    assert not r["found"] and len(net.requests) == 4
    title_q, third = net.requests[2].full_url, net.requests[3].full_url
    assert "title%3A+%22Foo%22" in title_q and "doctypes%3A+supremecourt" in title_q and "fromdate%3A1-1-1996" in title_q
    assert "2001" not in third and "doctypes%3A+supremecourt" in third
    assert r["query_used"].count(" | ") == 3          # the note records every attempt that was made


def test_attempt_three_finds_a_case_the_first_two_missed(monkeypatch, token):
    doc = {"tid": 3, "title": "Foo Ltd vs Bar on 5 May, 2001", "headline": "x", "docsource": "SC"}
    install(monkeypatch, {"docs": []}, {"docs": []}, {"docs": []}, {"docs": [doc]})
    r = retrieve_canonical("Foo Ltd. v. Bar", "(2001) 4 SCC 9", year=2001, court="Supreme Court of India")
    assert r["found"] and r["match_basis"] == "PARTY_YEAR_FORUM"


def test_the_title_query_finds_a_judgment_that_plain_queries_bury_under_citing_orders(monkeypatch, token):
    citing = {"tid": 1, "title": "Spicejet Limited vs Kal Airways on 17 May, 2024", "headline": "x", "docsource": "Delhi High Court"}
    real = {"tid": 2, "title": "Ssangyong Engineering And ... vs National Highways Authority Of ... on 8 May, 2019",
            "headline": "x", "docsource": "Supreme Court of India"}
    net = install(monkeypatch, {"docs": [citing]}, {"docs": [citing]}, {"docs": [citing]}, {"docs": [real]})
    r = retrieve_canonical("Ssangyong Engineering & Construction Co. Ltd. v. NHAI", "(2019) 15 SCC 131", year=2019,
                           court="Supreme Court of India",
                           accept=lambda h: "ssangyong" in h["title"].lower())
    assert r["found"] and r["canonical_url"].endswith("/2/")
    assert "title%3A+%22Ssangyong+Engineering%22" in net.requests[-1].full_url      # '&' and 'Co. Ltd' are not in the title query


def test_vendor_citations_skip_attempt_one():
    queries = []

    def search(q):
        queries.append(q)
        return [{"href": "https://indiankanoon.org/doc/9/", "title": "NHAI vs PNC-BEL (JV) on 26 July, 2019", "body": ""}] \
            if "PNC" in q else []
    r = retrieve_canonical("NHAI v. PNC-BEL (JV)", "2019 SCC OnLine Del 9461 / MANU/DE/1234/2019", search, year=2019)
    assert r["found"] and r["match_basis"] == "PARTY_NAMES"
    assert len(queries) == 1 and "SCC OnLine" not in queries[0] and "MANU" not in queries[0]
    assert retriever.exact_citation("2019 SCC OnLine Del 9461 / (2019) 7 SCC 1") == "(2019) 7 SCC 1"
    assert retriever.exact_citation("MANU/SC/0540/2010") is None


def test_a_failed_attempt_with_no_hits_is_unresolved_not_fabricated():
    calls = {"n": 0}

    def search(q):
        calls["n"] += 1
        if calls["n"] == 2:
            raise SearchUnavailable("429")
        return []
    with pytest.raises(SearchUnavailable):
        retrieve_canonical("Foo Ltd. v. Bar", "(2001) 4 SCC 9", search, year=2001)


def test_citation_confirmation_reads_the_judgment_header():
    header = "Foo vs Bar on 5 May, 2001\nEquivalent citations: AIR 2001 SC 55, (2001) 4 SCC 9, 2001 (3) SCALE 1\n" + "x" * 2500
    assert retriever.citation_in_text("(2001) 4 SCC 9", header) is True
    assert retriever.citation_in_text("(2019) 22 SCC 455", header) is False
    assert retriever.citation_in_text("2019 SCC OnLine Del 9461 / (2001) 4 SCC 9", header) is True    # any variant
    assert retriever.citation_in_text("(2001) 4 SCC 9", "short search snippet") is None            # nothing to check
    no_scc = "Foo vs Bar\nEquivalent citations: AIR 2010 SUPREME COURT 3400, (2010) 7 SCALE 279\n" + "x" * 2500
    assert retriever.citation_in_text("(2010) 11 SCC 296", no_scc) is None   # header omits SCC: proves nothing
    assert retriever.citation_in_text("AIR 2011 SC 9", no_scc) is False       # header lists a different AIR cite: contradiction
    assert retriever.citation_in_text(None, header) is None


# ---------- same-name, wrong-year judgments ----------

def test_year_plausibility_rules():
    from src.verifier import year_plausible, citation_year
    assert year_plausible("Vishaka & Ors vs State Of Rajasthan on 13 August, 1997", 1997)
    assert year_plausible("Lalita Kumari vs Govt.Of U.P. on 12 November, 2013", 2014)      # reported a year later
    assert not year_plausible("Vishaka vs State Of Rajasthan on 13 October, 2022", 1997)   # decided 25 years AFTER
    assert not year_plausible("Old Case vs State on 1 May, 1960", 2001)                    # far too old for that volume
    assert year_plausible("Title without a date", 1997) and year_plausible("Anything on 1 May, 1960", None)
    assert citation_year({"year": None, "reporter": "(1997) 6 SCC 241"}) == 1997
    assert citation_year({"year": 2022, "reporter": None}) == 2022 and citation_year({"year": None, "reporter": "x"}) is None


def test_the_right_year_judgment_is_chosen_over_a_later_same_name_case():
    from src.graph import Deps, _retrieve_one
    wrong = {"href": "https://indiankanoon.org/doc/2/", "title": "Vishaka vs State Of Rajasthan on 13 October, 2022", "body": "bail"}
    right = {"href": "https://indiankanoon.org/doc/1/", "title": "Vishaka & Ors vs State Of Rajasthan & Ors on 13 August, 1997", "body": "guidelines"}
    c = {"id": "c1", "raw_text": "(1997) 6 SCC 241", "case_name": "Vishaka v. State of Rajasthan", "reporter": "(1997) 6 SCC 241",
         "year": 1997, "court": None, "claimed_holding": "x"}
    kind, r, _ = _retrieve_one(c, Deps(search_fn=lambda q: [wrong, right], doc_fn=lambda u: None))
    assert kind == "retrieval" and r["canonical_url"].endswith("/doc/1/")
    kind, r, _ = _retrieve_one(c, Deps(search_fn=lambda q: [wrong], doc_fn=lambda u: None))
    assert kind == "verdict" and r["status"] == "FABRICATED_PRECEDENT"        # only a wrong-year namesake exists


def test_with_the_api_the_search_is_limited_to_the_citations_years(monkeypatch, token):
    net = install(monkeypatch, *([{"docs": []}] * 5))
    retrieve_canonical("Vishaka v. State of Rajasthan", "(1997) 6 SCC 241", year=1997)
    second = net.requests[1].full_url
    assert "fromdate%3A1-1-1992" in second and "todate%3A31-12-2000" in second


def test_among_several_judgments_the_one_decided_nearest_the_citation_year_wins():
    order = {"href": "https://indiankanoon.org/doc/1/", "title": "K.S. Puttaswamy vs Union Of India on 11 August, 2015", "body": "reference"}
    judgment = {"href": "https://indiankanoon.org/doc/2/", "title": "K.S. Puttaswamy vs Union Of India on 24 August, 2017", "body": "judgment"}
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", lambda q: [order, judgment], year=2017)
    assert r["canonical_url"].endswith("/doc/2/")
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", lambda q: [order, judgment])   # no year: ranking kept
    assert r["canonical_url"].endswith("/doc/1/")
