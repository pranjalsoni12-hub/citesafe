"""Self-healing step for a citation IndianKanoon could not find: look it up on court portals and legal digests
before anyone calls it Fabricated.

Order: a domain-restricted web search; an indiankanoon.org/doc/<id>/ link -> the full judgment (verified as
normal); an official portal or trusted reporter -> re-query IndianKanoon by clean title -> else a Semi-Verified Record
with the source link; any other site -> UNVERIFIED_REFERENCE. A result only counts if it names the cited parties
and carries the citation string or year, so an unrelated page can never make a made-up case look real.
"""
import re
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from src import evidence
from src.acronyms import expand_name
from src.extractor import party_pair
from src.retriever import citation_variants, parse_results
from src.verifier import title_matches, year_plausible

SITES = "site:indiankanoon.org OR site:sci.gov.in OR site:livelaw.in OR site:scconline.com"
NAKED_SITES = "site:indiankanoon.org OR site:sci.gov.in OR site:livelaw.in"
_UNVERIFIED_TAIL = evidence.UNVERIFIED_TAIL
OFFICIAL_NOTE = "Found on an official court record or trusted legal reporter." + _UNVERIFIED_TAIL
UNVERIFIED_NOTE = "This citation was found on the web." + _UNVERIFIED_TAIL


def unverified_note(url: str, page_title: str = "") -> str:
    """Why an Unverified Reference is still a lead worth trusting, and exactly what was and was not checked."""
    if classify(url) == "KANOON":
        return evidence.kanoon_lead_note(page_title)
    host = domain_of(url)
    return f"Seen on {host or 'a web page'}, which is not an official court record." + _UNVERIFIED_TAIL

_OFFICIAL = ("sci.gov.in", "nic.in", "ecourts.gov.in", "gov.in")           # court portals
_TRUSTED = ("livelaw.in", "scconline.com", "barandbench.com", "verdictum.in", "indiankanoon.org")  # reporters/digests
_DOC_ID = re.compile(r"indiankanoon\.org/doc/(\d+)", re.I)
_TITLE_TAIL = re.compile(r"\s*[-|–—:]\s*(Indian Kanoon|LiveLaw|SCC Online|Supreme Court of India|Bar & Bench|Verdictum).*$", re.I)
_ON_DATE = re.compile(r"\s+on\s+\d{1,2}\s+\w+,?\s+\d{4}\s*$", re.I)


def domain_of(url: str) -> str:
    host = (urlparse(url or "").netloc or "").lower()
    return host[4:] if host.startswith("www.") else host


def _ends(host: str, suffixes) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def classify(url: str) -> str:
    """KANOON | OFFICIAL | TRUSTED | OTHER"""
    host = domain_of(url)
    if _ends(host, ("indiankanoon.org",)):
        return "KANOON"
    if _ends(host, _OFFICIAL):
        return "OFFICIAL"
    if _ends(host, _TRUSTED):
        return "TRUSTED"
    return "OTHER"


def build_query(case_name: str, citation: str) -> str:
    """The domain-restricted query: named case = parties + citation; naked citation = citation + court words."""
    if case_name:
        return f'"{case_name.strip()}" "{citation}" {SITES}'
    return f'"{citation}" ("Supreme Court" OR "High Court" OR "SCC") {NAKED_SITES}'


def clean_title(title: str, case_name: str = "") -> str:
    t = _TITLE_TAIL.sub("", (title or "").strip())
    t = _ON_DATE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip(" -|:")
    return t if len(t) >= 6 else (case_name or t)


def _norm(s: str) -> str:
    return re.sub(r"\W+", "", (s or "").lower())


def relevant(result: Dict, case_name: str, variants: List[str], year: Optional[int]) -> bool:
    """The page is about THIS case: parties match, and the citation string (or at least its year) appears."""
    title = result.get("title") or ""
    body = result.get("body") or result.get("snippet") or ""
    blob = f"{title} {body}"
    nb = _norm(blob)
    # the citation as cited, YEAR INCLUDED, in any spacing or dotting: '(2009) 3 SCC 49' is not supported by a page that prints the real case's '(2015) 3 SCC 49'
    cited = any(_norm(v) and _norm(v) in nb for v in variants) or any(_citation_regex(v).search(blob) for v in variants)
    if case_name:
        if not title_matches(case_name, title) and not title_matches(case_name, blob[:400]):
            return False
        # A brief that gives a structured citation (volume + reporter + page, or a neutral / vendor citation) is only supported by a page that
        # prints that citation: the year alone proves nothing (a real case's page mentions many years). Without a checkable citation the year may still do.
        return cited if variants else bool(year and str(year) in blob)
    return cited  # a naked citation must appear literally


def _shown(case_name: str, page_title: str) -> str:
    """The case name to show: the page's title only when it is about this case, else the brief's own name
    (a page that merely mentions the case, such as a tribunal order citing it, must not rename it)."""
    return page_title if (not case_name or title_matches(case_name, page_title)) else case_name


def _citation_regex(citation: str) -> "re.Pattern[str]":
    """The citation as it may be typed on the web: any spacing, dots after abbreviations, case ('Del.' / 'Online' / 'ONLINE')."""
    tokens = re.findall(r"[A-Za-z]+|\d+", citation or "")
    return re.compile(r"(?<![A-Za-z0-9])" + r"[\s.,()\[\]]*".join(re.escape(t) for t in tokens) + r"(?![A-Za-z0-9])", re.I)


_LEAD_IN_TAIL = re.compile(r"(?:,?\s*(?:as\s+)?(?:reported\s+(?:in|at)|in)\s*)$", re.I)


def pair_before(blob: str, pos: int) -> Optional[str]:
    """The 'X v. Y' pair sitting IMMEDIATELY before position `pos` of `blob` (a citation starts there), as one clean case
    name; None when the names are cut off ('...LTD.'), a sentence, or only listed further away."""
    from src.extractor import _PAIR_RE
    tail = blob[max(0, pos - 170): pos].rstrip(" ,;:([")
    tail = _LEAD_IN_TAIL.sub("", tail).rstrip(" ,;:([")
    pair = None
    for pm in _PAIR_RE.finditer(tail):
        pair = pm
    if pair is None or tail[pair.end():].strip(" ,.;:)\u2019'\"") or tail.lstrip().startswith(("\u2026", "...")) and pair.start() == len(tail) - len(tail.lstrip()):
        return None
    name = party_pair(pair.group(0))
    return name if name and len(name.split()) <= 14 else None


def resolve_vendor_parties(reporter: Optional[str], web_search: Callable[[str], List[Dict]]) -> Optional[Dict]:
    """Tier 2 for a proprietary citation (SCC OnLine, MANU...): which case does the web say it is? Only a party pair that
    sits IMMEDIATELY before the citation string in a result's title or snippet counts ('X v. Y, 2019 SCC OnLine Del 7613');
    names cut off by the snippet, or listed elsewhere on the page, are ignored. The pair seen most often wins.
    Returns {'name', 'votes', 'source_url'} or None. SearchUnavailable from the search propagates."""
    variants = [v for v in citation_variants(reporter)]
    if not variants:
        return None
    seen: Dict[str, Dict] = {}
    for q in (f'"{variants[0]}"', f'"{variants[0]}" judgment High Court'):
        for r in web_search(q) or []:
            blob = re.sub(r"\s+", " ", f"{r.get('title') or ''}. {r.get('body') or r.get('snippet') or ''}")
            for v in variants:
                for m in _citation_regex(v).finditer(blob):
                    name = pair_before(blob, m.start())
                    if not name:
                        continue
                    key = _norm(name)
                    entry = seen.setdefault(key, {"name": name, "votes": 0, "source_url": r.get("href") or r.get("url")})
                    entry["votes"] += 1
    return max(seen.values(), key=lambda e: e["votes"]) if seen else None


_ANY_DOC = re.compile(r"indiankanoon\.org/(?:doc|docfragment)/(\d+)", re.I)
MAX_DOC_CANDIDATES = 3


def kanoon_doc_ids(results: List[Dict], skip=()) -> List[str]:
    """Distinct IndianKanoon document ids in a web result list, best rank first ('docfragment' pages count as their
    document; search pages and anything else are ignored)."""
    ids: List[str] = []
    for r in results or []:
        m = _ANY_DOC.search(r.get("href") or r.get("url") or "")
        if m and m.group(1) not in ids and m.group(1) not in skip:
            ids.append(m.group(1))
    return ids


def kanoon_doc_queries(case_name: str, reporter: Optional[str]) -> List[str]:
    from src.acronyms import expand_name
    from src.retriever import _sides, private_party, strip_corporate
    cite = (citation_variants(reporter) or [""])[0]
    queries: List[str] = []
    if case_name:
        queries.append(f'site:indiankanoon.org "{strip_corporate(private_party(case_name))}"' + (f' "{cite}"' if cite else ""))
        sides = _sides(case_name)
        if len(sides) == 2:
            a, b = (strip_corporate(expand_name(x)[-1]) for x in sides)
            queries.append(f'site:indiankanoon.org "{a}" vs "{b}"')
    elif cite:
        queries.append(f'site:indiankanoon.org "{cite}"')
    return list(dict.fromkeys(queries))


def resolve_kanoon_doc(case_name: str, reporter: Optional[str], year: Optional[int], court: Optional[str],
                       web_search: Callable[[str], List[Dict]], fetch_fn: Callable[[Optional[str]], Optional[str]]) -> Optional[Dict]:
    """Ask the web (Serper) which IndianKanoon document is this citation, then fetch that document DIRECTLY through the IK API
    (IK's own search engine is bypassed). A document id from the web is never trusted: it is accepted only when the document's
    own text shows the cited case - its title names both parties, it was not decided after the cited volume year, its header
    forum fits the citation, and its header does not list this reporter with another number.
    Returns an IK hit {url, title, snippet, docsource} or None. SearchUnavailable from the search propagates."""
    from src.evidence import forum_from_text, forum_from_title, forum_plausible
    from src.retriever import citation_in_text
    tried: List[str] = []
    for q in kanoon_doc_queries(case_name, reporter):
        for doc_id in kanoon_doc_ids(web_search(q) or [], skip=tried)[:MAX_DOC_CANDIDATES]:
            tried.append(doc_id)
            url = f"https://indiankanoon.org/doc/{doc_id}/"
            text = fetch_fn(url) or ""
            title = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            if not title:
                continue
            confirmed = citation_in_text(reporter, text)
            names_ok = title_matches(case_name, title) if case_name else confirmed is True
            forum = forum_from_text(text) or forum_from_title(title)
            if names_ok and year_plausible(title, year) and forum_plausible(court, reporter, forum) and confirmed is not False:
                return {"url": url, "title": title, "snippet": "", "docsource": forum}
        if len(tried) >= MAX_DOC_CANDIDATES * 2:
            break
    return None


PUBLISHERS = {   # domain -> display name: recognised legal databases and tax publishers only
    "taxmann.com": "Taxmann", "casemine.com": "CaseMine", "scconline.com": "SCC Online", "livelaw.in": "LiveLaw",
    "barandbench.com": "Bar & Bench", "courtkutchehry.com": "CourtKutchehry", "vlex.in": "vLex", "manupatra.com": "Manupatra",
    "verdictum.in": "Verdictum", "taxtmi.com": "TaxTMI", "taxsutra.com": "Taxsutra", "taxscan.in": "Taxscan", "itatonline.org": "ITAT Online", "taxguru.in": "TaxGuru",
}


def publisher_of(url: str) -> Optional[str]:
    host = domain_of(url)
    return next((name for dom, name in PUBLISHERS.items() if host == dom or host.endswith("." + dom)), None)


_SHORT_CITE = re.compile(r"\b(\d{1,4})\s+([A-Za-z][A-Za-z.&]*(?:\s+[A-Z][A-Za-z.]*)?)\s+(\d{1,5})\b")


def short_citation(reporter: Optional[str]) -> str:
    """'(2011) 332 ITR 167 (Del)' -> '332 ITR 167': the core a publisher prints, without the year bracket or court suffix."""
    cite = (citation_variants(reporter) or [""])[0]
    m = _SHORT_CITE.search(cite)
    return f"{m.group(1)} {m.group(2).strip()} {m.group(3)}" if m else cite


def _norm_words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _distinctive(name: str) -> List[str]:
    """Every significant word of the private party's name ('Sunbeam Auto' -> sunbeam, auto): a source must carry all of them."""
    return [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 2 and w not in {"the", "and", "ltd", "limited", "pvt", "private", "co"}]


PUBLISHER_RANK = {   # 1: major reporters / publishers, 2: case-intelligence databases, 3: other repositories; list order = order within a tier
    "Taxmann": (1, 0), "SCC Online": (1, 1), "LiveLaw": (1, 2), "Bar & Bench": (1, 3),
    "CaseMine": (2, 0), "vLex": (2, 1), "Manupatra": (2, 2),
}
MAX_SOURCES = 4
_TIER1_SITES = "site:taxmann.com OR site:scconline.com OR site:livelaw.in OR site:barandbench.com"
_TIER2_SITES = "site:casemine.com OR site:vlex.in OR site:manupatra.com"
_PARTY_TITLE = re.compile(r"\b(?:v|vs|versus)\b\.?", re.I)


def publisher_rank(name: str) -> tuple:
    return PUBLISHER_RANK.get(name, (3, 0))


def _other_side_is_authority(case_name: str, private: str) -> bool:
    from src.acronyms import expand_name
    from src.retriever import _sides, is_authority
    for side in _sides(case_name):
        if side and side != private and (is_authority(side) or len(expand_name(side)) > 1):
            return True
    return False


def external_sources(case_name: str, reporter: Optional[str], web_search: Callable[[str], List[Dict]]) -> List[Dict]:
    """Up to four recognised legal databases / tax publishers that carry this case, best-known first (Taxmann, SCC Online, LiveLaw,
    Bar & Bench; then CaseMine, vLex, Manupatra; then the rest), for the 'Also found in' list. SearchUnavailable propagates (the
    caller then shows no list).

    A page counts when (A) its title names the case (both parties, with abbreviations such as CIT = Commissioner of Income Tax
    understood; or every distinctive word of the private party when the other side is a tax authority), or (B) it is commentary / a
    database page, whose title is NOT that of some other case, and whose title or snippet carries every distinctive word of the
    private party and the citation itself. A page titled for a different case is always rejected."""
    from src.retriever import private_party, strip_corporate
    cite = short_citation(reporter)
    if not cite and not case_name:
        return []
    name = strip_corporate(private_party(case_name)) if case_name else ""
    base = " ".join(x for x in (f'"{name}"' if name else "", f'"{cite}"' if cite else "") if x)
    queries = [base, f"{base} ({_TIER1_SITES})", f"{base} ({_TIER2_SITES})", f"{base} judgment"]
    words = _distinctive(name)
    authority_side = bool(case_name) and _other_side_is_authority(case_name, private_party(case_name))
    pool: List[Dict] = []
    seen: set = set()
    for q in queries:
        for r in web_search(q) or []:
            url = r.get("href") or r.get("url") or ""
            pub = publisher_of(url)
            if not pub or url in seen:
                continue
            title = clean_title(r.get("title") or "")   # no case-name fallback: a title like "Order" must not pass for the case
            blob_words = _norm_words(f"{r.get('title') or ''} {r.get('body') or r.get('snippet') or ''}")
            title_words = _norm_words(title)
            private_in_title = bool(words) and all(w in title_words for w in words)
            case_page = bool(case_name) and private_in_title and (title_matches(case_name, title) or authority_side)
            about_other_case = bool(_PARTY_TITLE.search(title)) and not case_page
            has_cite = bool(cite) and bool(_citation_regex(cite).search(f"{r.get('title') or ''} {r.get('body') or r.get('snippet') or ''}"))
            commentary = (not about_other_case and has_cite and bool(words) and all(w in blob_words for w in words)) or \
                         (not case_name and has_cite)
            if not (case_page or commentary):
                continue
            seen.add(url)
            pool.append({"publisher": pub, "domain": domain_of(url), "title": title or (r.get("title") or "").strip(), "url": url,
                         "_key": (publisher_rank(pub), 0 if case_page else 1, len(pool))})
    pool.sort(key=lambda x: x["_key"])
    out: List[Dict] = []
    for pass_distinct in (True, False):   # one page per publisher first; a second page of a listed publisher only fills spare slots
        for x in pool:
            if len(out) >= MAX_SOURCES:
                break
            if x in out or (pass_distinct and any(o["publisher"] == x["publisher"] for o in out)):
                continue
            out.append(x)
    return [{k: v for k, v in x.items() if k != "_key"} for x in out]


def resolve(case_name: str, reporter: Optional[str], year: Optional[int],
            web_search: Callable[[str], List[Dict]],
            kanoon_title_search: Callable[[str], List[Dict]],
            accept: Optional[Callable[[Dict], bool]] = None) -> Optional[Tuple[str, Dict]]:
    """('kanoon', hit) | ('unverified', info) | None.

    `web_search(query)` returns raw web results ({href, title, body}); `kanoon_title_search(query)` is the
    IndianKanoon search used for the title re-query. SearchUnavailable from web_search propagates (an outage is
    not evidence of absence)."""
    variants = citation_variants(reporter)
    if not variants and not case_name:
        return None
    queries = [build_query(case_name, v) for v in (variants or [""])[:2] if v or case_name]
    results: List[Dict] = []
    for q in queries:
        results = web_search(q) or []
        if results:
            break
    relevant_hits = [r for r in results if relevant(r, case_name, variants, year)]

    def about(r: Dict) -> bool:
        """Is the page TITLED with this case? A page whose snippet merely mentions it proves nothing more than a mention."""
        title = clean_title(r.get("title") or "", case_name)
        if case_name:
            return title_matches(case_name, title)
        return any(_norm(v) and _norm(v) in _norm(r.get("title") or "") for v in variants)

    def kind_of(r: Dict) -> str:
        return evidence.classify_page(classify(r.get("href") or r.get("url") or ""), about(r))

    # 1. an indiankanoon.org document titled with this case: the full judgment, verified as normal
    for r in relevant_hits:
        m = _DOC_ID.search(r.get("href") or r.get("url") or "")
        if m and kind_of(r) == evidence.JUDGMENT_FULL_TEXT:
            hit = parse_results([{**r, "href": f"https://indiankanoon.org/doc/{m.group(1)}/"}])
            if hit and (accept is None or accept(hit[0])):
                return "kanoon", hit[0]

    # 2. court portals and trusted reporters titled with this case: take the clean title back to IndianKanoon
    official = [r for r in relevant_hits if kind_of(r) == evidence.OFFICIAL_RECORD]
    for r in official[:2]:
        name = clean_title(r.get("title") or "", case_name)
        for hit in parse_results(kanoon_title_search(f'title: "{name}"') or []):
            if accept is None or accept(hit):
                return "kanoon", hit
    if official:
        r = official[0]
        url = r.get("href") or r.get("url") or ""
        return "unverified", {"source_url": url, "title": clean_title(r.get("title") or "", case_name),
                              "domain": domain_of(url), "note": OFFICIAL_NOTE.replace("an official court record or trusted legal reporter",
                                                                                      f"an official court record or trusted legal reporter ({domain_of(url)})")}

    # 3. everything else that mentions this citation is a lead, never a confirmation
    if relevant_hits:
        r = relevant_hits[0]
        url = r.get("href") or r.get("url") or ""
        page = clean_title(r.get("title") or "", case_name)
        mention = page if (page and not about(r)) else ""
        return "unverified", {"source_url": url, "title": case_name or page, "domain": domain_of(url),
                              "note": unverified_note(url, mention)}
    return None
