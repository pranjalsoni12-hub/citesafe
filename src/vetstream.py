"""Concurrent vetting of a list of citations, reported one by one as each finishes.

`vet_all` never raises on a single citation's failure: that citation becomes a `citation_unresolved` event
and the rest carry on.
"""
import asyncio
import re
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

from src.extractor import is_vendor_citation
from src.graph import Deps, check_existence, vet_citation
from src.retriever import citation_variants
from src.evidence import JUDGMENT_FULL_TEXT, MENTION_ONLY, NONE, OFFICIAL_RECORD, evidence_block
from src.types import RawCitation, VerificationResult
from src.ui_helpers import ALL_STATUS_META as STATUS_META

CONCURRENCY = 4
PING_S = 10.0
UNRESOLVED_REASONS = {"lookup": "IndianKanoon lookup failed", "llm": "AI verification failed",
                      "error": "Unexpected error",
                      "not_confirmed": "Could not confirm: check this citation"}

_CLASS = {"VERIFIED_GOOD_LAW": JUDGMENT_FULL_TEXT, "MISQUOTED_JUDGMENT": JUDGMENT_FULL_TEXT, "AUTHENTIC_RECORD": OFFICIAL_RECORD,
          "UNVERIFIED_REFERENCE": MENTION_ONLY, "FABRICATED_PRECEDENT": NONE}

Emit = Callable[[Dict], Awaitable[None]]


def clean_claim(claim: str, case_name: str) -> str:
    """The extractor's claim sentence ends with the case name and citation punctuation ('..., Foo v. Bar,.'):
    show the proposition only."""
    out = claim or ""
    if case_name:
        out = re.sub(r"[\s,;:.\-]*" + re.escape(case_name) + r"[\s,;:.\-]*$", "", out).strip()
    return (out.rstrip(" ,;:") + ("." if out and out[-1] not in ".!?" else "")) if out else claim


def match_note(verdict: str, reporter: Optional[str], confirmed: Optional[bool], basis: Optional[str] = None) -> Optional[str]:
    """Qualifier for how a case was identified. Verdicts stay exactly three; this only says how it was found.

    * the judgment's header lists the same reporter but a different volume/page -> "check the reporter reference";
    * a vendor-only citation (SCC OnLine, MANU, ITR, Taxman...) matched by party names -> "via party search".
    """
    if verdict == "FABRICATED_PRECEDENT":
        return None
    variants = citation_variants(reporter)
    vendor_only = bool(variants) and all(is_vendor_citation(v) for v in variants)
    if confirmed is False:
        return "Citation string not found in this judgment: check the reporter reference"
    if vendor_only and basis in ("PARTY_NAMES", "PARTY_YEAR_FORUM") and confirmed is not True:
        word = {"VERIFIED_GOOD_LAW": "Verified", "EXISTENCE_CONFIRMED": "Found"}.get(verdict, "Matched")
        return f"{word} via party search (vendor citation not indexed)"
    return None


def _where(location) -> Dict:
    """brief_location (the first place the authority is mentioned) and brief_locations (all of them), from a string or list."""
    locs = [location] if isinstance(location, str) else [x for x in (location or []) if x]
    return {"brief_location": locs[0] if locs else None, "brief_locations": locs}


def verdict_dict(citation: RawCitation, result: VerificationResult, location=None) -> Dict:
    """One verdict in the shape the API, the UI, history and the PDF share."""
    return {
        "id": citation["id"],
        "verdict": result["status"],
        "citation": citation["raw_text"],
        "case_name": citation["case_name"],
        "reporter": citation["reporter"],
        "title": result.get("canonical_title") or citation["case_name"],
        "claim": clean_claim(citation["claimed_holding"], citation["case_name"]),
        "actual_holding": result.get("actual_holding"),
        "reason": result.get("discrepancy_notes") or STATUS_META[result["status"]]["explain"],
        "url": result.get("canonical_url"),
        "court": result.get("court"),
        "serial_no": citation.get("serial_no"),
        "match_basis": result.get("match_basis"),
        "citation_confirmed": result.get("citation_confirmed"),
        "vendor_citation": is_vendor_citation(citation["reporter"]),
        "match_note": match_note(result["status"], citation["reporter"], result.get("citation_confirmed"),
                                 result.get("match_basis")),
        **_where(location),
        "evidence": evidence_block(_CLASS[result["status"]], basis=result.get("match_basis"), cited_court=citation["court"],
                                   hit_forum=result.get("court"), source=result.get("canonical_url"),
                                   from_cache=result.get("source") == "CACHE", quotation_accuracy=result.get("quotation_accuracy"),
                                   corroboration=result.get("corroboration")),
    }


def existence_dict(citation: RawCitation, retrieval: Dict, location=None) -> Dict:
    """An existence-only result: the authority exists on IndianKanoon (nothing is said about its proposition)."""
    basis = {"CITATION": "by its citation", "PARTY_NAMES": "by its party names",
             "PARTY_YEAR_FORUM": "by party names, year and forum"}.get(retrieval.get("match_basis") or "", "")
    confirmed = retrieval.get("citation_confirmed")
    status = retrieval.get("status")  # AUTHENTIC_RECORD / UNVERIFIED_REFERENCE when found off IndianKanoon
    if status:
        return {
            "id": citation["id"], "verdict": status, "citation": citation["raw_text"],
            "case_name": citation["case_name"], "reporter": citation["reporter"],
            "title": retrieval.get("canonical_title") or citation["case_name"], "claim": "", "actual_holding": None,
            "reason": retrieval.get("note") or STATUS_META[status]["explain"], "url": retrieval.get("canonical_url"),
            "court": retrieval.get("docsource"), "serial_no": citation.get("serial_no"), "match_basis": None,
            "citation_confirmed": None, "vendor_citation": is_vendor_citation(citation["reporter"]), "match_note": None,
            **_where(location),
        }
    return {
        "id": citation["id"], "verdict": "EXISTENCE_CONFIRMED", "citation": citation["raw_text"],
        "case_name": citation["case_name"], "reporter": citation["reporter"],
        "title": retrieval.get("canonical_title") or citation["case_name"], "claim": "",
        "actual_holding": None, "reason": f"Found on IndianKanoon{(' ' + basis) if basis else ''}.",
        "url": retrieval.get("canonical_url"), "court": retrieval.get("docsource"),
        "serial_no": citation.get("serial_no"), "match_basis": retrieval.get("match_basis"),
        "citation_confirmed": confirmed, "vendor_citation": is_vendor_citation(citation["reporter"]),
        "match_note": match_note("EXISTENCE_CONFIRMED", citation["reporter"], confirmed, retrieval.get("match_basis")),
        **_where(location),
    }


def unresolved_dict(citation: RawCitation, reason_code: str, location=None) -> Dict:
    return {**_where(location), "id": citation["id"], "serial_no": citation.get("serial_no"), "citation": citation["raw_text"],
            "name": citation_label(citation),
            "case_name": citation["case_name"], "reporter": citation["reporter"],
            "claim": clean_claim(citation["claimed_holding"], citation["case_name"]),
            "reason": UNRESOLVED_REASONS.get(reason_code, "Error")}


def citation_label(c: RawCitation) -> str:
    return c["case_name"] or c["raw_text"]


async def vet_all(citations: List[RawCitation], deps: Deps, emit: Emit, *,
                  concurrency: Optional[int] = None, mode: str = "full", locations: Optional[Dict[str, object]] = None) -> Tuple[List[Dict], List[Dict]]:
    """Vet every citation under a semaphore; emit progress / citation_resolved / citation_unresolved events.
    Returns (verdict dicts, unresolved dicts)."""
    total = len(citations)
    sem = asyncio.Semaphore(max(1, concurrency or CONCURRENCY))
    started = 0
    verdicts: List[Dict] = []
    unresolved: List[Dict] = []

    async def one(c: RawCitation) -> None:
        nonlocal started
        async with sem:
            started += 1
            await emit({"type": "progress", "current": started, "total": total, "citation": c["raw_text"],
                        "message": f"Evaluating {citation_label(c)}..."})
            if mode == "existence_only":
                kind, payload = await asyncio.to_thread(check_existence, c, deps)
                kind = "verdict" if kind == "exists" else kind
            else:
                kind, payload, _ = await asyncio.to_thread(vet_citation, c, deps)
        if kind == "verdict":
            loc = (locations or {}).get(c["id"])
            v = existence_dict(c, payload, loc) if mode == "existence_only" else verdict_dict(c, payload, loc)
            verdicts.append(v)
            await emit({"type": "citation_resolved", "data": v})
        else:
            u = unresolved_dict(c, payload, (locations or {}).get(c["id"]))
            unresolved.append(u)
            await emit({"type": "citation_unresolved", **u})

    await asyncio.gather(*(one(c) for c in citations))
    return verdicts, unresolved
