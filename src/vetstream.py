"""Concurrent vetting of a list of citations, reported one by one as each finishes.

`vet_all` never raises on a single citation's failure: that citation becomes a `citation_unresolved` event
and the rest carry on.
"""
import asyncio
import re
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

from src.graph import Deps, vet_citation
from src.types import RawCitation, VerificationResult
from src.ui_helpers import STATUS_META

CONCURRENCY = 4
PING_S = 10.0
UNRESOLVED_REASONS = {"lookup": "IndianKanoon lookup failed", "llm": "AI verification failed",
                      "error": "Unexpected error"}

Emit = Callable[[Dict], Awaitable[None]]


def clean_claim(claim: str, case_name: str) -> str:
    """The extractor's claim sentence ends with the case name and citation punctuation ('..., Foo v. Bar,.'):
    show the proposition only."""
    out = claim or ""
    if case_name:
        out = re.sub(r"[\s,;:.\-]*" + re.escape(case_name) + r"[\s,;:.\-]*$", "", out).strip()
    return (out.rstrip(" ,;:") + ("." if out and out[-1] not in ".!?" else "")) if out else claim


def verdict_dict(citation: RawCitation, result: VerificationResult) -> Dict:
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
    }


def unresolved_dict(citation: RawCitation, reason_code: str) -> Dict:
    return {"id": citation["id"], "citation": citation["raw_text"], "name": citation_label(citation),
            "case_name": citation["case_name"], "reporter": citation["reporter"],
            "claim": clean_claim(citation["claimed_holding"], citation["case_name"]),
            "reason": UNRESOLVED_REASONS.get(reason_code, "Error")}


def citation_label(c: RawCitation) -> str:
    return c["case_name"] or c["raw_text"]


async def vet_all(citations: List[RawCitation], deps: Deps, emit: Emit, *,
                  concurrency: Optional[int] = None) -> Tuple[List[Dict], List[Dict]]:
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
            kind, payload, _ = await asyncio.to_thread(vet_citation, c, deps)
        if kind == "verdict":
            v = verdict_dict(c, payload)
            verdicts.append(v)
            await emit({"type": "citation_resolved", "data": v})
        else:
            u = unresolved_dict(c, payload)
            unresolved.append(u)
            await emit({"type": "citation_unresolved", **u})

    await asyncio.gather(*(one(c) for c in citations))
    return verdicts, unresolved
