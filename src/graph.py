"""LangGraph state machine for the CiteSafe audit pipeline (ARCHITECTURE.md §1).

Every citation resolves to one of three verdicts (Verified Good Law, Misquoted Judgment, Fabricated
Precedent) or, if a dependency keeps failing after retries, lands in `unresolved` with NO verdict so
the UI can offer a retry instead of an ambiguous review bucket.
"""
from dataclasses import dataclass
from typing import Callable, List, Optional

from langgraph.graph import END, START, StateGraph

from src import db
from src import retriever as _retriever
from src.extractor import extract_citations_with_fallback
from src.resilience import APIUnavailable
from src.retriever import SearchUnavailable, fetch_doc_text, retrieve_canonical
from src.types import AuditState, RawCitation, RetrievalResult, VerificationResult
from src.verifier import title_matches, verify_citation, zero_hit_result

SCORE_WEIGHTS = {
    "VERIFIED_GOOD_LAW": 1.0,
    "MISQUOTED_JUDGMENT": 0.25,
    "FABRICATED_PRECEDENT": 0.0,
}
_CACHEABLE = {"VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT"}  # the case exists; fabricated is never cached
MIN_CACHED_TEXT = 2_000     # a cached text shorter than this is a search snippet, not a judgment
MAX_CACHED_TEXT = 500_000   # longer judgments are not cached whole (they are refetched per claim)


@dataclass
class Deps:
    search_fn: Optional[Callable] = None
    client: object = None
    db_path: object = None
    doc_fn: Optional[Callable] = None  # url -> full judgment text (default: IndianKanoon doc API)


def compute_audit_score(verified: List[VerificationResult]) -> float:
    """Mean verdict weight x 100 over resolved citations. No resolved citations -> 100.0."""
    if not verified:
        return 100.0
    total = sum(SCORE_WEIGHTS[v["status"]] for v in verified)
    return round(100.0 * total / len(verified), 1)


def _cacheable_text(retrieval: Optional[dict], verdict: dict) -> Optional[str]:
    text = (retrieval or {}).get("snippet") or verdict["retrieved_text"]
    return text if text and len(text) <= MAX_CACHED_TEXT else None


def build_graph(deps: Deps):
    def extractor_node(state: AuditState) -> dict:
        extracted = state["extracted"] or extract_citations_with_fallback(
            state["document_text"], client=deps.client)  # pre-filled when retrying unresolved ones
        return {"extracted": extracted, "verified": [], "unresolved": [],
                "retry_counts": {}, "retrievals": {}}

    def cache_node(state: AuditState) -> dict:
        retrievals = dict(state["retrievals"])
        can_fetch = deps.doc_fn is not None or bool(_retriever.get_ik_token())
        for c in state["extracted"]:
            if not c["case_name"]:
                continue
            row = db.get_precedent(db.make_cache_key(c["case_name"], c["reporter"]), deps.db_path)
            if row is not None and can_fetch and len(row["holding_summary"] or "") < MIN_CACHED_TEXT:
                row = None  # snippet-only entry: refetch the real judgment (the compiler then overwrites it)
            if row is not None:
                retrievals[c["id"]] = RetrievalResult(
                    found=True, canonical_url=row["canonical_url"],
                    canonical_title=row["canonical_title"], snippet=row["holding_summary"], docsource=None,
                    query_used="cache", relaxed=False, hit_count=1)
        return {"retrievals": retrievals}

    def _misses(state: AuditState) -> List[RawCitation]:
        done = {v["citation_id"] for v in state["verified"]} | set(state["retrievals"])
        return [c for c in state["extracted"] if c["id"] not in done]

    def route_after_cache(state: AuditState) -> str:
        return "retriever" if _misses(state) else "verifier"

    def retriever_node(state: AuditState) -> dict:
        verified = list(state["verified"])
        retrievals = dict(state["retrievals"])
        unresolved = list(state["unresolved"])
        retries = dict(state["retry_counts"])
        for c in _misses(state):
            name = c["case_name"]
            accept = (lambda h, n=name: title_matches(n, h["title"])) if name else None
            try:
                r = retrieve_canonical(name, c["reporter"], deps.search_fn, accept=accept)
            except SearchUnavailable:  # an outage is not evidence the case doesn't exist
                unresolved.append(c["id"])
                continue
            if r["relaxed"]:
                retries[c["id"]] = 1
            if not r["found"]:
                verified.append(zero_hit_result(c, "No matching judgment found on IndianKanoon."))
                continue
            try:  # richer evidence than the search snippet
                text = (deps.doc_fn or fetch_doc_text)(r["canonical_url"])
            except APIUnavailable:  # API configured but failing: don't judge on a title-only snippet
                unresolved.append(c["id"])
                continue
            except Exception:
                text = None
            if text:
                r = {**r, "snippet": text}
            retrievals[c["id"]] = r
        return {"verified": verified, "retrievals": retrievals, "unresolved": unresolved,
                "retry_counts": retries}

    def verifier_node(state: AuditState) -> dict:
        verified = list(state["verified"])
        unresolved = list(state["unresolved"])
        by_id = {c["id"]: c for c in state["extracted"]}
        done = {v["citation_id"] for v in verified}
        for cid, r in state["retrievals"].items():
            if cid in done or cid in unresolved:
                continue
            source = "CACHE" if r["query_used"] == "cache" else "LIVE_SCRAPE"
            try:
                verified.append(verify_citation(by_id[cid], r, deps.client, source=source))
            except APIUnavailable:  # Gemini kept failing: no verdict, offer a retry
                unresolved.append(cid)
        return {"verified": verified, "unresolved": unresolved}

    def compiler_node(state: AuditState) -> dict:
        order = {c["id"]: i for i, c in enumerate(state["extracted"])}
        verified = sorted(state["verified"], key=lambda v: order[v["citation_id"]])
        unresolved = sorted(set(state["unresolved"]), key=order.get)
        by_id = {c["id"]: c for c in state["extracted"]}
        for v in verified:
            c = by_id[v["citation_id"]]
            if (v["source"] == "LIVE_SCRAPE" and v["status"] in _CACHEABLE
                    and v["canonical_url"] and c["case_name"]):
                db.insert_precedent(
                    c["case_name"], c["reporter"], canonical_title=v["canonical_title"],
                    canonical_url=v["canonical_url"],
                    holding_summary=_cacheable_text(state["retrievals"].get(v["citation_id"]), v),
                    is_good_law=True, db_path=deps.db_path)
        return {"verified": verified, "unresolved": unresolved, "audit_score": compute_audit_score(verified)}

    g = StateGraph(AuditState)
    g.add_node("extractor", extractor_node)
    g.add_node("cache", cache_node)
    g.add_node("retriever", retriever_node)
    g.add_node("verifier", verifier_node)
    g.add_node("compiler", compiler_node)
    g.add_edge(START, "extractor")
    g.add_edge("extractor", "cache")
    g.add_conditional_edges("cache", route_after_cache, ["retriever", "verifier"])
    g.add_edge("retriever", "verifier")
    g.add_edge("verifier", "compiler")
    g.add_edge("compiler", END)
    return g.compile()


def _initial_state(text: str, extracted: List[RawCitation]) -> AuditState:
    return AuditState(document_text=text, extracted=extracted, verified=[], unresolved=[],
                      retry_counts={}, audit_score=0.0, retrievals={})


def audit_brief(text: str, *, search_fn=None, client=None, db_path=None, doc_fn=None) -> AuditState:
    """Run the full audit pipeline on a brief. May raise APIUnavailable if citation extraction
    needs Gemini and Gemini stays unreachable."""
    db.init_db(db_path)
    graph = build_graph(Deps(search_fn=search_fn, client=client, db_path=db_path, doc_fn=doc_fn))
    return graph.invoke(_initial_state(text, []))


def retry_unresolved(state: AuditState, *, search_fn=None, client=None, db_path=None,
                     doc_fn=None) -> AuditState:
    """Re-run only the citations that could not be checked; merge results in original order."""
    ids = set(state["unresolved"])
    subset = [c for c in state["extracted"] if c["id"] in ids]
    if not subset:
        return state
    db.init_db(db_path)
    graph = build_graph(Deps(search_fn=search_fn, client=client, db_path=db_path, doc_fn=doc_fn))
    sub = graph.invoke(_initial_state(state["document_text"], subset))
    order = {c["id"]: i for i, c in enumerate(state["extracted"])}
    verified = sorted(list(state["verified"]) + sub["verified"], key=lambda v: order[v["citation_id"]])
    return AuditState(
        document_text=state["document_text"], extracted=state["extracted"], verified=verified,
        unresolved=sub["unresolved"], retry_counts={**state["retry_counts"], **sub["retry_counts"]},
        audit_score=compute_audit_score(verified),
        retrievals={**state["retrievals"], **sub["retrievals"]})
