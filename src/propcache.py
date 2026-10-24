"""Persistent proposition cache: one judgment cited for one proposition is judged once per 30 days, across users and restarts.

Why: every repeat of a popular authority (Saw Pipes on public policy, Maneka Gandhi on Article 21) spent a Groq verdict call and a
later-treatment audit (up to 5 IndianKanoon fetches and 3 model calls) again. `src/vetcache.py` stays the per-process layer in front.

Rules (CLAUDE.md, zero hallucination and client confidentiality):
* Exact wording only: the key is the claim with the case name removed and case, punctuation and spacing normalised (`db.normalize_text`).
  No similarity threshold: 'is' vs 'is not' must never share a verdict.
* No client wording at rest in plaintext: the proposition is a SHA-256 hash and the stored verdict is encrypted (`crypto.encrypt_json`).
* Per-brief fields (citation id, discrepancy notice, resolved variant, source list) are never stored; the pipeline rebuilds them per brief.
* Every hit passes the same gates as the alias and precedent caches (`cachecheck.entry_ok`): a different party on the same citation misses.
* Verdicts: Verified / Ratio Unconfirmed / Misquoted only, never with a mismatched citation string. Audits: only a completed block, keyed
  by the Static Legislative Registry's version, so a registry change redoes every audit registry-first.
* Portable SQL through `db.execute` (TTL cutoff computed in Python, no SQLite-only functions): SQLite today, PostgreSQL later.
* A cache fault is only ever a miss. Disable with CITESAFE_PROPOSITION_CACHE=0.
"""
import functools
import hashlib
import json
import os
import re
from typing import Any, Dict, Optional

from src import db

TTL_DAYS = 30
_CACHEABLE = {"VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED", "MISQUOTED_JUDGMENT"}
_PER_BRIEF = ("citation_id", "discrepancy", "resolved_citation", "sources")


def enabled() -> bool:
    return os.environ.get("CITESAFE_PROPOSITION_CACHE", "1").strip() != "0"


def model_id(client) -> str:
    from src.llm import model_name, provider_name
    return f"{provider_name(client)}:{model_name(client=client)}"


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def proposition_hash(claim: Optional[str], case_name: Optional[str] = None) -> str:
    """The claim as the card shows it (the trailing case name removed), normalised: what counts as 'the same proposition'."""
    text = claim or ""
    if case_name:
        text = re.sub(r"[\s,;:.\-]*" + re.escape(case_name) + r"[\s,;:.\-]*$", "", text)
    return _sha("proposition", db.normalize_text(text))


def citation_key(c) -> str:
    if c.get("reporter"):
        return "cite:" + db.alias_key(c["reporter"])
    if c.get("docket"):
        return "docket:" + db.alias_key(f"{c.get('case_name') or ''} {c['docket']}")
    return "name:" + db.alias_key(c.get("case_name") or "")


@functools.lru_cache(maxsize=1)
def _registry_hash() -> str:
    from src.statutory_registry import REGISTRY
    return _sha(json.dumps([e.model_dump(mode="json") for e in REGISTRY], sort_keys=True, default=str))[:16]


def registry_version() -> str:
    return _registry_hash()


def _doc_id(url: Optional[str]) -> Optional[str]:
    m = re.search(r"/doc/(\d+)", url or "")
    return m.group(1) if m else None


def _read(key: str, db_path) -> Optional[Dict[str, Any]]:
    db.ensure_db(db_path)
    conn = db.get_connection(db_path)
    try:
        row = db.execute(conn, "SELECT * FROM proposition_cache WHERE cache_key = ? AND updated_at >= ?",
                         (key, db.utc_stamp(days_ago=TTL_DAYS))).fetchone()
        if row is None:
            return None
        with conn:
            db.execute(conn, "UPDATE proposition_cache SET hit_count = hit_count + 1 WHERE cache_key = ?", (key,))
        return dict(row)
    finally:
        conn.close()


def _write(key: str, kind: str, cite_key: str, value: Dict[str, Any], *, doc_id: Optional[str], title: Optional[str],
           docsource: Optional[str], prop: str, model: str, registry: Optional[str], db_path) -> None:
    from src import crypto
    blob = crypto.encrypt_json(value, aad=key)
    db.ensure_db(db_path)
    conn = db.get_connection(db_path)
    try:
        with conn:
            db.execute(conn,
                """INSERT INTO proposition_cache (cache_key, kind, citation_key, kanoon_doc_id, canonical_title, docsource, proposition_hash,
                                                  model_id, registry_version, verdict_enc, hit_count, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                   ON CONFLICT(cache_key) DO UPDATE SET kanoon_doc_id = excluded.kanoon_doc_id, canonical_title = excluded.canonical_title,
                       docsource = excluded.docsource, verdict_enc = excluded.verdict_enc, hit_count = 0, updated_at = excluded.updated_at""",
                (key, kind, cite_key, doc_id, title, docsource, prop, model, registry, blob, db.utc_stamp()))
    finally:
        conn.close()


# ---------- verdicts ----------

def _verdict_key(c, model: str, tested: bool) -> str:
    return _sha("verdict", citation_key(c), proposition_hash(c.get("claimed_holding"), c.get("case_name")), model, str(bool(tested)))


def get_verdict(c, model: str, db_path=None, *, tested: bool = True) -> Optional[Dict[str, Any]]:
    """The stored verdict for this citation + proposition (younger than TTL_DAYS, passing the cache gates), or None."""
    if not enabled():
        return None
    try:
        from src import cachecheck, crypto
        key = _verdict_key(c, model, tested)
        row = _read(key, db_path)
        if row is None:
            return None
        if not cachecheck.entry_ok(c.get("case_name"), c.get("reporter"), row["canonical_title"], row["docsource"], c.get("court")):
            cachecheck.note_rejection(f"proposition cache: {row['canonical_title']!r} fails the gates for {c.get('reporter')}")
            return None
        value = crypto.decrypt_json(row["verdict_enc"], aad=key)
        return value if isinstance(value, dict) and value.get("status") in _CACHEABLE else None
    except Exception:
        return None


def put_verdict(c, result: Dict[str, Any], model: str, db_path=None, *, tested: bool = True) -> bool:
    """Store a model verdict the pipeline just produced. True when stored."""
    if not enabled() or result.get("status") not in _CACHEABLE or result.get("citation_confirmed") is False or not result.get("canonical_url"):
        return False
    try:
        value = {k: v for k, v in result.items() if k not in _PER_BRIEF}
        _write(_verdict_key(c, model, tested), "verdict", citation_key(c), value, doc_id=_doc_id(result.get("canonical_url")),
               title=result.get("canonical_title"), docsource=result.get("court"),
               prop=proposition_hash(c.get("claimed_holding"), c.get("case_name")), model=model, registry=None, db_path=db_path)
        return True
    except Exception:
        return False


def delete_citation(c, db_path=None) -> None:
    """The gate refused this citation's judgment: forget every verdict stored under it."""
    try:
        conn = db.get_connection(db_path)
        try:
            with conn:
                db.execute(conn, "DELETE FROM proposition_cache WHERE citation_key = ?", (citation_key(c),))
        finally:
            conn.close()
    except Exception:
        pass


# ---------- later treatment (authority audit blocks) ----------

def _audit_key(v: Dict[str, Any], model: str) -> Optional[str]:
    did = _doc_id(v.get("url"))
    if not did:
        return None
    return _sha("audit", "doc:" + did, proposition_hash(v.get("claim")), v.get("verdict") or "", model, registry_version())


def get_audit(v: Dict[str, Any], model: str, db_path=None) -> Optional[Dict[str, Any]]:
    if not enabled():
        return None
    try:
        from src import crypto
        key = _audit_key(v, model)
        row = _read(key, db_path) if key else None
        if row is None:
            return None
        value = crypto.decrypt_json(row["verdict_enc"], aad=key)
        return value if isinstance(value, dict) and value else None
    except Exception:
        return None


def put_audit(v: Dict[str, Any], block: Optional[Dict[str, Any]], model: str, db_path=None) -> bool:
    """Store a completed later-treatment block (never an unavailable or skipped check: those must be retried)."""
    key = _audit_key(v, model)
    if not enabled() or not block or not key:
        return False
    try:
        did = _doc_id(v.get("url"))
        _write(key, "audit", "doc:" + did, block, doc_id=did, title=v.get("title"), docsource=v.get("court"),
               prop=proposition_hash(v.get("claim")), model=model, registry=registry_version(), db_path=db_path)
        return True
    except Exception:
        return False
