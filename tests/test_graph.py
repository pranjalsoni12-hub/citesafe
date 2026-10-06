import json

import pytest

from src import db, graph
from src.graph import audit_brief, compute_audit_score
from tests._fakes import accusing

TEXT = ("In State of Maharashtra v. Ram Kumar, (2010) 5 SCC 100, "
        "the Supreme Court held that bail is a right.")
GOOD = {"href": "https://indiankanoon.org/doc/111/",
        "title": "State Of Maharashtra vs Ram Kumar on 5 May, 2010 - Indian Kanoon",
        "body": "Bail is a right, held the court."}
UNRELATED = {"href": "https://indiankanoon.org/doc/999/",
             "title": "Commissioner Of Income Tax vs Bharat Steel - Indian Kanoon", "body": "tax"}


class Search:
    def __init__(self, *responses, default=None):
        self.responses, self.queries, self.default = list(responses), [], default or []

    def __call__(self, q):
        self.queries.append(q)
        return self.responses.pop(0) if self.responses else self.default


class Client:
    def __init__(self, supported=True, conf=0.9):
        self.j = {"holding_supported": supported, "confidence": conf, "notes": "n"}
        self.calls = 0
        self.models = self

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps(self.j if self.j["holding_supported"] else accusing(kw["contents"], self.j))})()


@pytest.fixture
def dbp(tmp_path):
    return tmp_path / "t.db"


def run(text=TEXT, search=None, client=None, dbp=None):
    return audit_brief(text, search_fn=search or Search([GOOD]), client=client or Client(), db_path=dbp)


def test_verified_happy_path(dbp):
    s = run(dbp=dbp)
    assert set(s) >= {"document_text", "extracted", "verified", "unresolved",
                      "retry_counts", "audit_score"}
    (v,) = s["verified"]
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["source"] == "LIVE_SCRAPE"
    assert v["canonical_url"] == "https://indiankanoon.org/doc/111/"
    assert s["audit_score"] == 100.0 and s["unresolved"] == []


def test_fabricated_red_and_not_cached(dbp):
    s = run(search=Search(), dbp=dbp)
    (v,) = s["verified"]
    assert v["status"] == "FABRICATED_PRECEDENT"
    assert s["audit_score"] == 0.0
    assert s["retry_counts"]  # strict + one relaxed retry happened
    conn = db.get_connection(dbp)
    assert conn.execute("SELECT COUNT(*) FROM precedent_cache").fetchone()[0] == 0
    conn.close()


def test_unreported_district_court_docket_without_hits_is_not_called_fabricated(dbp):
    text = "The Saket District Court in Rao vs Gupta (CS 45/2019) held that rent is due."
    payload = [{"raw_text": "Rao vs Gupta (CS 45/2019)", "case_name": "Rao v. Gupta",
                "reporter": "CS 45/2019", "year": 2019, "court": "District Court, Saket",
                "claimed_holding": "rent is due"}]

    class ExtractClient(Client):
        def generate_content(self, **kw):
            return type("R", (), {"text": json.dumps(payload)})()

    s = run(text=text, search=Search(), client=ExtractClient(), dbp=dbp)
    # IndianKanoon does not index district-court dockets under a reporter, so absence proves nothing: no verdict
    assert s["verified"] == [] and s["unresolved"] == ["c1"]


def test_unrelated_first_hit_is_skipped(dbp):
    search = Search([UNRELATED, GOOD])
    s = run(search=search, dbp=dbp)
    assert s["verified"][0]["canonical_url"] == "https://indiankanoon.org/doc/111/"
    assert len(search.queries) == 1


def test_only_unrelated_hits_is_fabricated(dbp):
    s = run(search=Search([UNRELATED], [UNRELATED]), dbp=dbp)
    assert s["verified"][0]["status"] == "FABRICATED_PRECEDENT"


def test_relaxed_retry_recorded(dbp):
    s = run(search=Search([], [GOOD]), dbp=dbp)
    assert s["retry_counts"] == {"c1": 1}
    assert s["verified"][0]["status"] == "VERIFIED_GOOD_LAW"


def test_second_run_served_from_cache(dbp):
    run(dbp=dbp)
    search, client = Search(), Client()
    s = run(search=search, client=client, dbp=dbp)
    assert search.queries == []
    (v,) = s["verified"]
    assert v["source"] == "CACHE" and v["status"] == "VERIFIED_GOOD_LAW"
    assert client.calls == 1  # proposition still checked against cached text


def test_mismatch_scored_and_order_preserved(dbp):
    text = ("Sharma Traders v. Delhi Municipality, (2001) 1 SCC 1 held that municipal licences are never required. "
            "State of Maharashtra v. Ram Kumar, (2010) 5 SCC 100 held that bail is always refused.")
    sharma = {"href": "https://indiankanoon.org/doc/5/",
              "title": "Sharma Traders vs Delhi Municipality", "body": "The court held municipal licences are required for trade."}

    ram = {**GOOD, "body": "Bail is never refused as a right, held the court."}

    def search(q):
        return [sharma] if "Sharma" in q else [ram]

    s = run(text=text, search=search, client=Client(supported=False), dbp=dbp)
    assert [v["citation_id"] for v in s["verified"]] == ["c1", "c2"]
    assert all(v["status"] == "MISQUOTED_JUDGMENT" for v in s["verified"])
    assert s["audit_score"] == 25.0


def test_no_citations(dbp):
    class NoCitations(Client):
        def generate_content(self, **kw):
            return type("R", (), {"text": "[]"})()

    s = run(text="Nothing to see here.", client=NoCitations(), dbp=dbp)
    assert s["extracted"] == [] and s["audit_score"] == 100.0


def test_extraction_fallback_outage_raises_api_unavailable(dbp):
    from src.resilience import APIUnavailable

    class Down:
        def __init__(self):
            self.models = self

        def generate_content(self, **kw):
            raise TimeoutError("deadline")

    with pytest.raises(APIUnavailable):
        run(text="Nothing to see here.", client=Down(), dbp=dbp)


@pytest.mark.parametrize("statuses,score", [
    ([], 100.0),
    (["VERIFIED_GOOD_LAW"], 100.0),
    (["FABRICATED_PRECEDENT"], 0.0),
    (["VERIFIED_GOOD_LAW", "FABRICATED_PRECEDENT"], 50.0),
    (["VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT"], 62.5),
    (["MISQUOTED_JUDGMENT"], 25.0),
])
def test_compute_audit_score(statuses, score):
    assert compute_audit_score([{"status": s} for s in statuses]) == score


def test_search_outage_leaves_citation_unresolved_not_fabricated(dbp):
    from src.retriever import SearchUnavailable

    def down(q):
        raise SearchUnavailable("RatelimitException")

    s = run(search=down, dbp=dbp)
    assert s["verified"] == [] and s["unresolved"] == ["c1"]
    assert s["audit_score"] == 100.0  # score covers checked citations only


def test_gemini_failure_leaves_citation_unresolved_with_no_verdict(dbp):
    class Down:
        def __init__(self):
            self.models = self

        def generate_content(self, **kw):
            raise RuntimeError("quota")

    s = run(client=Down(), dbp=dbp)
    assert s["verified"] == [] and s["unresolved"] == ["c1"]
    conn = db.get_connection(dbp)  # nothing cached for an unchecked citation
    assert conn.execute("SELECT COUNT(*) FROM precedent_cache").fetchone()[0] == 0
    conn.close()


def test_doc_fetch_failure_with_api_configured_is_unresolved_not_a_snippet_verdict(dbp):
    from src.resilience import APIUnavailable

    def down(url):
        raise APIUnavailable("IndianKanoon", "HTTP 500", 500)

    client = Client()
    s = audit_brief(TEXT, search_fn=Search([GOOD]), client=client, db_path=dbp, doc_fn=down)
    assert s["verified"] == [] and s["unresolved"] == ["c1"] and client.calls == 0


def test_retry_unresolved_resolves_only_the_failed_citations_and_keeps_order(dbp):
    from src.graph import retry_unresolved
    text = ("Sharma Traders v. Delhi Municipality, (2001) 1 SCC 1 held that municipal licences are never required. "
            "State of Maharashtra v. Ram Kumar, (2010) 5 SCC 100 held that bail is always refused.")
    sharma = {"href": "https://indiankanoon.org/doc/5/",
              "title": "Sharma Traders vs Delhi Municipality", "body": "The court held municipal licences are required for trade."}
    outage = {"on": True}

    def search(q):
        if "Sharma" in q:
            if outage["on"]:
                from src.retriever import SearchUnavailable
                raise SearchUnavailable("down")
            return [sharma]
        return [GOOD]

    s = audit_brief(text, search_fn=search, client=Client(), db_path=dbp)
    assert [v["citation_id"] for v in s["verified"]] == ["c2"] and s["unresolved"] == ["c1"]
    outage["on"] = False
    s2 = retry_unresolved(s, search_fn=search, client=Client(), db_path=dbp)
    assert [v["citation_id"] for v in s2["verified"]] == ["c1", "c2"]
    assert s2["unresolved"] == [] and s2["audit_score"] == 100.0
    assert s2["extracted"] == s["extracted"]
    assert retry_unresolved(s2, search_fn=search, client=Client(), db_path=dbp) is s2  # nothing to do


def test_previously_cached_bad_law_flag_is_ignored(dbp):
    db.init_db(dbp)
    db.insert_precedent("State of Maharashtra v. Ram Kumar", "(2010) 5 SCC 100", canonical_title="State Of Maharashtra vs Ram Kumar",
                        canonical_url="https://indiankanoon.org/doc/1/", holding_summary="Bail is a right.",
                        is_good_law=False, db_path=dbp)
    s = run(search=Search(), dbp=dbp)
    assert s["verified"][0]["status"] == "VERIFIED_GOOD_LAW" and s["verified"][0]["source"] == "CACHE"


def test_overruled_judgment_text_is_verified_by_design(dbp):
    """Later history is ignored: a real judgment whose text supports the claim is Verified."""
    s = run(dbp=dbp)
    assert s["verified"][0]["status"] == "VERIFIED_GOOD_LAW"


# ---------- snippet-poisoned cache is healed ----------

FULL = "Bail is a right. " + "The full reasoning of the court follows. " * 80  # > 2,000 chars


def _cached(dbp, text):
    db.init_db(dbp)
    db.insert_precedent("State of Maharashtra v. Ram Kumar", "(2010) 5 SCC 100",
                        canonical_title="State Of Maharashtra vs Ram Kumar",
                        canonical_url="https://indiankanoon.org/doc/1/", holding_summary=text, db_path=dbp)


def test_snippet_only_cache_row_is_refetched_when_a_fetcher_exists(dbp):
    _cached(dbp, "short search snippet")
    search = Search([GOOD])
    s = audit_brief(TEXT, search_fn=search, client=Client(), db_path=dbp, doc_fn=lambda url: FULL)
    assert s["verified"][0]["source"] == "LIVE_SCRAPE" and search.queries  # went back to IndianKanoon
    assert db.get_precedent(db.make_cache_key("State of Maharashtra v. Ram Kumar", "(2010) 5 SCC 100"), dbp)[
        "holding_summary"] == FULL  # healed


def test_full_text_cache_row_is_still_a_hit(dbp):
    _cached(dbp, FULL)
    search = Search()
    s = audit_brief(TEXT, search_fn=search, client=Client(), db_path=dbp, doc_fn=lambda url: "unused")
    assert s["verified"][0]["source"] == "CACHE" and search.queries == []


def test_short_cache_row_is_kept_when_nothing_can_fetch(dbp):
    _cached(dbp, "short search snippet")
    s = audit_brief(TEXT, search_fn=Search(), client=Client(), db_path=dbp)  # no doc_fn, no token
    assert s["verified"][0]["source"] == "CACHE"


def test_huge_judgments_are_not_cached_whole(dbp):
    huge = "x" * (graph.MAX_CACHED_TEXT + 1)
    audit_brief(TEXT, search_fn=Search([GOOD]), client=Client(), db_path=dbp, doc_fn=lambda url: huge)
    row = db.get_precedent(db.make_cache_key("State of Maharashtra v. Ram Kumar", "(2010) 5 SCC 100"), dbp)
    assert row is not None and row["holding_summary"] is None
