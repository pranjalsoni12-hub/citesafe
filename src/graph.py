"""LangGraph state machine for the CiteSafe audit pipeline (ARCHITECTURE.md §1).

Every citation resolves to one of three verdicts (Verified Good Law, Misquoted Judgment, Fabricated
Precedent) or, if a dependency keeps failing after retries, lands in `unresolved` with NO verdict so
the UI can offer a retry instead of an ambiguous review bucket.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from langgraph.graph import END, START, StateGraph

from src import cachecheck, db, evidence, fallback, pivot, propcache, tracing, vetcache
from src import retriever as _retriever
from src.extractor import extract_citations_with_fallback
from src.llm import model_name, provider_name
from src.resilience import APIUnavailable
from src.extractor import extract_sections, sanitize_case_name, structural_problem
from src.extractor import citation_year_value, is_reported_format
from src.fuzzy import has_name_typo
from src.retriever import SearchUnavailable, build_citation_query, citation_in_text, citation_variants, exact_citation, fetch_doc_text, retrieve_canonical
from src.types import AuditState, RawCitation, RetrievalResult, VerificationResult
from src.verifier import citation_year, tests_proposition, unvouched_result, title_matches, verify_citation, year_plausible, zero_hit_result

SCORE_WEIGHTS = {
    "VERIFIED_GOOD_LAW": 1.0,
    "UNVERIFIED_REFERENCE": 0.5,
    "RATIO_UNCONFIRMED": 0.5,   # a genuine citation whose asserted proposition was not located: half credit
    "MISQUOTED_JUDGMENT": 0.25,
    "FABRICATED_PRECEDENT": 0.0,
}
_CACHEABLE = {"VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED"}  # the case exists; fabricated is never cached
MIN_CACHED_TEXT = 2_000     # a cached text shorter than this is a search snippet, not a judgment
MAX_CACHED_TEXT = 500_000   # longer judgments are not cached whole (they are refetched per claim)


@dataclass
class Deps:
    search_fn: Optional[Callable] = None
    client: object = None
    db_path: object = None
    doc_fn: Optional[Callable] = None  # url -> full judgment text (default: IndianKanoon doc API)
    web_search_fn: Optional[Callable] = None  # raw web search for the fallback (default: DuckDuckGo in production)
    citedby_fn: Optional[Callable] = None  # IndianKanoon search with publish dates, for the Authority Auditor (default: the live API)
    use_proposition_cache: bool = True  # False: the eval harness measures the model, never a replayed verdict (Streamlit path only)


def compute_audit_score(verified: List[VerificationResult]) -> float:
    """Mean verdict weight x 100 over resolved citations. No resolved citations -> 100.0."""
    if not verified:
        return 100.0
    total = sum(SCORE_WEIGHTS[v["status"]] for v in verified)
    return round(100.0 * total / len(verified), 1)


def _cacheable_text(retrieval: Optional[dict], verdict: dict) -> Optional[str]:
    text = (retrieval or {}).get("snippet") or verdict["retrieved_text"]
    return text if text and len(text) <= MAX_CACHED_TEXT else None


def concurrency() -> int:
    """Citations vetted at once (CITESAFE_CONCURRENCY, default 4, 1-8)."""
    try:
        return max(1, min(8, int(os.environ.get("CITESAFE_CONCURRENCY", "4"))))
    except ValueError:
        return 4


def _pmap(fn, items):
    """Order-preserving map; threads only when there is something to overlap."""
    n = min(concurrency(), len(items))
    if n <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(tracing.attach(fn), items))   # a pool thread does not inherit the trace context: carry it over


def verdict_key(citation: RawCitation, client) -> str:
    return vetcache.make_key(citation, f"{provider_name(client)}:{model_name(client=client)}")


def _cached_retrieval(c: RawCitation, deps: Deps) -> Optional[RetrievalResult]:
    """The SQLite judgment-text cache entry for this case, if it holds a real judgment."""
    if not c["case_name"]:
        return None
    can_fetch = deps.doc_fn is not None or bool(_retriever.get_ik_token())
    key = db.make_cache_key(c["case_name"], c["reporter"])
    row = db.get_precedent(key, deps.db_path)
    if row is not None and not cachecheck.entry_ok(c["case_name"], c["reporter"], row["canonical_title"], row.get("docsource"), c["court"]):
        cachecheck.note_rejection(f"precedent cache: {row['canonical_title']!r} fails the gates for {c['reporter']}")
        db.delete_precedent(key, deps.db_path)   # an old mistake must not outlive a rule change
        return None
    if row is not None and can_fetch and len(row["holding_summary"] or "") < MIN_CACHED_TEXT:
        return None  # snippet-only entry: refetch the real judgment (persisting then overwrites it)
    if row is None:
        return None
    return RetrievalResult(
        found=True, canonical_url=row["canonical_url"], canonical_title=row["canonical_title"],
        snippet=row["holding_summary"], docsource=None, query_used="cache", relaxed=False, hit_count=1,
        match_basis=None, citation_confirmed=None)


_DOC_ID = re.compile(r"/doc/(\d+)")


def _alias_get(c: RawCitation, deps: Deps) -> Optional[dict]:
    if not c["reporter"]:
        return None
    try:
        alias = db.get_alias(c["reporter"], deps.db_path)
        if alias and alias["kind"] == "KANOON" and not cachecheck.entry_ok(
                c["case_name"], c["reporter"], alias["title"], alias.get("docsource"), c["court"]):
            cachecheck.note_rejection(f"alias cache: {alias['title']!r} fails the gates for {c['reporter']}")
            db.delete_alias(c["reporter"], deps.db_path)
            return None
        return alias
    except Exception:
        return None


def _alias_put(c: RawCitation, kind: str, deps: Deps, **fields) -> None:
    if not c["reporter"]:
        return
    try:
        db.put_alias(c["reporter"], kind, case_name=c["case_name"] or None, db_path=deps.db_path, **fields)
    except Exception:
        pass


def _doc_id(url: Optional[str]) -> Optional[str]:
    m = _DOC_ID.search(url or "")
    return m.group(1) if m else None


def _unindexed_result(c: RawCitation, kind: str, info: dict, source: str = "LIVE_SCRAPE") -> VerificationResult:
    """Semi-Verified Record (UNVERIFIED_REFERENCE): the case was found, but not as a judgment text we can read."""
    return VerificationResult(
        citation_id=c["id"], status="UNVERIFIED_REFERENCE", confidence=0.5, canonical_title=info.get("title") or c["case_name"] or None,
        canonical_url=info.get("source_url"), retrieved_text=None, discrepancy_notes=info.get("note"),
        evidence_quote=None, actual_holding=None, source=source, court=info.get("domain"),
        match_basis=None, citation_confirmed=None, corroboration=info.get("corroboration"))


def _web_search(deps: Deps):
    """The fallback's web search: injected, else Serper when a key is set, else None (the check cannot run).
    Never the network when tests inject search_fn."""
    if deps.web_search_fn is not None:
        return deps.web_search_fn
    if deps.search_fn is not None:
        return None
    return _retriever.web_search if _retriever.web_search_configured() else None


def _vendor_only(reporter: Optional[str]) -> bool:
    variants = citation_variants(reporter)
    return bool(variants) and not exact_citation(reporter)


def _clean(c: RawCitation) -> RawCitation:
    """The one place a case name is validated before any search: a sentence never becomes a query."""
    name = sanitize_case_name(c["case_name"])
    return c if name == c["case_name"] else RawCitation(**{**c, "case_name": name})  # type: ignore[typeddict-item]


def core_phrase(claim: str) -> Optional[str]:
    """Two adjacent subject words of the claim ('revenue expenditure'), else its first subject word: the last-tier search phrase when the claim
    names no section."""
    from src.verifier import distinctive_terms
    terms = set(distinctive_terms(claim or ""))
    words = re.findall(r"[a-z]+", (claim or "").lower())
    pair = next((f"{a} {b}" for a, b in zip(words, words[1:]) if a in terms and b in terms), None)
    return pair or next(iter(distinctive_terms(claim or "")), None)


def _retrieve_one(c: RawCitation, deps: Deps) -> Tuple[str, object, bool]:
    """The lookup of one citation, as one traced step (which tier found it, or that nothing did; never the names searched)."""
    with tracing.observation("retrieve-judgment", as_type="retriever") as obs:
        kind, payload, relaxed = _retrieve_one_untraced(c, deps)
        if kind == "retrieval":
            obs.update(metadata={"found": True, "tier": str((payload or {}).get("match_basis") or "unknown")})
        elif kind == "verdict":
            obs.update(metadata={"found": False, "status": str(payload.get("status") or "")})
        else:
            obs.update(metadata={"found": False, "reason_code": str(payload)})
        return kind, payload, relaxed


def _retrieve_one_untraced(c: RawCitation, deps: Deps) -> Tuple[str, object, bool]:
    """(kind, payload, relaxed): ('verdict', zero-hit result) | ('retrieval', RetrievalResult) |
    ('unresolved', reason); `relaxed` = the party-name query was needed.

    Never raises: one citation's failure must not take the others down."""
    c = _clean(c)
    name = c["case_name"]
    decided = c.get("decided_on")
    year = int(decided[:4]) if decided else citation_year(c)   # the decision year stated in the brief beats the volume year
    lookup = {"docket": c.get("docket"), "decided_on": decided, "phrase": None if extract_sections(c["claimed_holding"]) else core_phrase(c["claimed_holding"])}
    def _forum_ok(h: dict) -> bool:
        return evidence.forum_plausible(c["court"], c["reporter"], h.get("docsource"))   # the forum comes from docsource only: party names say "Commission", "Board"...

    accept = ((lambda h, n=name: title_matches(n, h["title"]) and year_plausible(h["title"], year) and _forum_ok(h))
              if name else (lambda h: _forum_ok(h)))
    alias = _alias_get(c, deps)
    # An AUTHENTIC / UNVERIFIED alias is only a lead: it never stops the IndianKanoon waterfall (a real judgment found
    # there replaces it); it merely saves the web fallback when IndianKanoon finds nothing.
    lead = alias if alias and alias["kind"] in ("AUTHENTIC", "UNVERIFIED") else None
    try:
        if alias and alias["kind"] == "KANOON" and alias["kanoon_doc_id"]:
            r = _retriever._result("alias", False, [{
                "url": f"https://indiankanoon.org/doc/{alias['kanoon_doc_id']}/", "title": alias["title"] or "",
                "snippet": "", "docsource": None}], "CITATION")
        else:
            r = retrieve_canonical(name, c["reporter"], deps.search_fn, accept=accept, year=year, court=c["court"],
                                   sections=extract_sections(c["claimed_holding"]), **lookup)
        ws = _web_search(deps)
        # An injected search world is closed (nothing else to ask); otherwise the web check runs only if configured.
        web_ran = ws is not None or deps.search_fn is not None
        mention, pair = None, None   # a court order on IndianKanoon that cites this authority (set by the pivot)
        if not r["found"] and citation_variants(c["reporter"]):
            # Citing-document pivot: the orders that cite this authority print its real parties; look the judgment up by them.
            try:
                citing = pivot.find_citing_orders(c["reporter"], deps.search_fn or _retriever.default_search,
                                                  deps.doc_fn or fetch_doc_text)
            except APIUnavailable:
                citing = []
            pair = pivot.top_pair(citing)
            if pair and name and not (title_matches(name, pair) and title_matches(pair, name)):
                mention = {"title": name, "source_url": citing[0]["url"], "domain": citing[0].get("docsource"),
                           "corroboration": pivot.corroboration(citing, pair),
                           "note": f"The orders citing {c['reporter']} show it as {pair}, not {name}. Check which case this "
                                   "citation belongs to before you rely on it."}
            elif pair:
                pvt = lambda h, n=pair: (title_matches(n, h["title"]) and year_plausible(h["title"], year) and _forum_ok(h))  # noqa: E731
                r2 = retrieve_canonical(pair, None, deps.search_fn, accept=pvt, year=year, court=c["court"],
                                        sections=extract_sections(c["claimed_holding"]))
                if r2["found"]:
                    r = {**r2, "match_basis": "PARTY_YEAR_FORUM", "relaxed": True}
            if not r["found"] and citing and mention is None:
                cor = pivot.corroboration(citing, pair)
                mention = {"title": name or pair or cor["order_title"], "source_url": cor["url"], "domain": cor["court"],
                           "corroboration": cor, "note": evidence.judicial_mention_note(cor)}
        if not r["found"] and ws is not None and (c["reporter"] or name) and not lead:   # a fresh lead already spent this web call
            # Direct document lookup: the web names the IndianKanoon document, the IK API fetches it, its own text must vouch for it.
            try:
                doc_hit = fallback.resolve_kanoon_doc(name, c["reporter"], year, c["court"], ws, deps.doc_fn or fetch_doc_text)
            except APIUnavailable:
                doc_hit = None
            if doc_hit:
                r = {**_retriever._result("web-named document", True, [doc_hit], "PARTY_YEAR_FORUM"), "relaxed": True}
        if not r["found"] and c["reporter"] and ws is not None and _vendor_only(c["reporter"]) and (mention is None or not pair):
            # Tier 2 for a proprietary citation: ask the web which case it is, then look THAT case up on IndianKanoon
            resolved = fallback.resolve_vendor_parties(c["reporter"], ws)
            if resolved:
                if name and not (title_matches(name, resolved["name"]) and title_matches(resolved["name"], name)):
                    return "verdict", _unindexed_result(c, "UNVERIFIED", {
                        "title": name, "source_url": resolved["source_url"], "domain": fallback.domain_of(resolved["source_url"] or ""),
                        "note": f"The web shows {c['reporter']} as {resolved['name']}, not {name}. Check which case this citation "
                                "belongs to before you rely on it."}), False
                rname = resolved["name"]
                racc = lambda h, n=rname: (title_matches(n, h["title"]) and year_plausible(h["title"], year) and _forum_ok(h))  # noqa: E731
                r2 = retrieve_canonical(rname, None, deps.search_fn, accept=racc, year=year, court=c["court"],
                                        sections=extract_sections(c["claimed_holding"]))
                if r2["found"]:
                    r = {**r2, "match_basis": "PARTY_YEAR_FORUM", "relaxed": True}
        if not r["found"] and lead and (lead["kind"] == "AUTHENTIC" or not mention):
            return "verdict", _unindexed_result(c, lead["kind"], {
                "title": lead["title"], "source_url": lead["source_url"], "domain": fallback.domain_of(lead["source_url"] or ""),
                "note": fallback.OFFICIAL_NOTE if lead["kind"] == "AUTHENTIC"
                else fallback.unverified_note(lead["source_url"] or "")}, source="CACHE"), False
        if not r["found"] and (c["reporter"] or name):
            if ws is not None:  # self-healing: court portals and legal digests, before anyone says Fabricated
                try:
                    found = fallback.resolve(name, c["reporter"], year, ws, deps.search_fn or _retriever.default_search,
                                             accept=accept)
                except SearchUnavailable:
                    raise
                except Exception:
                    found = None
                if found:
                    kind, info = found
                    if kind == "kanoon":
                        r = _retriever._result("fallback search", True, [info], "PARTY_NAMES")
                    elif kind == "unverified" and mention:   # a court order that cites it beats a web page that does
                        pass
                    else:
                        _alias_put(c, kind.upper(), deps, source_url=info["source_url"], title=info["title"])
                        return "verdict", _unindexed_result(c, kind, info), True
        if not r["found"] and mention:
            _alias_put(c, "UNVERIFIED", deps, source_url=mention["source_url"], title=mention["title"])
            return "verdict", _unindexed_result(c, "UNVERIFIED", mention), True
    except SearchUnavailable:  # an outage is not evidence the case doesn't exist
        return "unresolved", "lookup", False
    except Exception:
        return "unresolved", "error", False
    if r["found"] and r["query_used"] != "alias":
        _alias_put(c, "KANOON", deps, kanoon_doc_id=_doc_id(r["canonical_url"]), title=r["canonical_title"],
                   source_url=r["canonical_url"], docsource=r.get("docsource"))
    if not r["found"]:
        tried = r["query_used"].count(" | ") + 1
        problem = structural_problem(c["reporter"])
        # Fabricated only when IndianKanoon AND the web check both found nothing (evidence.decide_missing); if the web
        # check could not run, or there is no citation at all, the person is asked to check it instead.
        variants = citation_variants(c["reporter"])   # docket numbers and the like are no reporter citation at all
        kind = "open" if exact_citation(c["reporter"]) else ("vendor" if variants else "none")
        if evidence.decide_missing(web_ran, kind, bool(problem)) == evidence.NOT_CONFIRMED:
            return "unresolved", "not_confirmed", r["relaxed"]
        note = (f"No matching judgment found on IndianKanoon, court portals or legal digests (searched {tried} way"
                f"{'s' if tried != 1 else ''}: citation, party names with acronyms expanded, party + section + forum, "
                "and a web search restricted to court and legal-reporter sites)."
                + (f" The citation itself is not valid: {problem}." if problem else ""))
        return "verdict", zero_hit_result(c, note), r["relaxed"]
    fetch = deps.doc_fn or fetch_doc_text
    try:  # richer evidence than the search snippet
        text = fetch(r["canonical_url"])
    except APIUnavailable:  # API configured but failing: don't judge on a title-only snippet
        return "unresolved", "lookup", r["relaxed"]
    except Exception:
        text = None
    if text:
        confirmed = citation_in_text(c["reporter"], text)
        if confirmed is False:  # the header lists this reporter with another number: maybe a sibling order
            for alt in (r.get("alternatives") or [])[:2]:
                try:
                    alt_text = fetch(alt["url"])
                except Exception:
                    continue
                alt_confirmed = citation_in_text(c["reporter"], alt_text) if alt_text else None
                if alt_text and alt_confirmed is not False:  # this one is not contradicted: it is the cited judgment
                    r = {**r, "canonical_url": alt["url"], "canonical_title": alt["title"], "docsource": alt.get("docsource")}
                    text, confirmed = alt_text, alt_confirmed
                    break
        if confirmed is None and r.get("match_basis") != "CITATION" and citation_variants(c["reporter"]):
            # Found by party names, and this document's header says nothing about the cited reporter: a sibling order of the
            # same parties may be the reported judgment (Classic Motors: an arbitration order vs the suit judgment).
            # Prefer an alternative whose header lists the citation, or a near-miss of it (a typo to suggest).
            best = None
            pool = list(r.get("alternatives") or [])
            try:   # the date-windowed search can miss the reported judgment: ask once more by party names alone
                more = _retriever.parse_results((deps.search_fn or _retriever.default_search)(_retriever.build_relaxed_query(name))) if name else []
            except Exception:
                more = []
            seen = {x["url"].rstrip("/") for x in pool} | {r["canonical_url"].rstrip("/")}
            pool += [h for h in more if h["url"].rstrip("/") not in seen and accept(h)]
            for alt in pool[:5]:
                try:
                    alt_text = fetch(alt["url"])
                except Exception:
                    continue
                alt_confirmed = citation_in_text(c["reporter"], alt_text) if alt_text else None
                near = alt_confirmed is False and registry_citation(citation_variants(c["reporter"]), alt_text) is not None
                if alt_confirmed is True or near:
                    best = (alt, alt_text, alt_confirmed)
                    if alt_confirmed is True:
                        break
            if best:
                alt, text, confirmed = best
                r = {**r, "canonical_url": alt["url"], "canonical_title": alt["title"], "docsource": alt.get("docsource")}
        if confirmed is None and c.get("docket") and _retriever.docket_in_text(c["docket"], text):
            r = {**r, "match_basis": "DOCKET"}   # the judgment's own header carries the case number the brief cites
        r = {**r, "snippet": text, "citation_confirmed": confirmed}
    return "retrieval", r, r["relaxed"]


def _verify_one(c: RawCitation, r: RetrievalResult, deps: Deps, test_proposition: bool = True) -> Tuple[str, object]:
    """The proposition check of one citation, as one traced step; its model calls nest under it."""
    with tracing.observation("verify-proposition") as obs:
        kind, payload = _verify_one_untraced(c, r, deps, test_proposition)
        obs.update(metadata={"status": payload["status"]} if kind == "verdict" else {"reason_code": str(payload)})
        return kind, payload


def _verify_one_untraced(c: RawCitation, r: RetrievalResult, deps: Deps, test_proposition: bool = True) -> Tuple[str, object]:
    """('verdict', VerificationResult) | ('unresolved', reason). Never raises."""
    source = "CACHE" if r["query_used"] in ("cache", "alias") else "LIVE_SCRAPE"
    try:
        return "verdict", verify_citation(c, r, deps.client, source=source, test_proposition=test_proposition)
    except APIUnavailable as e:  # the LLM kept failing: no verdict, offer a retry (after the provider's daily cap lifts, when that is why)
        return "unresolved", ("llm_quota" if getattr(e, "daily_limit", False) else "llm")
    except Exception:
        return "unresolved", "error"


def _persist(c: RawCitation, v: VerificationResult, retrieval: Optional[dict], deps: Deps) -> None:
    """Remember a fresh Verified/Misquoted verdict: judgment text in SQLite, verdict in memory."""
    if v["source"] != "LIVE_SCRAPE" or v["status"] not in _CACHEABLE:
        return
    vetcache.put(verdict_key(c, deps.client), v)
    if v["canonical_url"] and c["case_name"]:
        db.insert_precedent(
            c["case_name"], c["reporter"], canonical_title=v["canonical_title"],
            canonical_url=v["canonical_url"], holding_summary=_cacheable_text(retrieval, v),
            is_good_law=True, db_path=deps.db_path, docsource=v.get("court"))


def check_existence(c: RawCitation, deps: Deps) -> Tuple[str, object]:
    """Existence check only (no LLM): ('exists', RetrievalResult) | ('unresolved', reason). A zero-hit is reported
    as 'not_confirmed' (never as a verdict) because without a proposition there is nothing to be Fabricated or
    Misquoted against. Never raises."""
    try:
        cached = _cached_retrieval(c, deps)
        kind, payload = "retrieval", cached
        if cached is None or not cached.get("canonical_url"):
            kind, payload, _ = _retrieve_one(c, deps)
        if kind == "retrieval":
            gated = unvouched_result(c, payload)
            if gated is not None:   # a tribunal order / later order is a lead, not confirmation
                return "exists", {"found": True, "canonical_url": gated["canonical_url"], "canonical_title": gated["canonical_title"],
                                  "match_basis": None, "citation_confirmed": None, "docsource": gated["court"],
                                  "status": "UNVERIFIED_REFERENCE", "note": gated["discrepancy_notes"]}
            return "exists", payload
        if kind == "verdict":
            if payload["status"] == "UNVERIFIED_REFERENCE":
                return "exists", {"found": True, "canonical_url": payload["canonical_url"],
                                  "canonical_title": payload["canonical_title"], "match_basis": None,
                                  "citation_confirmed": None, "docsource": payload["court"],
                                  "status": payload["status"], "note": payload["discrepancy_notes"]}
            return "unresolved", "not_confirmed"
        return "unresolved", payload
    except Exception:
        return "unresolved", "error"


def registry_citation(brief_cites: List[str], text: Optional[str], head_chars: int = 6000) -> Optional[Tuple[str, bool]]:
    """(citation, known): the court record's own citation when it is a near-miss of what the brief cites (same reporter,
    one number off), read from the judgment's header. `known` = it is one of the brief's own variants (the brief also
    cites it correctly elsewhere). None when the header offers no such sibling."""
    from src.entities import near_citations
    from src.extractor import extract_with_offsets
    if not text or len(text) < 2000:
        return None
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())  # noqa: E731
    own = {norm(b) for b in brief_cites}
    found = None
    for hit, _, _ in extract_with_offsets(text[:head_chars]):
        raw = re.sub(r"(?<=\d)(?=\()|(?<=\))(?=[A-Za-z])|(?<=[A-Za-z])(?=\d)", " ", hit["raw_text"])   # '65(1997)DLT166' -> '65 (1997) DLT 166'
        if norm(raw) in own:
            found = found or (raw, True)
        elif any(near_citations(raw, b) for b in brief_cites):
            return raw, False
    return found if len(own) > 1 else None


def fuzzy_suggestion(c: RawCitation, deps: Deps) -> Optional[dict]:
    """A typo payload ({registry, known, name_only, retrieval, suggested_name}) when a judgment has fuzzily the same parties (Levenshtein-style
    ratio >= 0.80 on every distinctive word of BOTH sides) AND its own header prints the cited citation (a misspelt name: `name_only`) or a
    near-miss of it (one number off). Candidates come from the exact citation string, from each party name searched on its own in a window of
    years (a misspelt side cannot spoil the other one) and from reporter + page + year. Anything weaker is None: the card stays Fabricated,
    never a guess. Reads no cache. Never raises."""
    from src.entities import near_citations
    from src.fuzzy import clean_hit_title, parties_match
    from src.retriever import split_parties, strip_corporate
    try:
        c = _clean(c)
        cite = (citation_variants(c["reporter"]) or [None])[0]
        year = citation_year(c)
        if not cite or not c["case_name"] or not year:
            return None
        series = " ".join(w.upper() for w in re.findall(r"[A-Za-z]{2,}", re.sub(r"\([A-Za-z]{2,6}\)\s*$", "", cite)))
        numbers = [n for n in re.findall(r"\d+", cite) if int(n) != year]
        if not series or not numbers:
            return None
        search = deps.search_fn or _retriever.default_search
        fetch = deps.doc_fn or fetch_doc_text
        queries = [build_citation_query(cite)]
        queries += [f"{strip_corporate(side)} fromdate:1-1-{year - 3} todate:31-12-{year}" for side in split_parties(c["case_name"])]
        queries.append(f"{series} {numbers[-1]} {year}")
        pool: List[dict] = []
        for q in queries:
            try:
                pool += [h for h in _retriever.parse_results(search(q)) if h["url"] not in {x["url"] for x in pool}]
            except SearchUnavailable:
                continue
        for hit in [h for h in pool if parties_match(c["case_name"], h["title"]) and year_plausible(h["title"], year)][:3]:
            try:
                text = fetch(hit["url"])
            except Exception:
                continue
            if not text:
                continue
            reg = registry_citation([cite], text)
            if reg is None and citation_in_text(c["reporter"], text) is True:
                reg = (cite, True)
            if reg is None or not (reg[0] == cite or near_citations(reg[0], cite)):
                continue
            name_only = re.sub(r"\W", "", reg[0].lower()) == re.sub(r"\W", "", cite.lower())
            r = {**_retriever._result(queries[0], True, [hit], "PARTY_YEAR_FORUM"), "snippet": text, "citation_confirmed": name_only}
            return {"registry": reg[0], "known": False, "name_only": name_only, "retrieval": r,
                    "suggested_name": clean_hit_title(fallback.clean_title(hit["title"], c["case_name"]))}
    except Exception:
        return None
    return None


def _vet_citation(c: RawCitation, deps: Deps, *, fresh: bool = False,
                  brief_cites: Optional[List[str]] = None) -> Tuple[str, object, Optional[dict]]:
    """Whole pipeline for ONE citation: ('verdict', VerificationResult, retrieval) or
    ('unresolved', reason, None). `fresh` skips the in-memory verdict cache (a human asked to re-verify).
    Never raises."""
    try:
        tested = fresh or tests_proposition(c)
        if not fresh:
            hit = vetcache.get(verdict_key(c, deps.client))
            if hit is not None:
                return "verdict", {**hit, "citation_id": c["id"], "source": "CACHE"}, None
            stored = propcache.get_verdict(c, propcache.model_id(deps.client), deps.db_path, tested=tested)
            if stored is not None:   # the same proposition for the same judgment, judged within 30 days: no lookup, no model call
                vetcache.put(verdict_key(c, deps.client), stored)
                return "verdict", {**stored, "citation_id": c["id"], "source": "CACHE"}, None
        retrieval = _cached_retrieval(c, deps)
        if retrieval is None:
            kind, payload, _ = _retrieve_one(c, deps)
            if kind == "verdict" and payload["status"] == "FABRICATED_PRECEDENT" and brief_cites is not None:
                suggestion = fuzzy_suggestion(c, deps)   # nothing found as written: maybe a misspelt name and a wrong volume
                if suggestion:
                    return "typo", suggestion, suggestion["retrieval"]
            if kind != "retrieval":
                return kind, payload, None
            retrieval = payload
        if brief_cites is not None and retrieval.get("citation_confirmed") is False:
            # the judgment's header lists this reporter under another number: a typo in the brief, not a different case
            registry = registry_citation(brief_cites, retrieval.get("snippet"))
            if registry:
                return "typo", {"registry": registry[0], "known": registry[1], "retrieval": retrieval}, retrieval
        kind, payload = _verify_one(c, retrieval, deps, test_proposition=tested)
        if kind == "verdict":
            if payload["status"] == "UNVERIFIED_REFERENCE":   # the gate refused the document: forget it everywhere
                cachecheck.note_rejection(f"gate: {retrieval.get('canonical_title')!r} is not the cited judgment")
                if c["reporter"]:
                    db.delete_alias(c["reporter"], deps.db_path)
                if c["case_name"]:
                    db.delete_precedent(db.make_cache_key(c["case_name"], c["reporter"]), deps.db_path)
                propcache.delete_citation(c, deps.db_path)
                _alias_put(c, "UNVERIFIED", deps, source_url=payload["canonical_url"], title=c["case_name"] or None)
            else:
                _persist(c, payload, retrieval, deps)
                propcache.put_verdict(c, payload, propcache.model_id(deps.client), deps.db_path, tested=tested)
            return "verdict", payload, retrieval
        return kind, payload, None
    except Exception:
        return "unresolved", "error", None


def vet_citation(c: RawCitation, deps: Deps, *, fresh: bool = False,
                 brief_cites: Optional[List[str]] = None) -> Tuple[str, object, Optional[dict]]:
    """_vet_citation, plus: a Semi-Verified Record lists the recognised legal databases that also carry the case."""
    kind, payload, retrieval = _vet_citation(c, deps, fresh=fresh, brief_cites=brief_cites)
    if kind == "verdict" and payload["status"] == "UNVERIFIED_REFERENCE" and not payload.get("sources"):
        ws = _web_search(deps)
        if ws is not None:
            try:
                payload = {**payload, "sources": fallback.external_sources(c["case_name"], c["reporter"], ws)}
            except Exception:   # an outage or a bad page only means no list
                pass
    return kind, payload, retrieval


def verify_original(c: RawCitation, deps: Deps, *, registry: Optional[str] = None,
                    court: Optional[str] = None) -> Tuple[str, object, Optional[dict]]:
    """Counsel kept the citation as written. Verbatim lookup of THAT string only: IndianKanoon's exact-citation query (a hit
    must carry the cited string in its own header), then the domain-restricted web check by the citation string. No party-name
    relaxation and no registry suggestion. A hit is audited as normal; nothing found anywhere is Fabricated Precedent (the
    standing rule: both checks ran); if the web check could not run the answer is 'could not confirm'. Never raises."""
    try:
        c = _clean(c)
        variants = citation_variants(c["reporter"])
        if not variants:
            return "unresolved", "not_confirmed", None
        cite = variants[0]
        year = citation_year(c)
        search = deps.search_fn or _retriever.default_search
        fetch = deps.doc_fn or fetch_doc_text
        q = build_citation_query(cite)
        accept = (lambda h: title_matches(c["case_name"], h["title"]) and year_plausible(h["title"], year)) if c["case_name"] else (lambda h: True)
        for hit in [h for h in _retriever.parse_results(search(q)) if accept(h)][:3]:
            try:
                text = fetch(hit["url"])
            except APIUnavailable:
                return "unresolved", "lookup", None
            except Exception:
                text = None
            if text and citation_in_text(c["reporter"], text) is True:   # the judgment's own header carries the cited string
                r = {**_retriever._result(q, False, [hit], "CITATION"), "snippet": text, "citation_confirmed": True}
                kind, payload = _verify_one(c, r, deps, test_proposition=True)
                return kind, payload, (r if kind == "verdict" else None)
        ws = _web_search(deps)
        web_ran = ws is not None or deps.search_fn is not None
        if ws is not None:
            from src import fallback as _fb
            party = _retriever.private_party(c["case_name"]) if c["case_name"] else ""
            res = ws(f'"{cite}"' + (f' "{party}"' if party else "")) or []
            for r in res:
                blob = f"{r.get('title') or ''} {r.get('body') or r.get('snippet') or ''}"
                if re.sub(r"\W", "", cite.lower()) in re.sub(r"\W", "", blob.lower()) and (
                        not c["case_name"] or title_matches(c["case_name"], blob[:400])):
                    url = r.get("href") or r.get("url") or ""
                    return "verdict", _unindexed_result(c, "UNVERIFIED", {
                        "title": c["case_name"], "source_url": url, "domain": _fb.domain_of(url),
                        "note": _fb.unverified_note(url)}), None
        if evidence.decide_missing(web_ran, "vendor" if _vendor_only(c["reporter"]) else "open", bool(structural_problem(c["reporter"]))) == evidence.NOT_CONFIRMED:
            return "unresolved", "not_confirmed", None
        note = f"Counsel chose to verify original citation {cite}; no official reported decision found."
        if registry:
            note += f" Court records locate this case as {registry}" + (f" ({court})" if court else "") + "; that suggestion was not taken."
        v = zero_hit_result(c, note)
        return "verdict", {**v, "discrepancy": {"kind": "declined", "cited": cite, "court_records": registry, "court": court},
                           "resolved_citation": cite}, None
    except SearchUnavailable:
        return "unresolved", "lookup", None
    except Exception:
        return "unresolved", "error", None


def _rank(kind: str, payload: object) -> int:
    """How well one citation variant resolved: 0 exact, 1 found but not by its citation, 2 nothing found, 3 lookup failed."""
    if kind != "verdict":
        return 3
    if payload["status"] == "FABRICATED_PRECEDENT":
        return 2
    if payload["status"] == "UNVERIFIED_REFERENCE":
        return 1
    return 0 if (payload.get("match_basis") == "CITATION" or payload.get("citation_confirmed") is True) else 1


def _name_notice(cited_name: str, suggested: str, cite: str) -> dict:
    """A misspelt party name with a correct citation: the card keeps its real verdict (audited under the court's spelling); counsel is told."""
    return {"kind": "name", "cited": cite, "cited_name": cited_name, "suggested_case_name": suggested,
            "suggested_citation": f"{suggested}, {cite}"}


def vet_entity(c: RawCitation, cites: Optional[List[str]], deps: Deps, *,
               fresh: bool = False) -> Tuple[str, object, Optional[dict]]:
    """Vet ONE entity cited under one or more citation strings (a typo in one place of the brief, the right string in
    another). Variants are tried until one resolves exactly; that judgment is audited and the others are reported as
    an Internal Discrepancy (scenario A, no extra card, no extra credit). When the court record shows the same case
    under a near-miss citation (scenario B) the proposition is NOT audited: the verdict is a Semi-Verified Record
    carrying the suggested citation, for the advocate to accept. Never raises."""
    cites = [x for x in dict.fromkeys(cites or []) if x]
    if not cites:
        return vet_citation(c, deps, fresh=fresh)
    best: Optional[Tuple[int, str, object, Optional[dict], str]] = None
    external: Optional[Tuple[str, dict]] = None
    for cite in cites:
        if not is_reported_format(cite) and c.get("docket"):   # an unreported case number: no reporter, and its year is the filing year
            cc = RawCitation(**{**c, "raw_text": cite, "reporter": None})  # type: ignore[typeddict-item]
        else:
            cc = RawCitation(**{**c, "raw_text": cite, "reporter": cite, "year": citation_year_value(cite) or c["year"]})  # type: ignore[typeddict-item]
        kind, payload, retrieval = vet_citation(cc, deps, fresh=fresh, brief_cites=cites)
        if kind == "typo" and payload.get("name_only"):
            # the citation is right, the party names are misspelt: audit under the court's spelling, keep a non-gating notice
            fixed = RawCitation(**{**cc, "case_name": payload["suggested_name"]})  # type: ignore[typeddict-item]
            kind, payload, retrieval = vet_citation(fixed, deps, fresh=fresh)
            if kind == "verdict" and payload["status"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED"):
                payload = {**payload, "discrepancy": _name_notice(c["case_name"], fixed["case_name"], cite)}
        if kind == "typo":
            if external is None and not payload.get("known"):
                external = (cite, payload)
            continue
        rank = _rank(kind, payload)
        if best is None or rank < best[0]:
            best = (rank, kind, payload, retrieval, cite)
        if rank == 0:
            break
    if best is not None and best[0] <= 1 and best[2].get("status") in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED") \
            and best[2].get("citation_confirmed") is not False:
        # A judgment was read. However it was found (live, alias or the precedent cache, which carries no match basis),
        # every OTHER citation string the brief uses for this entity is reported as a discrepancy.
        _, kind, payload, retrieval, cite = best
        others = [x for x in cites if x != cite]
        if others:
            payload = {**payload, "discrepancy": {"kind": "internal", "valid": cite, "typos": others}}
        elif not payload.get("discrepancy") and payload.get("citation_confirmed") and has_name_typo(c["case_name"], payload.get("canonical_title")):
            from src.fuzzy import clean_hit_title
            payload = {**payload, "discrepancy": _name_notice(c["case_name"], clean_hit_title(fallback.clean_title(payload["canonical_title"], c["case_name"])), cite)}
        return kind, {**payload, "resolved_citation": cite}, retrieval
    if external is not None:
        cite, info = external
        r = info["retrieval"]
        court = r.get("docsource")
        note = (f"Potential citation typo: the brief cites {cite}, but court records locate this case as {info['registry']}"
                + (f" ({court})" if court else "") + ". The proposition has not been audited yet; accept the suggestion to verify it.")
        v = _unindexed_result(c, "UNVERIFIED", {"title": r.get("canonical_title"), "source_url": r.get("canonical_url"),
                                                "domain": court, "note": note})
        return "verdict", {**v, "discrepancy": {"kind": "external", "brief_cites": cites, "court_records": info["registry"],
                                                "court": court, "cited": cite,
                                                "suggested_case_name": info.get("suggested_name") or c["case_name"],
                                                "suggested_citation": f'{info.get("suggested_name") or c["case_name"]}, {info["registry"]}'},
                           "resolved_citation": cite}, r
    if best is None:
        return vet_citation(c, deps, fresh=fresh)
    _, kind, payload, retrieval, cite = best
    return kind, ({**payload, "resolved_citation": cite} if kind == "verdict" else payload), retrieval


def _with_cached_audit(c: RawCitation, v: VerificationResult, model: str, deps: Deps) -> VerificationResult:
    """The later-treatment block the web pipeline already produced for this judgment and proposition, if any (read-only: the Streamlit
    path never starts a live audit, so it spends nothing)."""
    from src.vetstream import clean_claim
    card = {"url": v.get("canonical_url"), "claim": clean_claim(c["claimed_holding"], c["case_name"]), "verdict": v["status"]}
    block = propcache.get_audit(card, model, deps.db_path)
    return {**v, "authority_audit": block, "authority_audit_status": "done"} if block else v  # type: ignore[return-value]


def build_graph(deps: Deps):
    def extractor_node(state: AuditState) -> dict:
        extracted = state["extracted"] or extract_citations_with_fallback(
            state["document_text"], client=deps.client)  # pre-filled when retrying unresolved ones
        return {"extracted": extracted, "verified": [], "unresolved": [],
                "retry_counts": {}, "retrievals": {}}

    def cache_node(state: AuditState) -> dict:
        retrievals = dict(state["retrievals"])
        verified = list(state["verified"])
        for c in state["extracted"]:
            if not c["case_name"]:
                continue
            hit = vetcache.get(verdict_key(c, deps.client))
            if hit is not None:  # same citation + claim vetted before: identical verdict, no network
                verified.append({**hit, "citation_id": c["id"], "source": "CACHE"})
                continue
            stored = propcache.get_verdict(c, propcache.model_id(deps.client), deps.db_path,
                                           tested=tests_proposition(c)) if deps.use_proposition_cache else None
            if stored is not None:  # the web pipeline's verdict for this judgment and proposition: no lookup, no model call
                verified.append({**stored, "citation_id": c["id"], "source": "CACHE"})
                continue
            r = _cached_retrieval(c, deps)
            if r is not None:
                retrievals[c["id"]] = r
        return {"retrievals": retrievals, "verified": verified}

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
        misses = _misses(state)
        for c, (kind, payload, relaxed) in zip(misses, _pmap(lambda c: _retrieve_one(c, deps), misses)):
            if relaxed:
                retries[c["id"]] = 1
            if kind == "unresolved":
                unresolved.append(c["id"])
            elif kind == "verdict":
                verified.append(payload)
            else:
                retrievals[c["id"]] = payload
        return {"verified": verified, "retrievals": retrievals, "unresolved": unresolved,
                "retry_counts": retries}

    def verifier_node(state: AuditState) -> dict:
        verified = list(state["verified"])
        unresolved = list(state["unresolved"])
        by_id = {c["id"]: c for c in state["extracted"]}
        done = {v["citation_id"] for v in verified}
        todo = [(cid, r) for cid, r in state["retrievals"].items() if cid not in done and cid not in unresolved]
        for (cid, _), (kind, payload) in zip(todo, _pmap(lambda t: _verify_one(by_id[t[0]], t[1], deps, tests_proposition(by_id[t[0]])), todo)):
            if kind == "verdict":
                verified.append(payload)
            else:
                unresolved.append(cid)
        return {"verified": verified, "unresolved": unresolved}

    def compiler_node(state: AuditState) -> dict:
        order = {c["id"]: i for i, c in enumerate(state["extracted"])}
        verified = sorted(state["verified"], key=lambda v: order[v["citation_id"]])
        unresolved = sorted(set(state["unresolved"]), key=order.get)
        by_id = {c["id"]: c for c in state["extracted"]}
        mid = propcache.model_id(deps.client)
        for i, v in enumerate(verified):
            c = by_id[v["citation_id"]]
            _persist(c, v, state["retrievals"].get(v["citation_id"]), deps)
            if not deps.use_proposition_cache:
                continue
            if v["citation_id"] in state["retrievals"] and v["status"] != "UNVERIFIED_REFERENCE":   # judged by the model just now
                propcache.put_verdict(c, v, mid, deps.db_path, tested=tests_proposition(c))
            verified[i] = _with_cached_audit(c, v, mid, deps)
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


def audit_brief(text: str, *, search_fn=None, client=None, db_path=None, doc_fn=None, use_proposition_cache: bool = True) -> AuditState:
    """Run the full audit pipeline on a brief. May raise APIUnavailable if citation extraction
    needs Gemini and Gemini stays unreachable. Reads and fills the same proposition cache as the web pipeline
    (`use_proposition_cache=False`: the eval harness)."""
    db.init_db(db_path)
    graph = build_graph(Deps(search_fn=search_fn, client=client, db_path=db_path, doc_fn=doc_fn,
                             use_proposition_cache=use_proposition_cache))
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
