"""A cache hit must pass the same gates as a fresh search, so an old mistake can never outlive a rule change.

`entry_ok` is those gates (parties match the stored title, not decided after the cited volume year, compatible forum);
`sweep` applies them to every stored row and deletes the ones that fail."""
import re
from typing import Dict, List, Optional

from src import db, evidence
from src.verifier import citation_year, title_matches, year_plausible

REJECTED: List[str] = []  # most recent rejections, for scripts/probe.py


def entry_ok(case_name: Optional[str], reporter: Optional[str], title: Optional[str], docsource: Optional[str] = None,
             cited_court: Optional[str] = None) -> bool:
    year = citation_year({"year": None, "reporter": reporter})  # type: ignore[typeddict-item]
    if case_name and title and not title_matches(case_name, title):
        return False
    if title and not year_plausible(title, year):
        return False
    return evidence.forum_plausible(cited_court, reporter, docsource)


def note_rejection(what: str) -> None:
    REJECTED.append(what)
    del REJECTED[:-20]


def sweep(db_path=None, *, match: Optional[str] = None, everything: bool = False, dry_run: bool = False) -> Dict[str, List[str]]:
    """Delete invalid rows (or, with `everything`, all rows) from citation_aliases and precedent_cache.
    `match` limits it to rows whose case name or citation contains the text. Returns what was (or would be) removed."""
    removed: Dict[str, List[str]] = {"citation_aliases": [], "precedent_cache": []}
    needle = (match or "").lower()
    conn = db.get_connection(db_path)
    try:
        aliases = conn.execute("SELECT citation_key, raw_citation, case_name, kind, title, docsource FROM citation_aliases").fetchall()
        precedents = conn.execute("SELECT cache_key, case_name, reporter, canonical_title, docsource FROM precedent_cache").fetchall()
        with conn:
            for r in aliases:
                label = f"{r['case_name'] or ''} | {r['raw_citation']} | {r['title'] or ''}"
                if needle and needle not in label.lower():
                    continue
                bad = everything or r["kind"] == "UNVERIFIED" or (r["kind"] == "KANOON" and not entry_ok(r["case_name"], r["raw_citation"], r["title"], r["docsource"]))
                if bad:
                    removed["citation_aliases"].append(label)
                    if not dry_run:
                        conn.execute("DELETE FROM citation_aliases WHERE citation_key = ?", (r["citation_key"],))
            for r in precedents:
                label = f"{r['case_name']} | {r['reporter'] or ''} | {r['canonical_title'] or ''}"
                if needle and needle not in label.lower():
                    continue
                if everything or not entry_ok(r["case_name"], r["reporter"], r["canonical_title"], r["docsource"]):
                    removed["precedent_cache"].append(label)
                    if not dry_run:
                        conn.execute("DELETE FROM precedent_cache WHERE cache_key = ?", (r["cache_key"],))
    finally:
        conn.close()
    return removed
