import re
import sqlite3

import pytest

from src import db
from src.types import EvalRunReport


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    db.init_db(path)
    return path


def _tables(path):
    conn = db.get_connection(path)
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        conn.close()
    return {r["name"] for r in rows}


def test_init_creates_tables(db_path):
    assert {"precedent_cache", "human_overrides", "eval_metrics"} <= _tables(db_path)


def test_init_is_idempotent(db_path):
    db.init_db(db_path)
    assert {"precedent_cache", "human_overrides", "eval_metrics"} <= _tables(db_path)


def test_cache_key_deterministic_and_normalized():
    k1 = db.make_cache_key("State of Maharashtra v. Ram", "(2010) 5 SCC 100")
    k2 = db.make_cache_key("  state of MAHARASHTRA v Ram ", "2010 5 scc 100")
    assert k1 == k2
    assert re.fullmatch(r"[0-9a-f]{64}", k1)
    assert k1 != db.make_cache_key("State of Maharashtra v. Ram", "AIR 2010 SC 1")
    assert db.make_cache_key("A v. B", None) == db.make_cache_key("A v. B", "")


def test_insert_and_get(db_path):
    key = db.insert_precedent(
        "A v. B", "2010 5 SCC 100",
        canonical_title="A vs B", canonical_url="https://indiankanoon.org/doc/1/",
        holding_summary="holding", db_path=db_path,
    )
    assert key == db.make_cache_key("A v. B", "2010 5 SCC 100")
    row = db.get_precedent(key, db_path)
    assert row["case_name"] == "A v. B"
    assert row["canonical_url"] == "https://indiankanoon.org/doc/1/"
    assert row["is_good_law"] == 1


def test_get_miss_returns_none(db_path):
    assert db.get_precedent("0" * 64, db_path) is None


def test_hit_count_increments(db_path):
    key = db.insert_precedent("A v. B", "SCC", db_path=db_path)
    conn = db.get_connection(db_path)
    assert conn.execute("SELECT hit_count FROM precedent_cache").fetchone()[0] == 1
    conn.close()
    assert db.get_precedent(key, db_path)["hit_count"] == 2
    assert db.get_precedent(key, db_path)["hit_count"] == 3
    db.insert_precedent("A v. B", "SCC", db_path=db_path)  # re-insert bumps too
    assert db.get_precedent(key, db_path)["hit_count"] == 5


def test_human_override_foreign_key(db_path):
    key = db.insert_precedent("A v. B", "SCC", db_path=db_path)
    db.insert_human_override("o1", key, "FABRICATED_PRECEDENT",
                             "VERIFIED_GOOD_LAW", "checked", db_path=db_path)
    with pytest.raises(sqlite3.IntegrityError):
        db.insert_human_override("o2", "missing", "X", "Y", db_path=db_path)


def test_eval_report_roundtrip(db_path):
    report: EvalRunReport = {
        "run_id": "r1", "total_samples": 50, "retrieval_recall_at_1": 0.9,
        "query_relaxation_rate": 0.1, "hallucination_precision": 0.95,
        "hallucination_recall": 0.9, "critical_false_negative_rate": 0.0,
        "faithfulness_score": 0.98, "ratio_misalignment_f1": 0.8,
        "cache_hit_ratio": 0.5, "avg_latency_ms": 1200.0,
    }
    db.insert_eval_report(report, db_path)
    conn = db.get_connection(db_path)
    row = conn.execute("SELECT * FROM eval_metrics WHERE run_id='r1'").fetchone()
    conn.close()
    assert row["total_samples"] == 50
    assert row["avg_latency_ms"] == 1200.0
