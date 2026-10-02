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
    retriever.default_search("Maneka Gandhi")
    assert no_real_backoff_sleeps == [] and retriever.ik_status() == "error"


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


# ---------- IndianKanoon API: party names first ----------

def test_with_the_api_the_party_name_query_runs_first_and_saves_a_call(monkeypatch, token):
    doc = {"tid": 1, "title": "K.S. Puttaswamy vs Union Of India", "headline": "privacy", "docsource": "SC"}
    net = install(monkeypatch, {"docs": [doc]})
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1")
    assert r["found"] and r["relaxed"] and len(net.requests) == 1
    assert "Puttaswamy" in net.requests[0].full_url and "SCC" not in net.requests[0].full_url


def test_with_the_api_strict_is_the_fallback_when_party_names_find_nothing(monkeypatch, token):
    doc = {"tid": 2, "title": "Other vs Case", "headline": "x", "docsource": "SC"}
    net = install(monkeypatch, {"docs": []}, {"docs": [doc]})
    r = retrieve_canonical("Other v. Case", "(2001) 1 SCC 1", accept=None)
    assert r["found"] and not r["relaxed"] and len(net.requests) == 2


def test_verdict_cache_is_keyed_by_claim_and_model_and_skips_unsuitable_verdicts(monkeypatch):
    from src import vetcache
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "1")
    c1 = {"id": "c1", "raw_text": "x", "case_name": "A v. B", "reporter": "(2000) 1 SCC 1", "year": None,
          "court": None, "claimed_holding": "Bail is a right."}
    c2 = {**c1, "claimed_holding": "Bail is not a right."}
    k1, k2, k3 = vetcache.make_key(c1, "m1"), vetcache.make_key(c2, "m1"), vetcache.make_key(c1, "m2")
    assert len({k1, k2, k3}) == 3
    assert vetcache.make_key({**c1, "case_name": "a  v.  b"}, "m1") == k1   # normalized
    verdict = {"citation_id": "c1", "status": "VERIFIED_GOOD_LAW", "source": "LIVE_SCRAPE"}
    vetcache.put(k1, verdict)
    vetcache.put(k2, {**verdict, "status": "FABRICATED_PRECEDENT"})        # never cached
    assert vetcache.get(k1)["status"] == "VERIFIED_GOOD_LAW" and vetcache.get(k2) is None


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
    net = install(monkeypatch, {"docs": []}, {"docs": []})
    retrieve_canonical("Vishaka v. State of Rajasthan", "(1997) 6 SCC 241", year=1997)
    first = net.requests[0].full_url
    assert "fromdate%3A1-1-1992" in first and "todate%3A31-12-1997" in first


def test_among_several_judgments_the_one_decided_nearest_the_citation_year_wins():
    order = {"href": "https://indiankanoon.org/doc/1/", "title": "K.S. Puttaswamy vs Union Of India on 11 August, 2015", "body": "reference"}
    judgment = {"href": "https://indiankanoon.org/doc/2/", "title": "K.S. Puttaswamy vs Union Of India on 24 August, 2017", "body": "judgment"}
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", lambda q: [order, judgment], year=2017)
    assert r["canonical_url"].endswith("/doc/2/")
    r = retrieve_canonical("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", lambda q: [order, judgment])   # no year: ranking kept
    assert r["canonical_url"].endswith("/doc/1/")
