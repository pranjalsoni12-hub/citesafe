"""Users, draft-unit quota and encrypted run history (SQLite). All functions are synchronous and open a
short-lived connection each; async code calls them through asyncio.to_thread."""
import math
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src import crypto, db

UNIT_CITATIONS = 10  # one draft covers up to 10 UNIQUE citations (a case cited many times in a brief is one citation)
MAX_CITATIONS = 300  # abuse guard per run for ordinary accounts (not a quota); admins have no cap
MAX_RECHECKS = 10  # human re-verifications per run


def units_for(citation_count: int) -> int:
    """Drafts a brief costs: ceil(unique citations / 10). No citations, no charge."""
    return math.ceil(max(0, citation_count) / UNIT_CITATIONS)


def trial_units() -> int:
    try:
        return max(0, int(os.environ.get("CITESAFE_TRIAL_UNITS", "1")))
    except ValueError:
        return 1


def _aad(user_email: str, run_id: str) -> str:
    return f"{user_email}|{run_id}"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---------- users ----------

def get_or_create_user(email: str, name: Optional[str] = None, db_path=None) -> Dict[str, Any]:
    email = email.strip().lower()
    conn = db.get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO users (email, name, units_total) VALUES (?, ?, ?) ON CONFLICT(email) DO NOTHING",
                (email, name, trial_units()))
            conn.execute("UPDATE users SET last_login_at = CURRENT_TIMESTAMP, name = COALESCE(?, name) WHERE email = ?",
                         (name, email))
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    finally:
        conn.close()
    return dict(row)


def units_available(email: str, db_path=None) -> int:
    conn = db.get_connection(db_path)
    try:
        row = conn.execute("SELECT units_total - units_used AS left FROM users WHERE email = ?",
                           (email.strip().lower(),)).fetchone()
    finally:
        conn.close()
    return max(0, row["left"]) if row else 0


def reserve_units(email: str, units: int, db_path=None) -> bool:
    """Atomically take `units`; False (and nothing changes) if the user cannot afford them."""
    if units <= 0:
        return True
    conn = db.get_connection(db_path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE users SET units_used = units_used + ? WHERE email = ? AND units_total - units_used >= ?",
                (units, email.strip().lower(), units))
            return cur.rowcount == 1
    finally:
        conn.close()


def refund_units(email: str, units: int, db_path=None) -> None:
    if units <= 0:
        return
    conn = db.get_connection(db_path)
    try:
        with conn:
            conn.execute("UPDATE users SET units_used = MAX(0, units_used - ?) WHERE email = ?",
                         (units, email.strip().lower()))
    finally:
        conn.close()


# ---------- runs ----------

def create_run(user_email: str, brief: str, title: str, citations_total: int, units_charged: int,
               domain: Optional[str] = None, db_path=None, extra: Optional[dict] = None) -> str:
    user_email = user_email.strip().lower()
    run_id = uuid.uuid4().hex
    state = {"verdicts": [], "unresolved": [], "summary": None, **(extra or {})}
    conn = db.get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO runs (run_id, user_email, status, citations_total, units_charged, domain, "
                "brief_enc, title_enc, results_enc) VALUES (?, ?, 'running', ?, ?, ?, ?, ?, ?)",
                (run_id, user_email, citations_total, units_charged, domain,
                 crypto.encrypt(brief, _aad(user_email, run_id)), crypto.encrypt(title, _aad(user_email, run_id)),
                 crypto.encrypt_json(state, _aad(user_email, run_id))))
    finally:
        conn.close()
    return run_id


def save_state(run_id: str, user_email: str, state: dict, *, status: Optional[str] = None,
               score: Optional[int] = None, counts: Optional[dict] = None, db_path=None) -> None:
    """Persist the (encrypted) results so far; optionally finalize status, score and counts."""
    user_email = user_email.strip().lower()
    conn = db.get_connection(db_path)
    try:
        with conn:
            conn.execute("UPDATE runs SET results_enc = ?, unresolved_count = ? WHERE run_id = ? AND user_email = ?",
                         (crypto.encrypt_json(state, _aad(user_email, run_id)), len(state.get("unresolved", [])),
                          run_id, user_email))
            if status:
                done = _now() if status != "running" else None
                conn.execute("UPDATE runs SET status = ?, completed_at = COALESCE(?, completed_at) WHERE run_id = ?",
                             (status, done, run_id))
            if counts is not None and (score is not None or counts.get("pending")):   # a withheld score (typo pending) still stores the counts
                conn.execute("UPDATE runs SET score = ?, good_count = ?, misquoted_count = ?, fabricated_count = ? "
                             "WHERE run_id = ?",
                             (score, counts["good"], counts["misquoted"], counts["fabricated"], run_id))
    finally:
        conn.close()


def upgrade_legacy(state: Optional[dict]) -> Optional[dict]:
    """Runs saved before Authentic Record was retired: those verdicts are Semi-Verified Records now."""
    if not state:
        return state
    from src.taxonomy import attach
    state.setdefault("hygiene", [])   # saved before the hygiene pass existed
    moved = 0
    for key in ("verdicts",):
        for v in state.get(key) or []:
            if v.get("verdict") == "AUTHENTIC_RECORD":
                v["verdict"] = "UNVERIFIED_REFERENCE"
                moved += 1
            v.setdefault("case_assist", [])   # saved before Case Assist existed
            if not v.get("audit"):   # saved before the Verification Audit existed: derived from the stored fields
                from src.taxonomy import audit_for
                v["audit"] = audit_for(v)
            if v.get("case_assist_status") is None and v.get("verdict") != "FABRICATED_PRECEDENT":
                from src.case_assist import NO_AUTHORITY_NOTICE, triggered
                if triggered(v):   # an unconfirmed card always carries its resolution: the stored cards, or the uniform notice
                    v["case_assist_status"] = "found" if v["case_assist"] else "none"
                    if not v["case_assist"]:
                        v["case_assist_notice"] = NO_AUTHORITY_NOTICE
            if not v.get("analysis"):
                attach(v)   # saved before the two-badge taxonomy existed
    summ = state.get("summary")
    if isinstance(summ, dict) and (moved or summ.get("authentic")):
        n = summ.pop("authentic", 0) or moved
        summ["good"] = max(0, (summ.get("good") or 0) - n)
        summ["unverified"] = (summ.get("unverified") or 0) + n
    return state


def _public(row, state: Optional[dict], *, brief: Optional[str] = None, title: Optional[str] = None) -> Dict[str, Any]:
    out = {
        "run_id": row["run_id"], "status": row["status"], "created_at": row["created_at"],
        "completed_at": row["completed_at"], "citations_total": row["citations_total"],
        "units_charged": row["units_charged"], "score": row["score"], "domain": row["domain"],
        "counts": {"good": row["good_count"], "misquoted": row["misquoted_count"],
                   "fabricated": row["fabricated_count"], "unresolved": row["unresolved_count"]},
        "rechecks": row["rechecks"],
    }
    if title is not None:
        out["title"] = title
    if brief is not None:
        out["brief"] = brief
    if state is not None:
        out.update(upgrade_legacy(state))
        if row["status"] != "running":   # a run that ended (or was interrupted) never leaves a card waiting for its resolution
            from src.case_assist import UNAVAILABLE_NOTICE
            for v in out.get("verdicts") or []:
                for t in [v] + [p for p in v.get("propositions") or [] if isinstance(p, dict)]:
                    if t.get("authority_audit_status") == "pending":
                        t["authority_audit_status"], t["authority_audit"] = "unavailable", None
                if v.get("case_assist_status") == "pending":
                    v["case_assist_status"], v["case_assist"], v["case_assist_notice"] = "none", [], UNAVAILABLE_NOTICE
    return out


def get_run(run_id: str, user_email: str, db_path=None) -> Optional[Dict[str, Any]]:
    """The run with its decrypted results, or None if it doesn't exist or belongs to someone else."""
    user_email = user_email.strip().lower()
    conn = db.get_connection(db_path)
    try:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ? AND user_email = ?", (run_id, user_email)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    aad = _aad(user_email, run_id)
    return _public(row, crypto.decrypt_json(row["results_enc"], aad), title=crypto.decrypt(row["title_enc"], aad))


def get_brief(run_id: str, user_email: str, db_path=None) -> Optional[str]:
    user_email = user_email.strip().lower()
    conn = db.get_connection(db_path)
    try:
        row = conn.execute("SELECT brief_enc FROM runs WHERE run_id = ? AND user_email = ?",
                           (run_id, user_email)).fetchone()
    finally:
        conn.close()
    return crypto.decrypt(row["brief_enc"], _aad(user_email, run_id)) if row else None


def get_source(run_id: str, user_email: str, db_path=None) -> Optional[Dict[str, Any]]:
    """The submitted text of a run, numbered the way the audit's 'Mentioned in brief' references are: {kind, legacy, text, pages}.
    A run saved before page-by-page storage returns its flat text as one page with legacy=True. None for a missing or foreign run."""
    import json
    from src.compilation import numbered_source
    raw = get_brief(run_id, user_email, db_path)
    if raw is None:
        return None
    pages, kind, legacy = None, "document", True
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("pages"), list):
            pages = [(int(p["number"]), str(p["text"])) for p in data["pages"]]
            kind, legacy = ("brief" if data.get("kind") == "brief" else "document"), False
    except (ValueError, KeyError, TypeError):
        pass
    if pages is None:
        pages = [(1, raw)]
    return {"kind": kind, "legacy": legacy, "text": "\n\n".join(t for _, t in pages).replace("\r", ""), "pages": numbered_source(pages)}


def list_runs(user_email: str, limit: int = 50, db_path=None) -> List[Dict[str, Any]]:
    user_email = user_email.strip().lower()
    conn = db.get_connection(db_path)
    try:
        rows = conn.execute("SELECT * FROM runs WHERE user_email = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                            (user_email, limit)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            title = crypto.decrypt(r["title_enc"], _aad(user_email, r["run_id"]))
        except crypto.CryptoError:
            title = "(unreadable: encryption key changed)"
        out.append(_public(r, None, title=title))
    return out


def delete_run(run_id: str, user_email: str, db_path=None) -> bool:
    conn = db.get_connection(db_path)
    try:
        with conn:
            cur = conn.execute("DELETE FROM runs WHERE run_id = ? AND user_email = ?",
                               (run_id, user_email.strip().lower()))
            return cur.rowcount == 1
    finally:
        conn.close()


def bump_rechecks(run_id: str, user_email: str, db_path=None) -> bool:
    """Count one human recheck; False once the per-run limit is used up."""
    conn = db.get_connection(db_path)
    try:
        with conn:
            cur = conn.execute("UPDATE runs SET rechecks = rechecks + 1 WHERE run_id = ? AND user_email = ? "
                               "AND rechecks < ?", (run_id, user_email.strip().lower(), MAX_RECHECKS))
            return cur.rowcount == 1
    finally:
        conn.close()


def add_units_charged(run_id: str, user_email: str, units: int, db_path=None) -> None:
    """Record extra work (a Keep Original lookup) on the run itself."""
    conn = db.get_connection(db_path)
    try:
        with conn:
            conn.execute("UPDATE runs SET units_charged = units_charged + ? WHERE run_id = ? AND user_email = ?",
                         (units, run_id, user_email.strip().lower()))
    finally:
        conn.close()


def interrupt_stale_runs(db_path=None) -> int:
    """At startup: runs still 'running' lost their worker. Mark them interrupted and refund their units
    (the owner can simply vet again). Returns how many were repaired."""
    conn = db.get_connection(db_path)
    try:
        with conn:
            rows = conn.execute("SELECT run_id, user_email, units_charged, good_count FROM runs "
                                "WHERE status = 'running'").fetchall()
            for r in rows:
                conn.execute("UPDATE runs SET status = 'interrupted', completed_at = CURRENT_TIMESTAMP, "
                             "units_charged = 0 WHERE run_id = ?", (r["run_id"],))
                conn.execute("UPDATE users SET units_used = MAX(0, units_used - ?) WHERE email = ?",
                             (r["units_charged"], r["user_email"]))
    finally:
        conn.close()
    return len(rows)
