"""Streaming vetting: citations are vetted concurrently and reported one by one as they finish.

`stream_vet` is an async generator of event dicts (None = "send a keep-alive ping"). It never raises:
a failure on one citation becomes a `citation_unresolved` event and the rest carry on; a fatal failure
(e.g. extraction impossible) becomes a single `error` event.
"""
import asyncio
from typing import AsyncIterator, Dict, Optional

from src import db
from src.extractor import extract_citations_with_fallback
from src.graph import Deps, compute_audit_score, vet_citation
from src.resilience import APIUnavailable
from src.types import RawCitation, VerificationResult
from src.ui_helpers import STATUS_META

CONCURRENCY = 4
PING_S = 10.0
UNRESOLVED_REASONS = {"lookup": "IndianKanoon lookup failed", "llm": "AI verification failed",
                      "error": "Unexpected error"}


def verdict_dict(citation: RawCitation, result: VerificationResult) -> Dict:
    """One verdict in the shape the API and the UI share."""
    return {
        "verdict": result["status"],
        "citation": citation["raw_text"],
        "case_name": citation["case_name"],
        "reporter": citation["reporter"],
        "title": result.get("canonical_title") or citation["case_name"],
        "claim": citation["claimed_holding"],
        "actual_holding": result.get("actual_holding"),
        "reason": result.get("discrepancy_notes") or STATUS_META[result["status"]]["explain"],
        "url": result.get("canonical_url"),
    }


def _label(c: RawCitation) -> str:
    return c["case_name"] or c["raw_text"]


async def stream_vet(text: str, deps: dict, *, concurrency: int = CONCURRENCY,
                     ping_s: float = PING_S) -> AsyncIterator[Optional[Dict]]:
    queue: "asyncio.Queue[Optional[Dict]]" = asyncio.Queue()
    d = Deps(search_fn=deps.get("search_fn"), client=deps.get("client"), db_path=deps.get("db_path"),
             doc_fn=deps.get("doc_fn"))

    async def produce() -> None:
        try:
            await asyncio.to_thread(db.init_db, d.db_path)
            citations = await asyncio.to_thread(extract_citations_with_fallback, text, d.client)
            total = len(citations)
            await queue.put({"type": "progress", "current": 0, "total": total, "citation": "",
                             "message": f"Found {total} citation{'s' if total != 1 else ''}."})
            sem = asyncio.Semaphore(max(1, concurrency))
            started = 0
            results = []
            unresolved = []

            async def one(c: RawCitation) -> None:
                nonlocal started
                async with sem:
                    started += 1
                    await queue.put({"type": "progress", "current": started, "total": total,
                                     "citation": c["raw_text"], "message": f"Evaluating {_label(c)}..."})
                    kind, payload, _ = await asyncio.to_thread(vet_citation, c, d)
                if kind == "verdict":
                    results.append(payload)
                    await queue.put({"type": "citation_resolved", "data": verdict_dict(c, payload)})
                else:
                    unresolved.append(_label(c))
                    await queue.put({"type": "citation_unresolved", "citation": c["raw_text"],
                                     "name": _label(c), "case_name": c["case_name"], "reporter": c["reporter"],
                                     "claim": c["claimed_holding"], "reason": UNRESOLVED_REASONS.get(payload, "Error")})

            await asyncio.gather(*(one(c) for c in citations))
            count = lambda s: sum(1 for r in results if r["status"] == s)  # noqa: E731
            await queue.put({"type": "completed", "score": round(compute_audit_score(results)), "total": total,
                             "good_law": count("VERIFIED_GOOD_LAW"), "misquoted": count("MISQUOTED_JUDGMENT"),
                             "fabricated": count("FABRICATED_PRECEDENT"), "unresolved": unresolved})
        except APIUnavailable:
            await queue.put({"type": "error", "status": 503, "message": "API connection interrupted; please retry."})
        except Exception:
            await queue.put({"type": "error", "status": 500, "message": "Something went wrong while vetting."})
        finally:
            await queue.put(None)

    task = asyncio.create_task(produce())
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=ping_s)
            except asyncio.TimeoutError:
                yield None  # keep-alive: proxies drop idle sockets
                continue
            if event is None:
                break
            yield event
    finally:
        task.cancel()
