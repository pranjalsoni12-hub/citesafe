import importlib
import sys

import pytest

from src import retriever
from src.retriever import (
    split_parties,
    build_relaxed_query,
    build_strict_query,
    parse_results,
    retrieve_canonical,
)

DOC = {"href": "https://indiankanoon.org/doc/12345/?formInput=x",
       "title": "State Of Maharashtra vs Ram Kumar on 5 May, 2010 - Indian Kanoon",
       "body": "Bail is a right ..."}


class FakeSearch:
    def __init__(self, *responses):
        self.responses, self.queries = list(responses), []

    def __call__(self, query):
        self.queries.append(query)
        return self.responses.pop(0) if self.responses else []


def test_query_builders():
    assert build_strict_query("A v. B", "(2010) 5 SCC 100") == \
        'site:indiankanoon.org "A v. B" "(2010) 5 SCC 100"'
    assert build_relaxed_query("A v. B") == 'site:indiankanoon.org "A" "B"'
    assert build_relaxed_query("Maneka Gandhi vs. Union of India") == \
        'site:indiankanoon.org "Maneka Gandhi" "Union of India"'
    assert build_relaxed_query("Solo Name") == 'site:indiankanoon.org "Solo Name"'
    assert build_strict_query("A v. B", None) == 'site:indiankanoon.org "A v. B"'


def test_parse_results_filters_and_cleans():
    raw = [
        {"href": "https://example.com/doc/1/", "title": "x", "body": "y"},
        {"href": "https://indiankanoon.org/search/?formInput=a", "title": "x"},
        {"href": "https://indiankanoon.org/docfragment/9/", "title": "x"},
        DOC,
    ]
    hits = parse_results(raw)
    assert len(hits) == 1
    assert hits[0]["url"] == "https://indiankanoon.org/doc/12345/"
    assert hits[0]["title"] == "State Of Maharashtra vs Ram Kumar on 5 May, 2010"
    assert hits[0]["snippet"] == "Bail is a right ..."
    assert parse_results([]) == [] and parse_results(None) == []


def test_strict_hit_does_not_relax():
    search = FakeSearch([DOC])
    r = retrieve_canonical("A v. B", "(2010) 5 SCC 100", search)
    assert r["found"] and not r["relaxed"] and r["hit_count"] == 1
    assert r["canonical_url"] == "https://indiankanoon.org/doc/12345/"
    assert len(search.queries) == 1 and r["query_used"] == search.queries[0]


def test_zero_hits_relaxes_exactly_once():
    search = FakeSearch([], [DOC])
    r = retrieve_canonical("A v. B", "(2010) 5 SCC 100", search)
    assert r["found"] and r["relaxed"]
    assert search.queries == [
        'site:indiankanoon.org "(2010) 5 SCC 100"',      # attempt 1: the exact citation
        'site:indiankanoon.org "A" "B"',                  # attempt 2: both party names
    ]
    assert r["match_basis"] == "PARTY_NAMES" 


def test_both_zero_is_not_found_with_max_one_retry():
    search = FakeSearch([], [])
    r = retrieve_canonical("A v. B", "(2010) 5 SCC 100", search)
    assert not r["found"] and r["relaxed"] and r["hit_count"] == 0
    assert r["canonical_url"] is None
    assert len(search.queries) == 2


def test_non_indiankanoon_results_count_as_zero():
    search = FakeSearch([{"href": "https://example.com/a"}], [])
    assert not retrieve_canonical("A v. B", "SCC", search)["found"]


def test_no_case_name_skips_relaxation():
    search = FakeSearch([])
    r = retrieve_canonical("", "(2010) 5 SCC 100", search)
    assert not r["found"] and not r["relaxed"] and len(search.queries) == 1


def test_default_search_seam_is_patchable(monkeypatch):
    calls = []
    monkeypatch.setattr(retriever, "_ddg_search", lambda q: calls.append(q) or [DOC])
    assert retrieve_canonical("A v. B", "SCC")["found"]
    assert len(calls) == 1


def test_ddg_failure_raises_search_unavailable(monkeypatch):
    class Boom:
        def text(self, *a, **k):
            raise RuntimeError("rate limited")

    fake = type(sys)("duckduckgo_search")
    fake.DDGS = Boom
    monkeypatch.setitem(sys.modules, "duckduckgo_search", fake)
    with pytest.raises(retriever.SearchUnavailable):
        retriever._ddg_search("q")


def test_ddg_search_returns_results(monkeypatch):
    class Ok:
        def text(self, q, max_results=5):
            return [DOC]

    fake = type(sys)("duckduckgo_search")
    fake.DDGS = Ok
    monkeypatch.setitem(sys.modules, "duckduckgo_search", fake)
    assert retriever._ddg_search("q") == [DOC]


def test_import_does_not_require_duckduckgo(monkeypatch):
    monkeypatch.setitem(sys.modules, "duckduckgo_search", None)  # import would raise
    importlib.reload(retriever)
    with pytest.raises(retriever.SearchUnavailable):
        retriever._ddg_search("q")


@pytest.mark.parametrize("name,parties", [
    ("Maneka Gandhi v. Union of India", ["Maneka Gandhi", "Union of India"]),
    ("Ram  Kumar VS. State of Bihar,", ["Ram Kumar", "State of Bihar"]),
    ("A versus B", ["A", "B"]),
    ("Tata Motors Ltd. v. Union of India", ["Tata Motors Ltd", "Union of India"]),
    ("Solo Name", ["Solo Name"]),
    ("", []),
])
def test_split_parties(name, parties):
    assert split_parties(name) == parties
