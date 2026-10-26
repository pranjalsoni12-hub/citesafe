"""Concurrent vetting of a list of citations, reported one by one as each finishes.

`vet_all` never raises on a single citation's failure: that citation becomes a `citation_unresolved` event
and the rest carry on.
"""
import asyncio
import copy
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from src import propcache, tracing
from src.taxonomy import attach
from src.extractor import is_vendor_citation
from src.compilation import location_body
from src.case_assist import NO_AUTHORITY_NOTICE, UNAVAILABLE_NOTICE, make_draft_fn, make_terms_fn, resolve as resolve_assist, triggered as assist_triggered
from src.commentary import add_commentary
from src.graph import Deps, _web_search, check_existence, vet_entity, _verify_one
from src.retriever import citation_variants
from src.evidence import JUDGMENT_FULL_TEXT, MENTION_ONLY, NONE, evidence_block
from src.types import RawCitation, VerificationResult
from src.ui_helpers import ALL_STATUS_META as STATUS_META

CONCURRENCY = 4
PING_S = 10.0
UNRESOLVED_REASONS = {"lookup": "IndianKanoon lookup failed", "llm": "AI verification failed",
                      "llm_quota": "Daily AI verification limit reached",
                      "error": "Unexpected error",
                      "not_confirmed": "Could not confirm: check this citation"}

_CLASS = {"VERIFIED_GOOD_LAW": JUDGMENT_FULL_TEXT, "MISQUOTED_JUDGMENT": JUDGMENT_FULL_TEXT, "RATIO_UNCONFIRMED": JUDGMENT_FULL_TEXT,
          "UNVERIFIED_REFERENCE": MENTION_ONLY, "FABRICATED_PRECEDENT": NONE}

COMMENTARY_TIMEOUT_S = 20
CASE_ASSIST_TIMEOUT_S = 90
Emit = Callable[[Dict], Awaitable[None]]


def is_pending(v: Dict[str, Any]) -> bool:
    """A card waiting for counsel: the brief's citation looks like a typo of a court record and nobody has decided yet.
    Resolving it replaces the verdict, so no flag is needed (older saved runs have none)."""
    d = v.get("discrepancy") or {}
    return v.get("verdict") == "UNVERIFIED_REFERENCE" and d.get("kind") == "external"


def assist_qualifies(v: Dict, deps: Deps) -> bool:
    """A card Case Assist must resolve: Ratio Unconfirmed or Principle Not Found (and a search / document source exists to ask)."""
    from src import retriever
    from src import resilience
    return assist_triggered(v) and (deps.search_fn is not None or bool(retriever.get_ik_token())) and not resilience.daily_limited()


def case_assist_for(v: Dict, deps: Deps) -> Dict:
    """Resolve Case Assist on `v` (found cards, or the uniform notice). Runs in a worker thread on a COPY of the card (see `vet_all`); each
    replacement's later treatment is checked next (`check_replacements`, its own time limit)."""
    return resolve_assist(v, doc_fn=deps.doc_fn, search_fn=deps.search_fn, draft_fn=make_draft_fn(deps.client), terms_fn=make_terms_fn(deps.client))


def assist_checked(v: Dict, deps: Deps) -> Dict:
    """Case Assist and then each replacement authority's later treatment, in one call (no time limits: tests and offline callers)."""
    return check_replacements(case_assist_for(v, deps), deps)


# A replacement may carry these later treatments (shown in its own Good Law line); anything else is never recommended.
REPLACEMENT_OK = ("NO_ADVERSE_TREATMENT_FOUND", "CAUTION_DISTINGUISHED", "NOT_BINDING")


def mark_unchecked(v: Dict) -> Dict:
    """Every replacement authority on the card says its later treatment was not checked (the default until an audit answers)."""
    for c in v.get("case_assist") or []:
        if c.get("type") == "SCENARIO_B_REPLACEMENT":
            c.setdefault("audit_status", "not_checked")
            for a in c.get("alternates") or []:
                a.setdefault("audit_status", "not_checked")
    return v


def check_replacements(v: Dict, deps: Deps) -> Dict:
    """The later treatment of each Case Assist REPLACEMENT authority (a pinpoint in the cited judgment is the card's own audit): an adversely
    treated replacement gives way to its first checked alternate, or the card is dropped (the uniform notice); an audit that could not run
    leaves 'not_checked', never a clean bill. One audit per authority, no recursion."""
    from src import authority_auditor, retriever
    mark_unchecked(v)
    citedby = deps.citedby_fn or (retriever.ik_search_with_dates if deps.search_fn is None and retriever.get_ik_token() else None)
    if citedby is None:
        return v
    doc_fn = deps.doc_fn or retriever.fetch_doc_text
    judge_fn = authority_auditor.make_judge_fn(deps.client)

    def treatment(t: Dict) -> Optional[str]:
        alt = {"verdict": "VERIFIED_GOOD_LAW", "url": t.get("url"), "court": t.get("court"), "case_name": t.get("case_name"),
               "citation": t.get("reporter"), "claim": v.get("claim") or "", "id": "case-assist"}
        block = authority_auditor.audit(alt, doc_fn=doc_fn, search_fn=citedby, judge_fn=judge_fn, recurse=False)
        return (block or {}).get("treatment_status")

    kept = []
    for c in v.get("case_assist") or []:
        if c.get("type") != "SCENARIO_B_REPLACEMENT":
            kept.append(c)
            continue
        status = treatment(c.get("target_citation") or {})
        if status is None or status in REPLACEMENT_OK:
            c["audit_status"] = "not_checked" if status is None else "checked"
            kept.append(c)
            continue
        for i, a in enumerate(c.get("alternates") or []):   # the top authority is adversely treated: its alternate takes its place, if clean
            alt_status = treatment(a.get("target_citation") or {})
            if alt_status in REPLACEMENT_OK:
                c.update(target_citation=a["target_citation"], operative_ratio_excerpt=a["operative_ratio_excerpt"],
                         ready_to_insert_draft_text=a["ready_to_insert_draft_text"], audit_status="checked", alternates=[])
                kept.append(c)
                break
    v["case_assist"] = kept
    if not kept and v.get("case_assist_status") == "found":
        v["case_assist_status"], v["case_assist_notice"] = "none", NO_AUTHORITY_NOTICE
    return v


AUDIT_TIMEOUT_S = 120
# Follow-on work (later-treatment audits, Case Assist) shares ONE queue per run: the IndianKanoon pacer and the model's per-minute window are
# shared, so running every audit at once only made them time out while waiting behind each other (live QA, 2026-10-21). A card's time limit
# runs from when its work starts; work that cannot start inside the run's budget is reported 'not checked', never guessed.
FOLLOW_ON_CONCURRENCY = 2
FOLLOW_ON_BUDGET_S = 600


def audit_eligible(v: Dict, deps: Deps) -> bool:
    """A card the Authority Auditor reads later judgments for: its judgment was read and has an IndianKanoon id, and a cited-by source exists.
    The daily model cap is NOT part of this: a check already in the proposition cache is served whatever the cap (`finish_audit` reads the
    cache first and tests the cap only on a miss)."""
    from src import authority_auditor, retriever
    return authority_auditor.auditable(v) and (deps.citedby_fn is not None or (deps.search_fn is None and bool(retriever.get_ik_token())))


def authority_audit_for(v: Dict, deps: Deps) -> Optional[Dict]:
    """The CitationAuditBlock for a card (later treatment of the user's proposition, with a nested alternative). Runs in a worker thread."""
    from src import authority_auditor, retriever
    from src.case_assist import find_supporting
    doc_fn = deps.doc_fn or retriever.fetch_doc_text
    search_fn = deps.search_fn or retriever.default_search
    terms_fn = make_terms_fn(deps.client)
    return authority_auditor.audit(
        v, doc_fn=doc_fn, search_fn=deps.citedby_fn or retriever.ik_search_with_dates, judge_fn=authority_auditor.make_judge_fn(deps.client),
        support_fn=lambda claim, name, exclude: find_supporting(claim, name, exclude, doc_fn=doc_fn, search_fn=search_fn, terms_fn=terms_fn))


FORTIFIER_TIMEOUT_S = 180


def fortifier_for(text: str, verdicts: List[Dict], deps: Deps) -> Dict:
    """The Premium Fortifier over the whole draft, as one traced step (its model calls nest under it)."""
    with tracing.observation("fortify-brief", as_type="chain") as obs:
        result = _fortifier_for(text, verdicts, deps)
        obs.update(metadata={"status": str(result.get("status") or ""), "ground_found": result.get("status") == "found"})
        return result


def _fortifier_for(text: str, verdicts: List[Dict], deps: Deps) -> Dict:
    """The Premium Fortifier over the whole draft: one missing ground, an audited Supreme Court authority, a block in the draft's format."""
    from src import authority_auditor, premium_fortifier, resilience, retriever
    from src.case_assist import find_supporting
    if resilience.daily_limited():
        return {"status": "none", "note": "The daily AI verification limit was reached, so the Fortifier did not run for this draft. Run it again later."}
    doc_fn = deps.doc_fn or retriever.fetch_doc_text
    search_fn = deps.search_fn or retriever.default_search
    judge_fn = authority_auditor.make_judge_fn(deps.client)
    citedby = deps.citedby_fn or (retriever.ik_search_with_dates if deps.search_fn is None else None)

    def audit_fn(v: Dict) -> Optional[Dict]:
        if citedby is None:
            return None   # no cited-by source: the authority is shown without a treatment check (the block says it was not audited)
        return authority_auditor.audit(v, doc_fn=doc_fn, search_fn=citedby, judge_fn=judge_fn, recurse=False)
    return premium_fortifier.fortify(
        text, verdicts, ground_fn=premium_fortifier.make_ground_fn(deps.client), draft_fn=premium_fortifier.make_draft_fn(deps.client),
        support_fn=lambda prop, name, exclude, terms: find_supporting(prop, name, exclude, doc_fn=doc_fn, search_fn=search_fn,
                                                                     terms_fn=(lambda c: terms) if terms else None),
        audit_fn=audit_fn, doc_fn=doc_fn)


def judgment_of(v: Dict, deps: Deps) -> Optional[Dict]:
    """The judgment text behind a card whose verdict came from a cache (no text in hand): the SQLite judgment cache, else one fetch of the
    card's own IndianKanoon document. None when neither gives text (the proposition then reads 'Not compared'). Never raises."""
    from src import retriever
    from src.graph import _cached_retrieval
    try:
        c = RawCitation(id=v["id"], raw_text=v.get("citation") or "", case_name=v.get("case_name") or "", reporter=v.get("reporter"),  # type: ignore[typeddict-item]
                        year=None, court=None, claimed_holding="", serial_no=v.get("serial_no"))
        r = _cached_retrieval(c, deps)
        if r is not None and r.get("snippet") and r.get("canonical_url") == v.get("url"):
            return r
        text = (deps.doc_fn or retriever.fetch_doc_text)(v["url"])
        if not text:
            return None
        return {"found": True, "canonical_url": v["url"], "canonical_title": v.get("title"), "snippet": text, "docsource": v.get("court"),
                "query_used": "cache", "relaxed": False, "hit_count": 1, "match_basis": v.get("match_basis"),
                "citation_confirmed": v.get("citation_confirmed")}
    except Exception:
        return None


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


def discrepancy_block(result: VerificationResult, variants: Optional[List[Dict]] = None) -> Optional[Dict]:
    """The reconciliation notice of an entity cited under more than one citation string (see graph.vet_entity)."""
    d = result.get("discrepancy")
    if not d:
        return None
    places = {re.sub(r"[^a-z0-9]", "", (v.get("citation") or "").lower()): [b for b in (location_body(l) for l in v.get("locations") or []) if b]
              for v in variants or []}
    where = lambda cite: places.get(re.sub(r"[^a-z0-9]", "", (cite or "").lower()), [])  # noqa: E731
    if d["kind"] == "internal":
        valid, typos = d["valid"], d["typos"]
        return {"kind": "internal", "valid": {"citation": valid, "locations": where(valid)},
                "typos": [{"citation": t, "locations": where(t)} for t in typos]}
    if d["kind"] == "name":   # a misspelt party name, citation right: informational, never gates anything
        return {"kind": "name", "cited": d["cited"], "cited_name": d["cited_name"], "suggested_case_name": d["suggested_case_name"],
                "suggested_citation": d["suggested_citation"], "locations": where(d["cited"])}
    if d["kind"] == "corrected":   # already in its final shape (built by the API from the stored card)
        return d
    if d["kind"] == "declined":   # counsel kept the original citation; the registry match stays on record as context
        return {"kind": "declined", "cited": d["cited"], "court_records": d.get("court_records"), "court": d.get("court"),
                "locations": where(d["cited"])}
    return {"kind": "external", "action": "required", "cited": d["cited"], "brief_cites": d["brief_cites"], "court_records": d["court_records"],
            "court": d.get("court"), "locations": where(d["cited"]),
            "suggested_citation": d.get("suggested_citation"), "suggested_case_name": d.get("suggested_case_name")}


def verdict_dict(citation: RawCitation, result: VerificationResult, location=None, variants=None) -> Dict:
    """One verdict in the shape the API, the UI, history and the PDF share (with the derived two-badge `analysis`)."""
    return attach(_verdict_dict(citation, result, location, variants))


def _split_quote_note(text: Optional[str]):
    """(reason, quote_note): the calm one-line helper for a paraphrase in quotation marks sits under the excerpt, not inside 'Court Held'."""
    from src.verifier import QUOTED_PARAPHRASE_NOTE
    if text and text.startswith(QUOTED_PARAPHRASE_NOTE):
        return text[len(QUOTED_PARAPHRASE_NOTE):].strip() or None, QUOTED_PARAPHRASE_NOTE
    return text, None


def _verdict_dict(citation: RawCitation, result: VerificationResult, location=None, variants=None) -> Dict:
    cited = result.get("resolved_citation") or citation["raw_text"]   # the variant that resolved, if the brief cites it several ways
    reason, quote_note = _split_quote_note(result.get("discrepancy_notes"))
    return {
        "id": citation["id"],
        "verdict": result["status"],
        "citation": cited,
        "case_name": citation["case_name"],
        "reporter": cited if result.get("resolved_citation") else citation["reporter"],
        "discrepancy": discrepancy_block(result, variants),
        "suggested_citation": (result.get("discrepancy") or {}).get("suggested_citation") if (result.get("discrepancy") or {}).get("kind") in ("external", "name") else None,
        "title": result.get("canonical_title") or citation["case_name"],
        "claim": clean_claim(citation["claimed_holding"], citation["case_name"]),
        "actual_holding": result.get("actual_holding"),
        "reason": reason or STATUS_META[result["status"]]["explain"],
        "quote_note": quote_note,
        "docket": citation.get("docket") if citation.get("docket") != cited else None,   # structured metadata, never part of the claim
        "decided_on": citation.get("decided_on"),
        "url": result.get("canonical_url"),
        "court": result.get("court"),
        "serial_no": citation.get("serial_no"),
        "match_basis": result.get("match_basis"),
        "citation_confirmed": result.get("citation_confirmed"),
        "vendor_citation": is_vendor_citation(citation["reporter"]),
        "match_note": match_note(result["status"], citation["reporter"], result.get("citation_confirmed"),
                                 result.get("match_basis")),
        **_where(location),
        "sources": result.get("sources") or [],
        "is_direct_quote": bool(result.get("is_direct_quote")),
        "source_anchor": result.get("source_anchor"),
        "diff_html": result.get("diff_html"),
        "diff_ops": result.get("diff_ops"),
        "quote_ratio": result.get("quote_ratio"),
        "judgment_holding_snippet": result.get("judgment_holding_snippet"),
        "audit": result.get("audit"),
        "quote_checks": [{k: v for k, v in c.items() if k != "passage"} for c in result.get("quote_checks") or []] or None,
        "evidence": evidence_block(_CLASS[result["status"]], basis=result.get("match_basis"), cited_court=citation["court"],
                                   hit_forum=result.get("court"), source=result.get("canonical_url"),
                                   from_cache=result.get("source") == "CACHE", quotation_accuracy=result.get("quotation_accuracy"),
                                   corroboration=result.get("corroboration")),
    }


def existence_dict(citation: RawCitation, retrieval: Dict, location=None) -> Dict:
    return attach(_existence_dict(citation, retrieval, location))


def _existence_dict(citation: RawCitation, retrieval: Dict, location=None) -> Dict:
    """An existence-only result: the authority exists on IndianKanoon (nothing is said about its proposition)."""
    basis = {"CITATION": "by its citation", "PARTY_NAMES": "by its party names",
             "PARTY_YEAR_FORUM": "by party names, year and forum"}.get(retrieval.get("match_basis") or "", "")
    confirmed = retrieval.get("citation_confirmed")
    status = retrieval.get("status")  # UNVERIFIED_REFERENCE (Semi-Verified Record) when found off IndianKanoon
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


def unresolved_dict(citation: RawCitation, reason_code: str, location=None, variants=None) -> Dict:
    return {**_where(location), "citations_tried": [v["citation"] for v in variants or [] if v.get("citation")], "id": citation["id"], "serial_no": citation.get("serial_no"), "citation": citation["raw_text"],
            "name": citation_label(citation),
            "case_name": citation["case_name"], "reporter": citation["reporter"],
            "claim": clean_claim(citation["claimed_holding"], citation["case_name"]),
            "reason": _reason_text(reason_code)}


def _reason_text(reason_code: str) -> str:
    text = UNRESOLVED_REASONS.get(reason_code, "Error")
    if reason_code == "llm_quota":
        from datetime import datetime, timedelta, timezone
        from src import resilience
        until = max((resilience.daily_limit_until(s) or 0 for s in list(resilience._DAILY_UNTIL)), default=0)
        if until:
            ist = datetime.fromtimestamp(until, timezone(timedelta(hours=5, minutes=30)))
            text += f"; retry after {ist:%H:%M} IST"
    return text


def citation_label(c: RawCitation) -> str:
    return c["case_name"] or c["raw_text"]


def _exists_any(c: RawCitation, cites: List[str], deps: Deps) -> Tuple[str, object]:
    """Existence check of an entity: the first of its citation variants that IndianKanoon (or the web check) confirms."""
    out: Tuple[str, object] = check_existence(c, deps)
    for cite in cites:
        if out[0] == "exists":
            break
        if cite and cite != c["reporter"]:
            out = check_existence(RawCitation(**{**c, "raw_text": cite, "reporter": cite}), deps)  # type: ignore[typeddict-item]
    return out


async def vet_all(citations: List[RawCitation], deps: Deps, emit: Emit, *,
                  concurrency: Optional[int] = None, mode: str = "full", locations: Optional[Dict[str, object]] = None,
                  variants: Optional[Dict[str, List[Dict]]] = None,
                  propositions: Optional[Dict[str, List[Dict]]] = None, follow_on_work: str = "all") -> Tuple[List[Dict], List[Dict]]:
    """Vet every citation under a semaphore; emit progress / citation_resolved / citation_unresolved events.
    Returns (verdict dicts, unresolved dicts). `follow_on_work="audit"`: later treatment only, no Case Assist and no commentary (the golden
    runner re-verifying an authority the product itself suggested: nothing new is suggested about a suggestion)."""
    total = len(citations)
    sem = asyncio.Semaphore(max(1, concurrency or CONCURRENCY))
    started = 0
    verdicts: List[Dict] = []
    unresolved: List[Dict] = []

    ws = _web_search(deps) if mode != "existence_only" and follow_on_work == "all" else None   # commentary needs a search service

    assists: List[asyncio.Task] = []
    follow_on = asyncio.Semaphore(max(1, FOLLOW_ON_CONCURRENCY))
    deadline = asyncio.get_running_loop().time() + FOLLOW_ON_BUDGET_S

    def time_left(limit: float) -> float:
        """Seconds this piece of follow-on work may take: its own limit, capped by what is left of the run's budget (<= 0: do not start)."""
        from src import resilience
        if resilience.daily_limited():
            return 0.0
        return min(limit, deadline - asyncio.get_running_loop().time())

    async def finish_assist(v: Dict) -> None:
        """Case Assist for one card, on a copy; the result reaches the card and the browser together, by event. Never raises, always resolves."""
        work = copy.deepcopy(v)
        with tracing.observation("assist-case", as_type="chain") as obs:
            try:
                async with follow_on:
                    limit = time_left(CASE_ASSIST_TIMEOUT_S)
                    if limit <= 0:
                        raise TimeoutError("run budget spent")
                    await asyncio.wait_for(asyncio.to_thread(case_assist_for, work, deps), limit)
                    mark_unchecked(work)
                    checked = copy.deepcopy(work)   # a check that outlives its limit must never touch the cards already in hand
                    limit = time_left(AUDIT_TIMEOUT_S) if any(c.get("type") == "SCENARIO_B_REPLACEMENT" for c in work.get("case_assist") or []) else 0
                    if limit > 0:
                        try:
                            await asyncio.wait_for(asyncio.to_thread(check_replacements, checked, deps), limit)
                            work = checked
                        except Exception as e:   # not checked in time: the cards stay, each saying its later treatment was not checked
                            obs.update(level="WARNING", status_message=type(e).__name__)
                cards, status, notice = work.get("case_assist") or [], work.get("case_assist_status") or "none", work.get("case_assist_notice")
            except Exception as e:
                cards, status, notice = [], "none", UNAVAILABLE_NOTICE
                obs.update(level="WARNING", status_message=type(e).__name__)
            obs.update(metadata={"status": status, "cards": len(cards)})
        if status != "found":
            cards, status, notice = [], "none", notice or NO_AUTHORITY_NOTICE
        v["case_assist"], v["case_assist_status"] = cards, status
        v.pop("case_assist_notice", None)
        if notice and status == "none":
            v["case_assist_notice"] = notice
        await emit({"type": "case_assist", "id": v["id"], "status": status, "cards": cards, "notice": v.get("case_assist_notice")})

    async def finish_audit(v: Dict, prop: Optional[int] = None) -> None:
        """Later treatment of one card (or of one of its further propositions, `prop`), on a copy; delivered by event. The proposition cache
        is read FIRST, whatever the daily model cap; only a miss tests the cap (`time_left` is 0 while it holds: 'not checked'). A failure or
        timeout leaves no block (never a guess)."""
        target = v if prop is None else v["propositions"][prop]
        work = copy.deepcopy(v) if prop is None else {**copy.deepcopy(v), "claim": target["claim"], "verdict": target["verdict"], "audit": target.get("audit")}
        mid = propcache.model_id(deps.client)
        with tracing.observation("audit-authority", as_type="chain") as obs:
            cached = False
            try:
                block = await asyncio.to_thread(propcache.get_audit, work, mid, deps.db_path)   # checked within 30 days: no queue slot, no calls
                cached = block is not None
                if block is None:
                    async with follow_on:
                        limit = time_left(AUDIT_TIMEOUT_S)
                        block = await asyncio.wait_for(asyncio.to_thread(authority_audit_for, work, deps), limit) if limit > 0 else None
                    if block:
                        await asyncio.to_thread(propcache.put_audit, work, block, mid, deps.db_path)
            except Exception as e:
                block = None
                obs.update(level="WARNING", status_message=type(e).__name__)
            obs.update(metadata={"cache": "hit" if cached else "miss", "status": "done" if block else "unavailable",
                                 "treatment": str((block or {}).get("treatment_status") or "")})
        target["authority_audit"], target["authority_audit_status"] = block, ("done" if block else "unavailable")
        event = {"type": "authority_audit", "id": v["id"], "status": target["authority_audit_status"], "block": block}
        if prop is not None:
            event["proposition"] = prop
        await emit(event)
        if prop is None and block and follow_on_work == "all" and not v.get("case_assist_status") and assist_qualifies(v, deps):
            await finish_assist(v)   # a weakening later treatment: look for a stronger authority for the same proposition

    def judge_propositions(c: RawCitation, v: Dict, retrieval: Optional[Dict]) -> List[Dict]:
        """Each further proposition the brief cites this authority for, judged against the judgment text ALREADY read (one model call each,
        no new lookup, no extra credit). Not judged (verdict None) when no judgment was read: a typo card awaiting counsel, a Semi-Verified
        record, or a fabricated citation."""
        out: List[Dict] = []
        read = v["verdict"] in ("VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED", "MISQUOTED_JUDGMENT") and (
            bool((retrieval or {}).get("snippet")) or bool(v.get("url")))   # a cached lead verdict carries no text: reloaded on demand
        mid = propcache.model_id(deps.client)
        for p in (propositions or {}).get(c["id"]) or []:
            from src.compilation import format_locations
            where = format_locations(p.get("locations") or [])
            entry: Dict[str, Any] = {"claim": clean_claim(p["claim"], c["case_name"]), "brief_locations": where, "verdict": None,
                                     "reason": "Not compared: the judgment text was not read for this authority."}
            if read:
                cp = RawCitation(**{**c, "claimed_holding": p["claim"]})  # type: ignore[typeddict-item]
                stored = propcache.get_verdict(cp, mid, deps.db_path)
                if stored is not None:
                    kind, res = "verdict", {**stored, "citation_id": c["id"], "source": "CACHE"}
                else:
                    if not (retrieval or {}).get("snippet"):
                        retrieval = judgment_of(v, deps)
                    if retrieval is None:
                        out.append(entry)
                        continue
                    kind, res = _verify_one(cp, retrieval, deps)
                    if kind == "verdict":
                        propcache.put_verdict(cp, res, mid, deps.db_path)
                if kind == "verdict":
                    d = verdict_dict(cp, res, where)
                    entry = {k: d.get(k) for k in ("claim", "verdict", "reason", "quote_note", "actual_holding", "audit", "source_anchor",
                                                   "judgment_holding_snippet", "diff_ops", "quote_ratio", "evidence", "analysis")}
                    entry["brief_locations"] = where
                else:
                    entry["reason"] = _reason_text(res)
            out.append(entry)
        return out

    async def one(c: RawCitation) -> None:
        """One authority, as one traced step; its lookup, model calls and follow-on checks nest under it."""
        with tracing.observation("vet-citation"):
            await _one(c)

    async def _one(c: RawCitation) -> None:
        nonlocal started
        async with sem:
            started += 1
            await emit({"type": "progress", "current": started, "total": total, "citation": c["raw_text"],
                        "message": f"Evaluating {citation_label(c)}..."})
            if mode == "existence_only":
                kind, payload = await asyncio.to_thread(_exists_any, c, [v["citation"] for v in (variants or {}).get(c["id"]) or []], deps)
                kind, read = ("verdict" if kind == "exists" else kind), None
            else:
                vs = (variants or {}).get(c["id"]) or []
                kind, payload, read = await asyncio.to_thread(vet_entity, c, [v["citation"] for v in vs], deps)
        if kind == "verdict":
            loc = (locations or {}).get(c["id"])
            v = existence_dict(c, payload, loc) if mode == "existence_only" else verdict_dict(c, payload, loc, (variants or {}).get(c["id"]))
            tracing.note(verdict=str(v["verdict"]), cache="hit" if isinstance(payload, dict) and payload.get("source") == "CACHE" else "miss")
            if mode != "existence_only" and (propositions or {}).get(c["id"]):
                with tracing.observation("judge-propositions", metadata={"propositions": len((propositions or {}).get(c["id"]) or [])}):
                    v["propositions"] = await asyncio.to_thread(judge_propositions, c, v, read)
            if ws is not None and v["verdict"] != "FABRICATED_PRECEDENT":
                try:   # eager commentary links (one search for the case), embedded in the card; never allowed to delay or fail the verdict
                    work = copy.deepcopy(v)   # a worker thread that outlives the timeout must never touch a card that was already sent
                    await asyncio.wait_for(asyncio.to_thread(add_commentary, work, ws), COMMENTARY_TIMEOUT_S)
                    v["analysis"] = work["analysis"]
                except Exception:
                    pass
            v.setdefault("case_assist", [])
            qualifies = mode != "existence_only" and follow_on_work == "all" and assist_qualifies(v, deps)
            audit_ok = mode != "existence_only" and audit_eligible(v, deps)   # even under the daily cap: the cache may answer
            if audit_ok:
                v["authority_audit_status"] = "pending"   # later treatment follows as an `authority_audit` event
                for p in v.get("propositions") or []:
                    if p.get("verdict") in ("VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED"):
                        p["authority_audit_status"] = "pending"   # each further proposition: its own event, with its index
            if qualifies:
                v["case_assist_status"] = "pending"   # the cards follow as a `case_assist` event; the browser shows a skeleton meanwhile
            verdicts.append(v)
            await emit({"type": "citation_resolved", "data": v})
            if qualifies:
                assists.append(asyncio.create_task(finish_assist(v)))
            if audit_ok:
                assists.append(asyncio.create_task(finish_audit(v)))
                for i, p in enumerate(v.get("propositions") or []):
                    if p.get("authority_audit_status") == "pending":
                        assists.append(asyncio.create_task(finish_audit(v, i)))
        else:
            tracing.note(status="unresolved", reason_code=str(payload))
            u = unresolved_dict(c, payload, (locations or {}).get(c["id"]), (variants or {}).get(c["id"]))
            unresolved.append(u)
            await emit({"type": "citation_unresolved", **u})

    await asyncio.gather(*(one(c) for c in citations))
    await asyncio.gather(*assists)   # `completed` is never sent before the last card has its resolution
    return verdicts, unresolved
