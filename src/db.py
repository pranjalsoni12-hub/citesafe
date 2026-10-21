"""SQLite storage layer: precedent cache, proposition cache (src/propcache.py), human overrides, eval metrics."""
import hashlib
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

from src.types import EvalRunReport

# Portable SQL: every query below is plain parameterized SQL (no SQLite-only functions: dates are computed in Python, never with
# julianday or datetime; no implicit row ids; ON CONFLICT ... DO UPDATE upserts, which SQLite and PostgreSQL both accept) and goes through `execute`,
# the one place that speaks the driver's placeholder style. Moving to PostgreSQL (psycopg: 'pyformat') changes PARAMSTYLE and
# get_connection, nothing else. The DDL (SCHEMA), the PRAGMAs and executescript are per-backend by nature and live only in
# get_connection / init_db.
PARAMSTYLE = sqlite3.paramstyle
STAMP = "%Y-%m-%d %H:%M:%S"  # the text SQLite's CURRENT_TIMESTAMP writes (UTC), so old and new rows compare


def sql(query: str) -> str:
    """The query in the driver's placeholder style ('?' for sqlite3, '%s' for format / pyformat drivers such as psycopg)."""
    return query.replace("?", "%s") if PARAMSTYLE in ("format", "pyformat") else query


def execute(conn, query: str, params: Sequence[Any] = ()):
    return conn.execute(sql(query), tuple(params))


def utc_stamp(*, days_ago: float = 0, micro: bool = False) -> str:
    """A UTC timestamp parameter (optionally `days_ago` in the past), in the CURRENT_TIMESTAMP text form."""
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime(STAMP + (".%f" if micro else ""))


def age_days(value: Any) -> float:
    """Days since a stored timestamp: TEXT from SQLite, a datetime from PostgreSQL. Unknown = very old."""
    if value is None:
        return float("inf")
    if isinstance(value, datetime):
        t = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    else:
        try:
            t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return float("inf")
        t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 86400.0

def _default_db_path() -> Path:
    """/data/citesafe.db on a mounted persistent volume (Railway), else ./citesafe.db."""
    if Path("/data").is_dir() and os.access("/data", os.W_OK):
        return Path("/data/citesafe.db")
    return Path("citesafe.db")


DEFAULT_DB_PATH = None  # resolved per call: see _resolve_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS precedent_cache (
    cache_key TEXT PRIMARY KEY,
    case_name TEXT NOT NULL,
    reporter TEXT,
    canonical_title TEXT,
    canonical_url TEXT,
    holding_summary TEXT,
    is_good_law BOOLEAN DEFAULT TRUE,
    hit_count INTEGER DEFAULT 1,
    last_verified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS human_overrides (
    id TEXT PRIMARY KEY,
    cache_key TEXT NOT NULL,
    original_status TEXT NOT NULL,
    overridden_status TEXT NOT NULL,
    advocate_notes TEXT,
    order_doc_url TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(cache_key) REFERENCES precedent_cache(cache_key)
);

CREATE TABLE IF NOT EXISTS eval_metrics (
    run_id TEXT PRIMARY KEY,
    total_samples INTEGER NOT NULL,
    retrieval_recall_at_1 REAL NOT NULL,
    query_relaxation_rate REAL NOT NULL,
    hallucination_precision REAL NOT NULL,
    hallucination_recall REAL NOT NULL,
    critical_false_negative_rate REAL NOT NULL,
    faithfulness_score REAL NOT NULL,
    ratio_misalignment_f1 REAL NOT NULL,
    cache_hit_ratio REAL NOT NULL,
    avg_latency_ms REAL NOT NULL,
    executed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY,
    name TEXT,
    units_total INTEGER NOT NULL DEFAULT 1,
    units_used INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    user_email TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP,
    citations_total INTEGER NOT NULL DEFAULT 0,
    units_charged INTEGER NOT NULL DEFAULT 0,
    score INTEGER,
    good_count INTEGER NOT NULL DEFAULT 0,
    misquoted_count INTEGER NOT NULL DEFAULT 0,
    fabricated_count INTEGER NOT NULL DEFAULT 0,
    unresolved_count INTEGER NOT NULL DEFAULT 0,
    domain TEXT,
    rechecks INTEGER NOT NULL DEFAULT 0,
    brief_enc TEXT,
    title_enc TEXT,
    results_enc TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_user_created ON runs(user_email, created_at);

CREATE TABLE IF NOT EXISTS citation_aliases (
    citation_key TEXT PRIMARY KEY,
    raw_citation TEXT NOT NULL,
    case_name TEXT,
    kanoon_doc_id TEXT,
    source_url TEXT,
    kind TEXT NOT NULL,
    title TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS proposition_cache (
    cache_key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    citation_key TEXT NOT NULL,
    kanoon_doc_id TEXT,
    canonical_title TEXT,
    docsource TEXT,
    proposition_hash TEXT NOT NULL,
    model_id TEXT NOT NULL,
    registry_version TEXT,
    verdict_enc TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_propcache_citation ON proposition_cache(citation_key);
CREATE INDEX IF NOT EXISTS idx_propcache_doc ON proposition_cache(kanoon_doc_id);

CREATE TABLE IF NOT EXISTS inquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def _resolve_path(db_path=None) -> Path:
    return Path(db_path or os.environ.get("CITESAFE_DB_PATH") or DEFAULT_DB_PATH or _default_db_path())


def get_connection(db_path=None) -> sqlite3.Connection:
    path = _resolve_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")  # readers don't block the single writer
    except sqlite3.DatabaseError:
        pass
    return conn


_initialised = set()


def ensure_db(db_path=None) -> None:
    """init_db once per database file per process (cheap to call on every request)."""
    key = str(_resolve_path(db_path))
    if key not in _initialised:
        init_db(db_path)
        _initialised.add(key)


def init_db(db_path=None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.executescript(SCHEMA)
        for table in ("citation_aliases", "precedent_cache"):  # older databases: add the forum column (idempotent)
            try:
                with conn:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN docsource TEXT")
            except sqlite3.OperationalError:
                pass
    finally:
        conn.close()


def normalize_text(text: Optional[str]) -> str:
    """Lowercase, drop punctuation, collapse whitespace."""
    if not text:
        return ""
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def make_cache_key(case_name: str, reporter: Optional[str]) -> str:
    """SHA256(case_name_normalized + reporter_normalized), per ARCHITECTURE.md."""
    payload = normalize_text(case_name) + normalize_text(reporter)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def insert_precedent(
    case_name: str,
    reporter: Optional[str],
    canonical_title: Optional[str] = None,
    canonical_url: Optional[str] = None,
    holding_summary: Optional[str] = None,
    is_good_law: bool = True,
    db_path=None,
    docsource: Optional[str] = None,
) -> str:
    """Insert a precedent, or refresh it and bump hit_count if it exists."""
    key = make_cache_key(case_name, reporter)
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn,
                """
                INSERT INTO precedent_cache
                    (cache_key, case_name, reporter, canonical_title, canonical_url,
                     holding_summary, is_good_law, docsource)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    canonical_title = excluded.canonical_title,
                    canonical_url = excluded.canonical_url,
                    holding_summary = excluded.holding_summary,
                    is_good_law = excluded.is_good_law,
                    docsource = excluded.docsource,
                    hit_count = precedent_cache.hit_count + 1,
                    last_verified_at = CURRENT_TIMESTAMP
                """,
                (key, case_name, reporter, canonical_title, canonical_url,
                 holding_summary, bool(is_good_law), docsource),
            )
    finally:
        conn.close()
    return key


def get_precedent(cache_key: str, db_path=None) -> Optional[dict]:
    """Return the cached row (as dict) and increment its hit_count; None on miss."""
    conn = get_connection(db_path)
    try:
        with conn:
            cur = execute(conn,
                """
                UPDATE precedent_cache
                SET hit_count = hit_count + 1, last_verified_at = CURRENT_TIMESTAMP
                WHERE cache_key = ?
                """,
                (cache_key,),
            )
            if cur.rowcount == 0:
                return None
            row = execute(conn,
                "SELECT * FROM precedent_cache WHERE cache_key = ?", (cache_key,)
            ).fetchone()
        return dict(row)
    finally:
        conn.close()


def insert_human_override(
    override_id: str,
    cache_key: str,
    original_status: str,
    overridden_status: str,
    advocate_notes: Optional[str] = None,
    order_doc_url: Optional[str] = None,
    db_path=None,
) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn,
                """
                INSERT INTO human_overrides
                    (id, cache_key, original_status, overridden_status,
                     advocate_notes, order_doc_url)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (override_id, cache_key, original_status, overridden_status,
                 advocate_notes, order_doc_url),
            )
    finally:
        conn.close()


def insert_eval_report(report: EvalRunReport, db_path=None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn,
                """
                INSERT INTO eval_metrics
                    (run_id, total_samples, retrieval_recall_at_1, query_relaxation_rate,
                     hallucination_precision, hallucination_recall,
                     critical_false_negative_rate, faithfulness_score,
                     ratio_misalignment_f1, cache_hit_ratio, avg_latency_ms, executed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (report["run_id"], report["total_samples"],
                 report["retrieval_recall_at_1"], report["query_relaxation_rate"],
                 report["hallucination_precision"], report["hallucination_recall"],
                 report["critical_false_negative_rate"], report["faithfulness_score"],
                 report["ratio_misalignment_f1"], report["cache_hit_ratio"],
                 report["avg_latency_ms"], utc_stamp(micro=True)),   # microseconds: newest first with no implicit row id
            )
    finally:
        conn.close()


def list_eval_reports(db_path=None) -> list:
    """All stored eval runs, newest first (each a dict incl. executed_at)."""
    conn = get_connection(db_path)
    try:
        rows = execute(conn,
            "SELECT * FROM eval_metrics ORDER BY executed_at DESC, run_id DESC"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def insert_inquiry(name: str, email: str, message: str, db_path=None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn, "INSERT INTO inquiries (name, email, message) VALUES (?, ?, ?)",
                         (name, email, message))
    finally:
        conn.close()


def list_inquiries(db_path=None) -> list:
    """Contact-form inquiries, newest first."""
    conn = get_connection(db_path)
    try:
        rows = execute(conn, "SELECT * FROM inquiries ORDER BY id DESC").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


# ---------- citation aliases: where a citation was already resolved (public data, shared by all users) ----------

ALIAS_TTL_DAYS = {"KANOON": None, "AUTHENTIC": 30, "UNVERIFIED": 1}  # None = never expires


def alias_key(raw_citation: str) -> str:
    return hashlib.sha256(normalize_text(raw_citation).encode()).hexdigest()


def put_alias(raw_citation: str, kind: str, *, case_name: Optional[str] = None, kanoon_doc_id: Optional[str] = None,
              source_url: Optional[str] = None, title: Optional[str] = None, docsource: Optional[str] = None,
              db_path=None) -> None:
    """Remember a resolved citation. Only found results are stored: never Fabricated, never a failed lookup."""
    if kind not in ALIAS_TTL_DAYS or not normalize_text(raw_citation):
        return
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn,
                "INSERT INTO citation_aliases (citation_key, raw_citation, case_name, kanoon_doc_id, source_url, kind, title, docsource) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(citation_key) DO UPDATE SET case_name = excluded.case_name, "
                "kanoon_doc_id = excluded.kanoon_doc_id, source_url = excluded.source_url, kind = excluded.kind, "
                "title = excluded.title, docsource = excluded.docsource, created_at = CURRENT_TIMESTAMP",
                (alias_key(raw_citation), raw_citation, case_name, kanoon_doc_id, source_url, kind, title, docsource))
    finally:
        conn.close()


def get_alias(raw_citation: str, db_path=None) -> Optional[dict]:
    """The stored resolution for this citation, or None (also when it has expired)."""
    if not normalize_text(raw_citation):
        return None
    conn = get_connection(db_path)
    try:
        row = execute(conn, "SELECT * FROM citation_aliases WHERE citation_key = ?", (alias_key(raw_citation),)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    out = {**dict(row), "age_days": age_days(row["created_at"])}
    ttl = ALIAS_TTL_DAYS.get(out["kind"])
    if ttl is not None and out["age_days"] > ttl:
        return None
    return out


def delete_alias(raw_citation: str, db_path=None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn, "DELETE FROM citation_aliases WHERE citation_key = ?", (alias_key(raw_citation),))
    finally:
        conn.close()


def delete_precedent(cache_key: str, db_path=None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            execute(conn, "DELETE FROM precedent_cache WHERE cache_key = ?", (cache_key,))
    finally:
        conn.close()
