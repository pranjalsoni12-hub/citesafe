"""A cached answer must pass the same gates as a fresh search (the Sunbeam 2012 judgment stuck in the caches)."""
import json
import sqlite3

from src import cachecheck, db
from src.graph import Deps, vet_citation
from src.types import RawCitation

REP = "(2011) 332 ITR 167 (Del)"
BAD_TITLE = "Cit vs Sunbeam Auto Ltd. on 30 May, 2012"
GOOD_TITLE = "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 14 September, 2009"
BAD_URL = "https://indiankanoon.org/doc/47641366/"


def sunbeam():
    return RawCitation(id="c1", raw_text=f"CIT v. Sunbeam Auto Ltd., {REP}", case_name="CIT v. Sunbeam Auto Ltd.", reporter=REP,
                       year=2011, court="Delhi High Court", claimed_holding="See CIT v. Sunbeam Auto Ltd.", serial_no=1)


class Llm:
    models = None

    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        return type("R", (), {"text": json.dumps({"holding_supported": True, "confidence": 0.9, "notes": "n"})})()


def poisoned(tmp_path, title=BAD_TITLE, url=BAD_URL, docsource="Delhi High Court"):
    path = tmp_path / "c.db"
    db.init_db(path)
    db.put_alias(REP, "KANOON", case_name="CIT v. Sunbeam Auto Ltd.", kanoon_doc_id=url.rstrip("/").split("/")[-1],
                 source_url=url, title=title, docsource=docsource, db_path=path)
    db.insert_precedent("CIT v. Sunbeam Auto Ltd.", REP, canonical_title=title, canonical_url=url,
                        holding_summary="x " * 3000, db_path=path, docsource=docsource)
    return path


def deps(path, queries):
    def ik(q):
        queries.append(q)
        return []
    return Deps(search_fn=ik, client=Llm(), db_path=path, web_search_fn=lambda q: (queries.append(q), [])[1],
                doc_fn=lambda u: "x " * 3000)


def test_a_cached_judgment_decided_after_the_cited_year_is_rejected_purged_and_bypassed(tmp_path):
    path = poisoned(tmp_path)
    queries = []
    kind, payload, _ = vet_citation(sunbeam(), deps(path, queries), fresh=True)
    assert queries, "the cache must not answer: a fresh search has to run"
    assert not (kind == "verdict" and payload["canonical_url"] == BAD_URL)
    assert db.get_alias(REP, path) is None and db.get_precedent(db.make_cache_key("CIT v. Sunbeam Auto Ltd.", REP), path) is None
    assert cachecheck.REJECTED


def test_a_valid_cached_entry_still_answers_without_any_search(tmp_path):
    path = poisoned(tmp_path, title=GOOD_TITLE, url="https://indiankanoon.org/doc/2009/")
    queries = []
    kind, payload, _ = vet_citation(sunbeam(), deps(path, queries), fresh=True)
    assert queries == [] and kind == "verdict" and payload["canonical_url"].endswith("/2009/")


def test_a_cached_tribunal_order_is_rejected_for_a_high_court_citation(tmp_path):
    path = poisoned(tmp_path, title=GOOD_TITLE, url="https://indiankanoon.org/doc/77/", docsource="Income Tax Appellate Tribunal - Delhi")
    assert db.get_alias(REP, path) is not None
    queries = []
    vet_citation(sunbeam(), deps(path, queries), fresh=True)
    assert db.get_alias(REP, path) is None and queries
    assert db.get_precedent(db.make_cache_key("CIT v. Sunbeam Auto Ltd.", REP), path) is None


def test_startup_sweep_removes_only_the_invalid_rows(tmp_path):
    path = poisoned(tmp_path)
    db.put_alias("(2017) 10 SCC 1", "KANOON", case_name="K.S. Puttaswamy v. Union of India", kanoon_doc_id="1",
                 source_url="https://indiankanoon.org/doc/1/", title="Justice K.S. Puttaswamy vs Union Of India on 24 August, 2017", db_path=path)
    db.put_alias("(2012) 9 SCC 9", "UNVERIFIED", source_url="https://blog.example/x", db_path=path)
    dry = cachecheck.sweep(path, dry_run=True)
    assert len(dry["citation_aliases"]) == 2 and len(dry["precedent_cache"]) == 1
    assert db.get_alias(REP, path) is not None                       # a dry run deletes nothing
    removed = cachecheck.sweep(path)
    assert len(removed["citation_aliases"]) == 2 and any("Sunbeam" in r for r in removed["citation_aliases"])
    assert db.get_alias(REP, path) is None
    assert db.get_alias("(2017) 10 SCC 1", path) is not None
    assert db.get_alias("(2012) 9 SCC 9", path) is None            # leads (UNVERIFIED) are cheap to recompute: always dropped
    assert sum(len(v) for v in cachecheck.sweep(path).values()) == 0   # nothing left to remove


def test_manual_match_and_all_flags(tmp_path):
    path = poisoned(tmp_path, title=GOOD_TITLE, url="https://indiankanoon.org/doc/2009/")        # valid rows
    assert sum(len(v) for v in cachecheck.sweep(path, match="Sunbeam", dry_run=True).values()) == 0
    out = cachecheck.sweep(path, match="Sunbeam", everything=True)
    assert len(out["citation_aliases"]) == 1 and len(out["precedent_cache"]) == 1


def test_the_forum_column_migration_is_idempotent_on_an_old_database(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE citation_aliases (citation_key TEXT PRIMARY KEY, raw_citation TEXT NOT NULL, case_name TEXT,"
                       " kanoon_doc_id TEXT, source_url TEXT, kind TEXT NOT NULL, title TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);")
    conn.close()
    db.init_db(path)
    db.init_db(path)
    db.put_alias(REP, "KANOON", kanoon_doc_id="1", title=GOOD_TITLE, docsource="Delhi High Court", db_path=path)
    assert db.get_alias(REP, path)["docsource"] == "Delhi High Court"


def test_a_stale_unverified_lead_never_blocks_a_real_judgment_the_waterfall_finds(tmp_path):
    """Ssangyong: an old run stored an UNVERIFIED lead; the real Supreme Court judgment must still win."""
    path = tmp_path / "s.db"
    db.init_db(path)
    rep = "(2019) 15 SCC 131"
    db.put_alias(rep, "UNVERIFIED", source_url="https://indiankanoon.org/doc/1/", title="Ssangyong Engineering & Construction Co. Ltd. v. NHAI", db_path=path)
    hits = [{"href": "https://indiankanoon.org/doc/95111828/", "title": "Ssangyong Engineering And Construction Co. Ltd. vs National Highways Authority Of India on 8 May, 2019",
             "body": "x", "docsource": "Supreme Court of India"}]
    c = RawCitation(id="c1", raw_text=f"x, {rep}", case_name="Ssangyong Engineering & Construction Co. Ltd. v. NHAI", reporter=rep, year=2019,
                    court="Supreme Court of India", claimed_holding="See Ssangyong.", serial_no=1)
    kind, payload, _ = vet_citation(c, Deps(search_fn=lambda q: hits, client=Llm(), db_path=path, doc_fn=lambda u: "x " * 3000))
    assert payload["status"] == "VERIFIED_GOOD_LAW" and payload["canonical_url"].endswith("/95111828/")
    assert db.get_alias(rep, path)["kind"] == "KANOON"           # the lead was replaced by the real thing
